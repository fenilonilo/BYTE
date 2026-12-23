from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING

import pytest

from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.application.pending_actions import PendingActionStore
from app.application.registry import Registry
from app.application.tool import Tool
from app.application.tool_runner import CONFIRM_ACTION, UNKNOWN_STATE, ToolRunner
from app.application.tools.args import object_schema
from app.application.tools.catalog import build_tool_registry
from app.domain.climate import ClimateChange
from app.domain.exceptions import (
    DomainError,
    MusicError,
    MusicOfflineError,
    NothingToConfirmError,
    ToolArgumentError,
    UnknownMusicDeviceError,
    UnknownUriError,
)
from app.domain.tools import ToolCall, ToolSpec
from tests.fakes.clock import FakeClock
from tests.fakes.events import events_on_day, seed_event
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from collections.abc import Mapping

CID = "c1"


class RecordingTool(Tool):
    def __init__(
        self,
        name: str,
        *,
        segment: str = "home",
        confirm: bool = False,
        output: str = "ok",
        gate: asyncio.Event | None = None,
        error: Exception | None = None,
    ) -> None:
        self.spec = ToolSpec(name, "d", object_schema({}), segment, confirm)
        self.calls: list[tuple[Mapping[str, object], str]] = []
        self.finished = False
        self._output = output
        self._gate = gate
        self._error = error

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        self.calls.append((args, key))
        if self._gate is not None:
            await self._gate.wait()
        if self._error is not None:
            raise self._error
        self.finished = True
        return self._output

    def summarize(self, args: Mapping[str, object]) -> str:
        return f"Resumo de {self.spec.name}"


def build(
    *tools: Tool, timeout: float = 5.0, max_chars: int = 2000
) -> tuple[ToolRunner, PendingActionStore, RecordingLogger]:
    registry: Registry[Tool] = Registry()
    for tool in tools:
        registry.register(tool.spec.name, tool)
    pending = PendingActionStore(FakeClock(), ttl_seconds=60)
    log = RecordingLogger()
    runner = ToolRunner(registry, pending, log, tool_timeout=timeout, max_output_chars=max_chars)
    return runner, pending, log


def call(name: str, arguments: str = "{}", call_id: str = "call-1") -> ToolCall:
    return ToolCall(id=call_id, name=name, arguments=arguments)


@pytest.mark.unit
async def test_unknown_tool() -> None:
    runner, _, _ = build()
    result = await runner.run(call("nope"), CID, None)
    assert result.output == "erro: ferramenta desconhecida"
    assert result.call_id == "call-1"


@pytest.mark.unit
async def test_tool_outside_the_segment_filter() -> None:
    runner, _, _ = build(RecordingTool("t", segment="home"))
    result = await runner.run(call("t"), CID, "finance")
    assert result.output == "erro: ferramenta fora do segmento"


@pytest.mark.unit
@pytest.mark.parametrize("arguments", ["{not json", "[1, 2]", '"text"'])
async def test_bad_arguments_become_an_error_text(arguments: str) -> None:
    tool = RecordingTool("t")
    runner, _, _ = build(tool)
    result = await runner.run(call("t", arguments), CID, None)
    assert result.output.startswith("erro:")
    assert tool.calls == []


@pytest.mark.unit
async def test_runs_a_safe_tool_with_the_call_id_as_idempotency_key() -> None:
    tool = RecordingTool("t", output="feito")
    runner, _, _ = build(tool)
    result = await runner.run(call("t", call_id="call-9"), CID, None)
    assert result.output == "feito"
    assert tool.calls == [({}, "call-9")]


@pytest.mark.unit
async def test_output_is_truncated() -> None:
    runner, _, _ = build(RecordingTool("t", output="x" * 50), max_chars=10)
    assert (await runner.run(call("t"), CID, None)).output == "x" * 10


@pytest.mark.unit
async def test_domain_error_is_reported_to_the_model() -> None:
    runner, _, _ = build(RecordingTool("t", error=DomainError("dispositivo sumiu")))
    assert (await runner.run(call("t"), CID, None)).output == "erro: dispositivo sumiu"


@pytest.mark.unit
async def test_unexpected_error_does_not_leak_details() -> None:
    runner, _, log = build(RecordingTool("t", error=RuntimeError("senha=123")))
    result = await runner.run(call("t"), CID, None)
    assert result.output == "erro: falha interna na ferramenta"
    await runner.drain()
    assert "tool.failed" in log.names()
    assert "senha" not in repr(log.events)


@pytest.mark.unit
async def test_timeout_reports_unknown_state_and_the_tool_still_finishes() -> None:
    gate = asyncio.Event()
    tool = RecordingTool("t", gate=gate)
    runner, _, log = build(tool, timeout=0.01)
    result = await runner.run(call("t"), CID, None)
    assert result.output == UNKNOWN_STATE
    gate.set()
    await runner.drain()
    assert tool.finished is True
    assert "tool.done" in log.names()


@pytest.mark.unit
async def test_cancelling_the_caller_does_not_abort_the_tool() -> None:
    gate = asyncio.Event()
    tool = RecordingTool("t", gate=gate)
    runner, _, _ = build(tool)
    caller = asyncio.create_task(runner.run(call("t"), CID, None))
    await asyncio.sleep(0.01)
    caller.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await caller
    gate.set()
    await runner.drain()
    assert tool.finished is True


@pytest.mark.unit
async def test_sensitive_tool_is_not_executed_when_called() -> None:
    tool = RecordingTool("danger", confirm=True)
    runner, pending, _ = build(tool)
    result = await runner.run(call("danger"), CID, None)
    assert result.output.startswith("needs_confirmation:")
    assert "Resumo de danger" in result.output
    assert tool.calls == []
    assert pending.peek(CID) is not None


@pytest.mark.unit
async def test_confirmation_flow_executes_once_with_the_pending_key() -> None:
    tool = RecordingTool("danger", confirm=True, output="feito")
    runner, pending, _ = build(tool)
    await runner.run(call("danger", '{"a": 1}'), CID, None)
    action = pending.peek(CID)
    assert action is not None
    pending.on_user_utterance(CID, "sim")

    first = await runner.run(call(CONFIRM_ACTION), CID, None)
    second = await runner.run(call(CONFIRM_ACTION), CID, None)

    assert first.output == "feito"
    assert tool.calls == [({"a": 1}, action.key)]
    assert second.output == "erro: nada para confirmar"


@pytest.mark.unit
async def test_confirm_in_the_same_turn_is_refused() -> None:
    tool = RecordingTool("danger", confirm=True)
    runner, _, _ = build(tool)
    await runner.run(call("danger"), CID, None)
    result = await runner.run(call(CONFIRM_ACTION), CID, None)
    assert result.output.startswith("erro: aguarde")
    assert tool.calls == []


@pytest.mark.unit
async def test_a_negative_answer_never_executes() -> None:
    tool = RecordingTool("danger", confirm=True)
    runner, pending, _ = build(tool)
    await runner.run(call("danger"), CID, None)
    pending.on_user_utterance(CID, "não, deixa pra lá")
    result = await runner.run(call(CONFIRM_ACTION), CID, None)
    assert result.output == "erro: o usuário não confirmou"
    assert tool.calls == []


@pytest.mark.unit
async def test_confirm_with_nothing_pending() -> None:
    runner, _, _ = build()
    assert (await runner.run(call(CONFIRM_ACTION), CID, None)).output == "erro: nada para confirmar"


@pytest.mark.unit
async def test_parallel_confirm_calls_execute_once() -> None:
    tool = RecordingTool("danger", confirm=True)
    runner, pending, _ = build(tool)
    await runner.run(call("danger"), CID, None)
    pending.on_user_utterance(CID, "sim")
    results = await asyncio.gather(
        runner.run(call(CONFIRM_ACTION, call_id="a"), CID, None),
        runner.run(call(CONFIRM_ACTION, call_id="b"), CID, None),
    )
    assert len(tool.calls) == 1
    assert sorted(r.output for r in results) == ["erro: nada para confirmar", "ok"]


@pytest.mark.unit
async def test_pending_action_of_another_conversation_cannot_be_confirmed() -> None:
    tool = RecordingTool("danger", confirm=True)
    runner, pending, _ = build(tool)
    await runner.run(call("danger"), "mine", None)
    pending.on_user_utterance("other", "sim")
    result = await runner.run(call(CONFIRM_ACTION), "other", None)
    assert result.output == "erro: nada para confirmar"
    assert tool.calls == []


@pytest.mark.unit
async def test_specs_always_include_confirm_action_and_respect_the_segment() -> None:
    runner, _, _ = build(RecordingTool("a", segment="home"), RecordingTool("b", segment="agenda"))
    assert [s.name for s in runner.specs(None)] == ["a", "b", CONFIRM_ACTION]
    assert [s.name for s in runner.specs("agenda")] == ["b", CONFIRM_ACTION]
    assert runner.segments() == frozenset({"home", "agenda"})


def real_tools_runner() -> tuple[ToolRunner, PendingActionStore, InMemoryCalendar, InMemoryClimate]:
    calendar = InMemoryCalendar()
    climate = InMemoryClimate()
    registry = build_tool_registry(
        InMemoryLight(("lampada", "quarto")), climate, InMemoryMusic(), calendar, InMemoryExpenses()
    )
    pending = PendingActionStore(FakeClock())
    return ToolRunner(registry, pending, RecordingLogger()), pending, calendar, climate


@pytest.mark.unit
async def test_switching_the_air_conditioner_on_runs_at_once() -> None:
    runner, _, _, climate = real_tools_runner()
    args = '{"name": "ar-condicionado", "power": true, "target_temperature": 22}'

    done = await runner.run(call("set_climate", args), CID, None)

    state = await climate.get_state("ar-condicionado")
    assert (state.power, state.target_temperature) == (True, 22.0)
    assert done.output.startswith("ar-condicionado: ligado")


@pytest.mark.unit
async def test_adjusting_the_air_conditioner_without_switching_it_does_not_ask() -> None:
    runner, _, _, climate = real_tools_runner()
    await climate.apply("ar-condicionado", ClimateChange(power=True))

    result = await runner.run(
        call("set_climate", '{"name": "ar-condicionado", "target_temperature": 21}'), CID, None
    )

    assert not result.output.startswith("needs_confirmation:")
    assert (await climate.get_state("ar-condicionado")).target_temperature == 21.0


@pytest.mark.unit
async def test_end_to_end_with_the_real_agenda_tools() -> None:
    runner, pending, calendar, _ = real_tools_runner()
    await seed_event(calendar)

    asked = await runner.run(
        call("delete_event", '{"title": "dentista", "date": "2026-10-06"}'), CID, None
    )
    assert 'Apagar o evento "dentista" de 06/10' in asked.output
    assert len(await events_on_day(calendar)) == 1

    pending.on_user_utterance(CID, "pode sim")
    done = await runner.run(call(CONFIRM_ACTION), CID, None)

    assert done.output == "Evento apagado: 06/10 15:00 dentista"
    assert await events_on_day(calendar) == ()


@pytest.mark.unit
async def test_unknown_device_from_the_model_becomes_error_text_not_a_crash() -> None:
    runner, _, _, _ = real_tools_runner()

    result = await runner.run(call("set_light", '{"name": "cofre", "power": true}'), CID, None)

    assert result.output == "erro: unknown light: 'cofre'"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (UnknownUriError("uri"), "guard"),
        (MusicOfflineError("offline"), "offline"),
        (ToolArgumentError("x"), "validation"),
        (UnknownMusicDeviceError("x"), "validation"),
        (MusicError("spotify 500"), "upstream"),
        (RuntimeError("senha=123"), "upstream"),
    ],
)
async def test_tool_failed_log_carries_a_reason_category(error: Exception, reason: str) -> None:
    runner, _, log = build(RecordingTool("t", error=error))
    await runner.run(call("t"), CID, None)
    await runner.drain()
    failed = [f for _, name, f in log.events if name == "tool.failed"]
    assert [f["reason"] for f in failed] == [reason]
    assert "senha" not in str(failed)


def panel_tool() -> RecordingTool:
    tool = RecordingTool("open_thing", segment="projects")
    tool.spec = ToolSpec("open_thing", "d", object_schema({}), "projects", panel_only=True)
    return tool


@pytest.mark.unit
def test_panel_only_hidden_from_non_panel_specs() -> None:
    runner, _, _ = build(panel_tool(), RecordingTool("t"))
    assert {s.name for s in runner.specs(None)} == {"t", CONFIRM_ACTION}


@pytest.mark.unit
def test_panel_only_listed_for_panel() -> None:
    runner, _, _ = build(panel_tool())
    assert "open_thing" in {s.name for s in runner.specs(None, panel=True)}


@pytest.mark.unit
async def test_panel_only_refused_when_not_panel() -> None:
    tool = panel_tool()
    runner, _, _ = build(tool)
    result = await runner.run(call("open_thing"), CID, None)
    assert result.output == "erro: ferramenta disponível só no painel"
    assert tool.calls == []


@pytest.mark.unit
async def test_panel_only_runs_for_panel() -> None:
    tool = panel_tool()
    runner, _, _ = build(tool)
    assert (await runner.run(call("open_thing"), CID, None, panel=True)).output == "ok"


class Hook:
    def __init__(self, *, fail: bool = False) -> None:
        self.calls: list[tuple[str, Mapping[str, object], str]] = []
        self._fail = fail

    def __call__(self, tool: str, args: Mapping[str, object], conversation_id: str) -> None:
        self.calls.append((tool, args, conversation_id))
        if self._fail:
            raise RuntimeError("secreto")


def hooked(tool: Tool, hook: Hook) -> tuple[ToolRunner, PendingActionStore, RecordingLogger]:
    tools: Registry[Tool] = Registry()
    tools.register(tool.spec.name, tool)
    pending, log = PendingActionStore(FakeClock()), RecordingLogger()
    return ToolRunner(tools, pending, log, tool_timeout=0.01, on_success=hook), pending, log


async def test_the_hook_sees_a_run_that_worked() -> None:
    hook = Hook()
    runner, _, _ = hooked(RecordingTool("t"), hook)
    await runner.run(ToolCall("1", "t", '{"a": 1}'), CID, None)
    assert hook.calls == [("t", {"a": 1}, CID)]


@pytest.mark.parametrize(
    "tool",
    [
        RecordingTool("t", error=ToolArgumentError("x")),
        RecordingTool("t", error=RuntimeError("x")),
        RecordingTool("t", output="erro: x"),
        RecordingTool("t", gate=asyncio.Event()),  # times out
    ],
)
async def test_the_hook_does_not_see_a_run_that_failed(tool: Tool) -> None:
    hook = Hook()
    await hooked(tool, hook)[0].run(ToolCall("1", "t", "{}"), CID, None)
    assert hook.calls == []


async def test_a_raising_hook_changes_nothing_and_logs_no_arguments() -> None:
    runner, _, log = hooked(RecordingTool("t"), Hook(fail=True))
    result = await runner.run(ToolCall("1", "t", '{"a": "segredo"}'), CID, None)
    assert result.output == "ok"
    assert "segredo" not in str(log.events)
    assert "secreto" not in str(log.events)


async def test_the_hook_sees_a_confirmed_action() -> None:
    hook = Hook()
    runner, pending, _ = hooked(RecordingTool("t", confirm=True), hook)
    await runner.run(ToolCall("1", "t", "{}"), CID, None)
    assert hook.calls == []
    pending.on_user_utterance(CID, "sim")
    await runner.run(ToolCall("2", CONFIRM_ACTION, "{}"), CID, None)
    assert [c[0] for c in hook.calls] == ["t"]


class Reading(RecordingTool):
    """Builds its summary from a source."""

    def __init__(self, error: Exception | None = None, *, hang: bool = False) -> None:
        super().__init__("reading", confirm=True)
        self._failure = error
        self._hang = hang

    async def confirm_text(self, args: Mapping[str, object]) -> str:
        if self._hang:
            await asyncio.sleep(60)
        if self._failure is not None:
            raise self._failure
        return "Fazer 2 coisas"


@pytest.mark.parametrize(
    ("tool", "said"),
    [
        (Reading(NothingToConfirmError("Nada a fazer.")), "Nada a fazer."),
        (Reading(DomainError("fora do ar")), "erro: fora do ar"),
        (Reading(KeyError("x")), "erro: falha interna na ferramenta"),
        (Reading(hang=True), "erro: demorou demais, nada foi alterado"),
    ],
)
async def test_a_summary_that_reads_first_may_refuse_to_ask(tool: Reading, said: str) -> None:
    registry: Registry[Tool] = Registry()
    registry.register("reading", tool)
    pending = PendingActionStore(FakeClock())
    runner = ToolRunner(registry, pending, RecordingLogger(), tool_timeout=0.01)
    result = await runner.run(ToolCall("1", "reading", "{}"), CID, None)
    assert result.output == said
    assert pending.peek(CID) is None
    assert tool.calls == []


async def test_the_summary_it_read_is_the_one_asked() -> None:
    registry: Registry[Tool] = Registry()
    registry.register("reading", Reading())
    pending = PendingActionStore(FakeClock())
    runner = ToolRunner(registry, pending, RecordingLogger())
    result = await runner.run(ToolCall("1", "reading", "{}"), CID, None)
    assert '"Fazer 2 coisas"' in result.output


async def test_a_bad_argument_while_deciding_to_ask_is_an_error_not_a_crash() -> None:
    class Picky(RecordingTool):
        def needs_confirmation(self, args: Mapping[str, object]) -> bool:
            raise ToolArgumentError("falta o alvo")

    registry: Registry[Tool] = Registry()
    registry.register("picky", Picky("picky"))
    runner = ToolRunner(registry, PendingActionStore(FakeClock()), RecordingLogger())
    result = await runner.run(ToolCall("1", "picky", "{}"), CID, None)
    assert result.output == "erro: falta o alvo"

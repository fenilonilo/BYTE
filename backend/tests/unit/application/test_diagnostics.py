from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from app.application.diagnostics import (
    CheckSpec,
    Diagnostics,
    ProbeResult,
    Report,
    reason_for,
    run_diagnostic_alerts,
)
from app.domain.diagnostics import ConfigIssue, RuntimeIssue
from app.domain.exceptions import DomainError
from tests.fakes.clock import FakeClock
from tests.fakes.logger import RecordingLogger
from tests.fakes.push import RecordingPush

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def _fixed(result: ProbeResult) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        return result

    return probe


def _raising(exc: Exception) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        raise exc

    return probe


async def _hang() -> ProbeResult:
    await asyncio.sleep(60)
    return "ok", ""


def _spec(key: str, probe: Callable[[], Awaitable[ProbeResult]] | None) -> CheckSpec:
    return CheckSpec(key, key.title(), "Área", "BYTE_X", probe)


def _diag(
    specs: list[CheckSpec],
    *,
    config: tuple[ConfigIssue, ...] = (),
    runtime: list[RuntimeIssue] | None = None,
    clock: FakeClock | None = None,
) -> Diagnostics:
    issues = runtime if runtime is not None else []
    return Diagnostics(
        specs,
        config_issues=config,
        runtime_issues=lambda: issues,
        clock=lambda: NOW,
        monotonic=clock or FakeClock(),
        timeout=0.05,
    )


async def test_every_status_is_reported_with_its_reason() -> None:
    diag = _diag(
        [
            _spec("good", _fixed(("ok", ""))),
            _spec("half", _fixed(("degraded", "1 de 2 lâmpadas sem resposta"))),
            _spec("off", None),
            _spec("bad", _raising(DomainError("HTTP 401 Unauthorized"))),
            _spec("slow", _hang),
            _spec("odd", _raising(KeyError("secret-value"))),
        ]
    )
    report = await diag.run()
    by_key = {c.key: c for c in report.checks}
    assert [c.status for c in report.checks] == ["ok", "degraded", "off", "error", "error", "error"]
    assert by_key["off"].reason == "não configurado"
    assert by_key["bad"].reason == "credencial recusada (401)"
    assert by_key["slow"].reason == "tempo esgotado"
    assert by_key["odd"].reason == "falhou (KeyError)"
    assert by_key["good"].hint == "BYTE_X"
    assert report.ok is False
    assert report.checked_at == NOW


async def test_all_ok_or_off_is_ok() -> None:
    report = await _diag([_spec("a", _fixed(("ok", ""))), _spec("b", None)]).run()
    assert report.ok is True


async def test_result_is_cached_for_a_minute_and_refresh_bypasses_it() -> None:
    calls = 0

    async def probe() -> ProbeResult:
        nonlocal calls
        calls += 1
        return "ok", ""

    clock = FakeClock()
    diag = _diag([_spec("a", probe)], clock=clock)
    await diag.run()
    await diag.run()
    assert calls == 1
    await diag.run(refresh=True)
    assert calls == 2
    clock.advance(61)
    await diag.run()
    assert calls == 3


async def test_config_issues_become_error_rows_without_the_value() -> None:
    issue = ConfigIssue("block_alerts", "BYTE_BLOCK_ALERTS", "expected front@HH:MM@weekdays")
    report = await _diag([], config=(issue,)).run()
    (row,) = report.checks
    assert (row.status, row.label) == ("error", "BYTE_BLOCK_ALERTS")
    assert row.reason == "configuração inválida: BYTE_BLOCK_ALERTS"


async def test_a_runtime_issue_replaces_its_check_or_adds_a_row() -> None:
    runtime = [RuntimeIssue("lights", "indisponível (ImportError)"), RuntimeIssue("lynus", "x")]
    report = await _diag([_spec("lights", _fixed(("ok", "")))], runtime=runtime).run()
    by_key = {c.key: c for c in report.checks}
    assert by_key["lights"].status == "error"
    assert by_key["lights"].reason == "indisponível (ImportError)"
    assert by_key["lynus"].status == "error"
    assert len(report.checks) == 2


def test_reason_for_never_echoes_the_message() -> None:
    assert reason_for(DomainError("boom with token abc")) == "indisponível"
    assert reason_for(DomainError("status 503")) == "erro do servidor (503)"
    assert reason_for(DomainError("429 too many")) == "limite de requisições (429)"


async def _drive_alerts(diag: Diagnostics, push: RecordingPush, steps: int) -> None:
    n = 0

    async def sleep(_: float) -> None:
        nonlocal n
        n += 1
        if n >= steps:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await run_diagnostic_alerts(diag, push, RecordingLogger(), sleep=sleep)


async def test_alert_goes_out_once_per_new_error_and_off_or_degraded_never_alert() -> None:
    diag = _diag(
        [
            _spec("notion", _fixed(("error", "token recusado (401)"))),
            _spec("half", _fixed(("degraded", "x"))),
            _spec("off", None),
        ]
    )
    push = RecordingPush()
    await _drive_alerts(diag, push, 3)
    assert push.sent == [("Diagnóstico", "Notion: token recusado (401)", "default")]
    assert push.links == ["system"]


async def test_alert_repeats_after_recovery() -> None:
    state: list[ProbeResult] = [("error", "a")]

    async def probe() -> ProbeResult:
        return state[0]

    diag = _diag([_spec("n", probe)])
    push = RecordingPush()
    n = 0

    async def sleep(_: float) -> None:
        nonlocal n
        n += 1
        state[0] = ("ok", "") if n % 2 else ("error", "a")
        if n >= 4:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await run_diagnostic_alerts(diag, push, RecordingLogger(), sleep=sleep)
    assert len(push.sent) == 2


async def test_undelivered_alert_is_retried_on_the_next_poll() -> None:
    diag = _diag([_spec("n", _fixed(("error", "a")))])
    push = RecordingPush(ok=False)
    await _drive_alerts(diag, push, 3)
    assert len(push.sent) == 3


async def test_alert_loop_survives_a_failing_report() -> None:
    class Boom(Diagnostics):
        async def run(self, *, refresh: bool = False) -> Report:
            raise RuntimeError("x")

    diag = Boom(
        [],
        config_issues=(),
        runtime_issues=list,
        clock=lambda: NOW,
        monotonic=FakeClock(),
    )
    log = RecordingLogger()
    n = 0

    async def sleep(_: float) -> None:
        nonlocal n
        n += 1
        if n >= 2:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await run_diagnostic_alerts(diag, RecordingPush(), log, sleep=sleep)
    assert log.names() == ["diagnostic_alerts.failed"] * 2

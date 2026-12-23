from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_host_status import InMemoryHostStatus
from app.adapters.memory.in_memory_knowledge import InMemoryKnowledge
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_lists import InMemoryLists
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.adapters.memory.silent_speech import SilentSpeech
from app.application import diagnostic_probes as probes
from app.domain.exceptions import LightError, LiveVideoUnavailableError, MusicOfflineError
from app.domain.host_status import HostStatus
from app.domain.parcels import MailboxState, QuotaState

if TYPE_CHECKING:
    from pathlib import Path

    from app.domain.light import LightState

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


class _HalfDeadLights(InMemoryLight):
    async def get_state(self, device: str) -> LightState:
        if device == "quarto":
            raise LightError("timeout")
        return await super().get_state(device)


class _DeadLights(InMemoryLight):
    async def get_state(self, device: str) -> LightState:
        raise LightError("timeout")


class _OfflineMusic(InMemoryMusic):
    async def state(self):  # type: ignore[no-untyped-def]
        raise MusicOfflineError("no device")


async def test_all_lamps_answering_is_ok() -> None:
    assert await probes.lights(InMemoryLight(("sala", "quarto")))() == ("ok", "2 lâmpada(s)")


async def test_one_of_two_lamps_down_is_degraded() -> None:
    status, reason = await probes.lights(_HalfDeadLights(("sala", "quarto")))()
    assert (status, reason) == ("degraded", "1 de 2 lâmpada(s) sem resposta")


async def test_every_lamp_down_is_an_error() -> None:
    status, _ = await probes.lights(_DeadLights(("sala", "quarto")))()
    assert status == "error"


async def test_no_device_at_all_is_an_error() -> None:
    assert (await probes.lights(InMemoryLight(()))())[0] == "error"


async def test_music_without_an_active_device_is_degraded() -> None:
    assert (await probes.music(_OfflineMusic())())[0] == "degraded"
    assert await probes.music(InMemoryMusic())() == ("ok", "")


async def test_read_only_probes_pass_against_in_memory_adapters() -> None:
    clock = lambda: NOW  # noqa: E731
    assert (await probes.calendar(InMemoryCalendar(), clock)())[0] == "ok"
    assert (await probes.task_lists(InMemoryLists())())[0] == "ok"
    assert (await probes.finance(InMemoryExpenses(), clock)())[0] == "ok"
    assert (await probes.knowledge(InMemoryKnowledge())())[0] == "ok"


async def test_a_voice_that_returns_nothing_is_an_error() -> None:
    assert await probes.speech(SilentSpeech())() == ("error", "o modelo de voz não carregou")


async def test_plans_file_states(tmp_path: Path) -> None:
    go, run = tmp_path / "go.md", tmp_path / "run.md"
    assert (await probes.plans_dir([go, run])())[0] == "error"
    go.write_text("x")
    assert (await probes.plans_dir([go, run])()) == ("degraded", "1 de 2 planos legíveis")
    run.write_text("x")
    assert (await probes.plans_dir([go, run])())[0] == "ok"
    tmp_path.chmod(0o500)  # noqa: ASYNC240
    try:
        status = (await probes.plans_dir([go, run])())[0]
    finally:
        tmp_path.chmod(0o700)  # noqa: ASYNC240
    assert status in ("degraded", "ok")  # root ignores the permission bits


async def test_host_probe_reports_problems_as_degraded_not_error() -> None:
    host = InMemoryHostStatus()
    host.status = None
    status, _ = await probes.host(host, lambda: NOW)()
    assert status == "degraded"
    host.status = HostStatus(time=NOW)
    assert (await probes.host(host, lambda: NOW)())[0] == "ok"


async def test_documents_probe(tmp_path: Path) -> None:
    from app.adapters.memory.in_memory_documents import InMemoryDocuments  # noqa: PLC0415
    from app.domain.documents import DocumentJob  # noqa: PLC0415

    store = InMemoryDocuments()
    probe = probes.documents(store, tmp_path, lambda: NOW)
    assert await probe() == probes.OK
    await store.submit(DocumentJob("0123456789ab", "t", "x", "", NOW - timedelta(minutes=6)))
    status, reason = await probe()
    assert status == "error"
    assert "parado" in reason
    fresh = probes.documents(store, tmp_path, lambda: NOW - timedelta(minutes=6))
    assert await fresh() == probes.OK
    missing = probes.documents(store, tmp_path / "nope", lambda: NOW - timedelta(minutes=6))
    assert (await missing())[0] == "error"


async def test_documents_probe_folder_unavailable(tmp_path: Path) -> None:
    from tests.unit.application.test_document_hub import BrokenDocuments  # noqa: PLC0415

    status, reason = await probes.documents(BrokenDocuments(), tmp_path, lambda: NOW)()
    assert (status, reason) == ("error", "pasta de documentos indisponível")


async def test_live_video_probe() -> None:
    from tests.fakes.live_video import FakeLiveVideo  # noqa: PLC0415

    assert await probes.live_video(FakeLiveVideo())() == ("ok", "go2rtc no ar")
    with pytest.raises(LiveVideoUnavailableError):
        await probes.live_video(FakeLiveVideo(down=True))()


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (QuotaState(False, None, 12, False), ("ok", "12 consultas em 30 dias")),
        (QuotaState(True, None, 1, False), ("error", "credencial recusada (401)")),
        (
            QuotaState(False, datetime(2026, 12, 24, tzinfo=UTC), 3, False),
            ("degraded", "descansando até 24/12 00:00; 3 consultas em 30 dias"),
        ),
        (
            QuotaState(False, None, 950, True),
            ("degraded", "limite atingido; 950 consultas em 30 dias"),
        ),
    ],
)
async def test_parcel_tracker(state: QuotaState, expected: tuple[str, str]) -> None:
    async def read(now: datetime) -> QuotaState:
        return state

    assert await probes.parcel_tracker(read, lambda: datetime(2026, 12, 23, tzinfo=UTC))() == (
        expected
    )


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        (0, ("ok", "todos os links são lidos")),
        (2, ("degraded", "2 link(s) que não consigo ler")),
    ],
)
async def test_parcel_links(count: int, expected: tuple[str, str]) -> None:
    async def unreadable() -> int:
        return count

    assert await probes.parcel_links(unreadable)() == expected


@pytest.mark.parametrize(
    ("state", "status", "words"),
    [
        (MailboxState("token", False, None, 0), "error", "scripts/gmail_login.py"),
        (MailboxState("api", True, None, 0), "error", "API do Gmail"),
        (MailboxState("", True, None, 0), "degraded", "não consegui ler"),
        (MailboxState("", False, None, 0), "ok", "ainda não li"),
        (
            MailboxState("", False, datetime(2026, 12, 23, 9, 5, tzinfo=UTC), 2),
            "ok",
            "última leitura 23/12 09:05; 2 e-mails de loja não reconhecidos",
        ),
    ],
)
async def test_parcel_mail(state: MailboxState, status: str, words: str) -> None:
    async def read(now: datetime) -> MailboxState:
        return state

    got = await probes.parcel_mail(read, lambda: datetime(2026, 12, 23, tzinfo=UTC))()
    assert got[0] == status
    assert words in got[1]

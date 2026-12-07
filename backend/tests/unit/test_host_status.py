from __future__ import annotations

import asyncio
import json
import os
import subprocess
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters.files.json_host_status import JsonHostStatus
from app.adapters.memory.in_memory_host_status import InMemoryHostStatus
from app.api import deps
from app.api.control import router
from app.application.server_status import run_server_alerts, server_report
from app.application.tools.server import ServerStatus
from app.domain.exceptions import HostStatusUnavailableError
from app.domain.host_status import Container, Disk, HostStatus, problems
from tests.fakes.logger import RecordingLogger
from tests.fakes.push import RecordingPush
from tests.fakes.world import TOKEN, make_settings

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
GOOD = HostStatus(
    time=NOW - timedelta(minutes=1),
    mem_total=1000,
    mem_available=370,
    disks=(Disk("/", 41), Disk("/srv/drive", 20)),
    containers=(Container("api", "running", "healthy"), Container("db", "running")),
    backup_time=NOW.replace(hour=3, minute=30),
    backup_result="success",
    tailscale_online=True,
)
ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "deploy" / "host-status" / "host-status.sh"


def test_good_status_has_no_problems() -> None:
    assert problems(GOOD, NOW) == ()


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"time": NOW - timedelta(minutes=11)}, "desatualizado"),
        ({"containers": (Container("x", "exited"),)}, "container x exited"),
        ({"containers": (Container("x", "restarting"),)}, "container x restarting"),
        ({"containers": (Container("x", "running", "unhealthy"),)}, "container x unhealthy"),
        ({"disks": (Disk("/", 90),)}, "disco / acima de 90%"),
        ({"mem_available": 49}, "memória disponível"),
        ({"backup_time": NOW - timedelta(hours=27)}, "mais de 26 horas"),
        ({"backup_result": "exit-code"}, "último backup falhou"),
        ({"tailscale_online": False}, "tailscale offline"),
    ],
)
def test_each_problem_is_reported(change: dict[str, object], expected: str) -> None:
    found = problems(replace(GOOD, **change), NOW)  # type: ignore[arg-type]
    assert len(found) == 1
    assert expected in found[0]


def test_unknown_fields_are_not_problems() -> None:
    bare = HostStatus(time=NOW)
    assert problems(bare, NOW) == ()
    assert bare.mem_used_pct is None


def test_boundaries_are_not_problems() -> None:
    edge = replace(GOOD, disks=(Disk("/", 89),), mem_available=50)
    assert problems(edge, NOW) == ()


async def test_report_ok_line() -> None:
    report = await server_report(InMemoryHostStatus(GOOD), NOW)
    assert report.ok
    assert report.summary == (
        "Servidor ok: 2 containers rodando, disco 41%, memória 63%, backup de hoje 03:30."
    )


async def test_report_lists_problems_and_unavailable() -> None:
    bad = replace(GOOD, tailscale_online=False)
    report = await server_report(InMemoryHostStatus(bad), NOW)
    assert not report.ok
    assert report.summary == "Servidor com problemas: tailscale offline."
    gone = await server_report(InMemoryHostStatus(None), NOW)
    assert not gone.ok
    assert gone.problems


async def test_tool_returns_the_summary() -> None:
    tool = ServerStatus(InMemoryHostStatus(GOOD), lambda: NOW)
    assert (await tool.execute({}, "k")).startswith("Servidor ok:")
    assert tool.spec.segment == "home"


async def test_adapter_reads_and_survives_garbage(tmp_path: Path) -> None:
    path = tmp_path / "status.json"
    adapter = JsonHostStatus(path)
    assert await _unavailable(adapter)  # missing file
    path.write_text("{not json")
    assert await _unavailable(adapter)
    path.write_text(json.dumps({"time": "2026-12-04T11:59:00"}))  # no offset
    assert await _unavailable(adapter)
    path.write_text(json.dumps([1]))
    assert await _unavailable(adapter)
    path.write_text(
        json.dumps(
            {
                "time": "2026-12-04T11:59:00+00:00",
                "mem": {"total": 10, "available": 5},
                "disks": [{"mount": "/", "size": 1, "used": 1, "pct": 41}],
                "containers": [{"name": "a", "state": "running", "health": None}],
                "backup": {"last_dir_time": "2026-12-04T03:30:00+00:00", "last_result": "success"},
                "tailscale": {"online": True},
            }
        )
    )
    status = await adapter.read()
    assert status.disks == (Disk("/", 41),)
    assert status.containers == (Container("a", "running", None),)
    assert status.tailscale_online is True
    assert status.backup_time == datetime(2026, 12, 4, 3, 30, tzinfo=UTC)


async def _unavailable(adapter: JsonHostStatus) -> bool:

    try:
        await adapter.read()
    except HostStatusUnavailableError:
        return True
    return False


async def _drive_alerts(
    host: InMemoryHostStatus, push: RecordingPush, steps: list[HostStatus | None]
) -> None:
    n = 0

    async def sleep(_: float) -> None:
        nonlocal n
        n += 1
        if n >= len(steps):
            raise asyncio.CancelledError
        host.status = steps[n]

    host.status = steps[0]
    with pytest.raises(asyncio.CancelledError):
        await run_server_alerts(host, push, lambda: NOW, RecordingLogger(), sleep=sleep)


async def test_alert_loop_sends_once_and_realerts_after_recovery() -> None:
    bad = replace(GOOD, tailscale_online=False)
    push = RecordingPush()
    await _drive_alerts(InMemoryHostStatus(), push, [bad, bad, GOOD, bad])
    assert push.sent == [("Servidor", "tailscale offline", "urgent")] * 2
    assert push.links == ["system"] * 2


async def test_alert_loop_sends_only_new_problems() -> None:
    one = replace(GOOD, tailscale_online=False)
    two = replace(one, disks=(Disk("/", 95),))
    push = RecordingPush()
    await _drive_alerts(InMemoryHostStatus(), push, [one, two, two])
    assert [b for _, b, _ in push.sent] == ["tailscale offline", "disco / acima de 90%"]


async def test_alert_loop_retries_when_push_fails_and_ignores_ok() -> None:
    bad = replace(GOOD, tailscale_online=False)
    push = RecordingPush(ok=False)
    await _drive_alerts(InMemoryHostStatus(), push, [bad, bad])
    assert len(push.sent) == 2
    quiet = RecordingPush()
    await _drive_alerts(InMemoryHostStatus(), quiet, [GOOD, GOOD])
    assert quiet.sent == []


async def test_alert_loop_survives_a_crash() -> None:
    class Boom(InMemoryHostStatus):
        async def read(self) -> HostStatus:
            raise RuntimeError("x")

    log = RecordingLogger()
    n = 0

    async def sleep(_: float) -> None:
        nonlocal n
        n += 1
        if n > 1:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await run_server_alerts(Boom(), RecordingPush(), lambda: NOW, log, sleep=sleep)
    assert [e[1] for e in log.events] == ["server_alerts.failed"] * 2


def _client(status: HostStatus | None, *, configured: bool = True) -> TestClient:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[deps.get_settings] = make_settings
    app.dependency_overrides[deps.get_host_status] = lambda: (
        InMemoryHostStatus(status) if configured else None
    )
    app.dependency_overrides[deps.get_wall_clock] = lambda: lambda: NOW
    return TestClient(app)


AUTH = {"Authorization": f"Bearer {TOKEN}"}


def test_route_needs_token_and_reports() -> None:
    assert _client(GOOD).get("/api/v1/server").status_code == 401
    body = _client(GOOD).get("/api/v1/server", headers=AUTH).json()
    assert body["ok"] is True
    assert body["problems"] == []
    bad = _client(replace(GOOD, tailscale_online=False)).get("/api/v1/server", headers=AUTH).json()
    assert bad == {
        "ok": False,
        "summary": "Servidor com problemas: tailscale offline.",
        "problems": ["tailscale offline"],
    }


def test_route_is_404_when_not_configured() -> None:
    assert _client(None, configured=False).get("/api/v1/server", headers=AUTH).status_code == 404


def test_scripts_are_valid_bash() -> None:
    for name in ("host-status.sh", "install-host-status.sh"):
        subprocess.run(["bash", "-n", str(SCRIPT.parent / name)], check=True)


def _stub(directory: Path, name: str, body: str) -> None:
    f = directory / name
    f.write_text("#!/bin/sh\n" + body + "\n")
    f.chmod(0o755)


def test_host_status_script_writes_valid_json(tmp_path: Path) -> None:
    bin_dir, out, drive = tmp_path / "bin", tmp_path / "out", tmp_path / "drive"
    bin_dir.mkdir()
    (drive / "backups" / "2026-12-04-033000").mkdir(parents=True)
    (drive / "backups" / ".partial").mkdir()
    _stub(
        bin_dir,
        "docker",
        r"""echo '{"Names":"byte-api-1","State":"running","Status":"Up 2 hours (healthy)"}'
echo '{"Names":"old","State":"exited","Status":"Exited (0) 3 days ago"}'""",
    )
    _stub(bin_dir, "systemctl", "echo Result=success; echo ExecMainExitTimestamp=x")
    _stub(bin_dir, "tailscale", 'echo \'{"BackendState":"Running"}\'')
    _stub(bin_dir, "mountpoint", "exit 0")
    _stub(
        bin_dir,
        "df",
        "echo 'Filesystem 1-blocks Used Available Capacity Mounted on'\n"
        "echo '/dev/a 1000 410 590 41% /'\n"
        "echo '/dev/b 2000 400 1600 20% /srv/drive'",
    )
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "OUT": str(out),
        "DRIVE": str(drive),
    }
    subprocess.run(["bash", str(SCRIPT)], check=True, env=env, capture_output=True)
    raw = (out / "status.json").read_text()
    data = json.loads(raw)
    assert os.stat(out / "status.json").st_mode & 0o777 == 0o644
    assert data["containers"] == [
        {"name": "byte-api-1", "state": "running", "health": "healthy"},
        {"name": "old", "state": "exited", "health": None},
    ]
    assert data["disks"][0] == {"mount": "/", "size": 1000, "used": 410, "pct": 41}
    assert data["backup"]["last_result"] == "success"
    assert data["backup"]["last_dir_time"].startswith("2026-12-04T03:30:00")
    assert data["tailscale"] == {"online": True}
    assert data["mem"]["total"] > 0
    assert data["uptime_s"] > 0
    assert len(data["load"]) == 3
    assert not list(out.glob(".status.*"))
    # the Python side must accept what the script wrote
    status = asyncio.run(JsonHostStatus(out / "status.json").read())
    assert status.backup_result == "success"


def test_host_status_script_nulls_missing_tools(tmp_path: Path) -> None:
    bin_dir, out = tmp_path / "bin", tmp_path / "out"
    bin_dir.mkdir()
    # only the basics are reachable: no docker, systemctl, tailscale
    for tool in (
        "bash",
        "python3",
        "mktemp",
        "chmod",
        "mv",
        "rm",
        "mkdir",
        "timeout",
        "find",
        "sort",
        "tail",
        "dirname",
        "env",
        "df",
    ):
        found = subprocess.run(["which", tool], capture_output=True, text=True, check=True)
        (bin_dir / tool).symlink_to(found.stdout.strip())
    env = {
        "PATH": str(bin_dir),
        "HOME": str(tmp_path),
        "OUT": str(out),
        "DRIVE": str(tmp_path / "x"),
    }
    subprocess.run([str(bin_dir / "bash"), str(SCRIPT)], check=True, env=env, capture_output=True)
    data = json.loads((out / "status.json").read_text())
    assert data["containers"] is None
    assert data["tailscale"] is None
    assert data["backup"] == {"last_dir_time": None, "last_result": None}

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.adapters.logging.structlog_logger import configure_logging
from app.api.control import router as control_router
from app.api.deps import (
    get_action_scheduler,
    get_block_alert_runner,
    get_briefing,
    get_briefing_schedule,
    get_calendar,
    get_chat_model,
    get_climate,
    get_host_status,
    get_indexer,
    get_knowledge,
    get_light,
    get_live_port,
    get_logger,
    get_lynus,
    get_music,
    get_notion,
    get_project_session,
    get_push,
    get_reminder_hub,
    get_reminder_store,
    get_routine_nudge_time,
    get_routine_sync,
    get_runner,
    get_settings,
    get_speech,
    get_store,
    get_wall_clock,
    get_weekly_report,
    get_weekly_schedule,
)
from app.api.errors import install_error_handlers
from app.api.live import router as live_router
from app.api.lynus import router as lynus_router
from app.api.notifications import router as notifications_router, run_reminders
from app.api.panel import router as panel_router
from app.api.router import router
from app.api.session import router as session_router
from app.api.terminal import router as terminal_router
from app.api.today import router as today_router
from app.api.web import mount_web
from app.application.block_alerts import run_block_alerts
from app.application.briefing import run_briefing
from app.application.knowledge_indexer import run_indexer
from app.application.routine_nudge import run_routine_nudge
from app.application.routine_sync import run_routine_sync
from app.application.scheduled_actions import run_actions
from app.application.server_status import run_server_alerts
from app.application.weekly_report import run_weekly_report

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Awaitable, Callable

    from app.config import Settings


def _migration(settings: Settings) -> Callable[[], Awaitable[None]] | None:
    """The vector store's migration, run by the indexer loop: a database that is still starting
    delays the project index, never the lights, reminders or voice."""
    if settings.database_url is None:
        return None
    url = settings.database_url.get_secret_value()

    async def migrate() -> None:
        from app.adapters.postgres.migrate import upgrade  # noqa: PLC0415 - optional extra

        await asyncio.to_thread(upgrade, url)

    return migrate


def _server_alerts() -> list[asyncio.Task[None]]:
    host, phone = get_host_status(), get_push()
    if host is None or phone is None:
        return []
    return [asyncio.create_task(run_server_alerts(host, phone, get_wall_clock(), get_logger()))]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:  # noqa: PLR0912 - one branch per loop
    settings = get_settings()  # a bad config stops the boot here, not at the first request
    configure_logging(settings.log_level, json=not sys.stdout.isatty())
    if settings.web:
        mount_web(app, WEB_DIR)
    get_chat_model()
    get_live_port()
    runner = get_runner()
    # Which adapter drives each device group: an in-memory name here means "not configured".
    get_logger().info(
        "adapters.selected",
        light=type(get_light()).__name__,
        climate=type(get_climate()).__name__,
        music=type(get_music()).__name__,
        calendar=type(get_calendar()).__name__,
        speech=type(get_speech()).__name__,
        knowledge=type(get_knowledge()).__name__,
        terminal=(session := get_project_session()) is not None,
        lynus=(lynus := get_lynus()) is not None,
        web=settings.web,
    )
    reminders = asyncio.create_task(
        run_reminders(get_reminder_hub(), get_wall_clock(), get_logger())
    )
    background = [
        reminders,
        asyncio.create_task(run_actions(get_action_scheduler(), get_logger())),
    ]
    if (schedule := get_briefing_schedule()) is not None:
        background.append(
            asyncio.create_task(
                run_briefing(
                    get_briefing(),
                    get_reminder_store(),
                    schedule,
                    get_wall_clock(),
                    get_logger(),
                )
            )
        )
    if (weekly := get_weekly_schedule()) is not None:
        background.append(
            asyncio.create_task(
                run_weekly_report(
                    get_weekly_report(),
                    get_reminder_store(),
                    weekly,
                    get_wall_clock(),
                    get_logger(),
                )
            )
        )
    if (nudge_at := get_routine_nudge_time()) is not None and (notion := get_notion()) is not None:
        background.append(
            asyncio.create_task(
                run_routine_nudge(
                    notion, get_reminder_store(), nudge_at, get_wall_clock(), get_logger()
                )
            )
        )
    if (block_alerts := get_block_alert_runner()) is not None:
        background.append(asyncio.create_task(run_block_alerts(block_alerts, get_logger())))
    background += _server_alerts()
    if (indexer := get_indexer()) is not None:
        background.append(
            asyncio.create_task(
                run_indexer(
                    indexer,
                    settings.knowledge_scan_seconds,
                    get_logger(),
                    prepare=_migration(settings),
                )
            )
        )
    if (routine_sync := get_routine_sync()) is not None:
        background.append(
            asyncio.create_task(
                run_routine_sync(routine_sync, settings.notion_sync_hours * 3600, get_logger())
            )
        )
    yield
    for task in background:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    await runner.drain()
    if lynus is not None:
        await lynus.aclose()
    if session is not None:
        await session.aclose()  # never leave a claude process behind the server
    if (flush := getattr(get_store(), "aclose", None)) is not None:
        await flush()
    if (close := getattr(get_knowledge(), "aclose", None)) is not None:
        await close()
    if (notion := get_notion()) is not None:
        await notion.aclose()
    if (phone := get_push()) is not None:
        await phone.aclose()


WEB_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="byte", lifespan=lifespan)
# The panel runs on other devices. Any origin may call: the guard is the bearer token in a
# header the page must already hold, never a cookie the browser would attach on its own.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(router, prefix="/api/v1")
app.include_router(live_router, prefix="/api/v1")
app.include_router(control_router, prefix="/api/v1")
app.include_router(notifications_router, prefix="/api/v1")
app.include_router(terminal_router, prefix="/api/v1")
app.include_router(panel_router, prefix="/api/v1")
app.include_router(lynus_router, prefix="/api/v1")
app.include_router(today_router, prefix="/api/v1")
app.include_router(session_router, prefix="/api/v1")
install_error_handlers(app)


def run(argv: list[str] | None = None) -> None:
    """`python main.py [--web]`: same as uvicorn, plus the panel on request (or BYTE_WEB=true)."""
    parser = argparse.ArgumentParser(prog="byte")
    parser.add_argument("--web", action="store_true", help="serve the web control panel at /")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    if args.web:
        os.environ["BYTE_WEB"] = "true"
    cert, key = os.environ.get("BYTE_TLS_CERT"), os.environ.get("BYTE_TLS_KEY")
    uvicorn.run(
        "main:app",
        host=args.host,
        port=args.port,
        access_log=False,
        ssl_certfile=cert or None,
        ssl_keyfile=key if cert else None,
    )


if __name__ == "__main__":
    run()

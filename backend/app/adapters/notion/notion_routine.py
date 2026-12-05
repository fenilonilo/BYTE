from __future__ import annotations

from datetime import date
from typing import Any

import aiohttp

from app.domain.exceptions import RoutineSourceError
from app.domain.routine import RoutineTask
from app.ports.routine_source import RoutineSourcePort
from app.ports.routine_writer import RoutineWriterPort

API = "https://api.notion.com/v1"
VERSION = "2022-06-28"
OK = 200
PAGE_SIZE = 100
MAX_DEPTH = 2  # toggles and nested bullets; the page is a short note, not a wiki
HEADINGS = {"heading_1": "### ", "heading_2": "### ", "heading_3": "#### "}
PREFIX = {
    "bulleted_list_item": "- ",
    "numbered_list_item": "- ",
    "to_do": "- ",
    "quote": "> ",
    "callout": "> ",
    "toggle": "- ",
    "paragraph": "",
}
# Layout blocks carry no text but hold the page's content inside them.
DESCEND = {*PREFIX, *HEADINGS, "column_list", "column", "synced_block"}


def _plain(rich: list[dict[str, Any]] | None) -> str:
    return "".join(r.get("plain_text", "") for r in rich or []).strip()


def _prop_text(prop: dict[str, Any] | None) -> str:
    if not prop:
        return ""
    kind = prop.get("type", "")
    if kind in ("title", "rich_text"):
        return _plain(prop.get(kind))
    if kind == "select":
        return (prop.get("select") or {}).get("name", "")
    return ""


def parse_task(page: dict[str, Any]) -> RoutineTask | None:
    """One row of the Tasks database; a row without a date is not part of any week."""
    props: dict[str, Any] = page.get("properties", {})
    when = (props.get("Data") or {}).get("date") or {}
    if not when.get("start"):
        return None
    minutes = (props.get("Duração (min)") or {}).get("number")
    return RoutineTask(
        day=date.fromisoformat(when["start"][:10]),
        start=_prop_text(props.get("Início")),
        minutes=int(minutes) if isinstance(minutes, int | float) else None,
        title=_prop_text(props.get("Task")),
        kind=_prop_text(props.get("Tipo")),
        status=_prop_text(props.get("Status")),
        minimum=_prop_text(props.get("Versão mínima")),
        notes=_prop_text(props.get("Notas")),
        id=str(page.get("id", "")),
    )


def block_line(block: dict[str, Any]) -> str:
    """One Notion block as one Markdown line; child pages, databases and media say nothing."""
    kind = block.get("type", "")
    prefix = HEADINGS.get(kind, PREFIX.get(kind))
    if prefix is None:
        return ""
    text = _plain(block.get(kind, {}).get("rich_text"))
    if kind == "to_do" and block.get(kind, {}).get("checked"):
        text = f"[feito] {text}"
    return f"{prefix}{text}" if text else ""


def _rich(value: str) -> dict[str, Any]:
    return {"rich_text": [{"text": {"content": value}}]}


def task_properties(
    *,
    day: date | None = None,
    start: str | None = None,
    minutes: int | None = None,
    title: str | None = None,
    kind: str | None = None,
    status: str | None = None,
    minimum: str | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Notion property payloads for the given fields only, typed like `parse_task` reads them."""
    props: dict[str, Any] = {}
    if title is not None:
        props["Task"] = {"title": [{"text": {"content": title}}]}
    if day is not None:
        props["Data"] = {"date": {"start": day.isoformat()}}
    if start is not None:
        props["Início"] = _rich(start)
    if minutes is not None:
        props["Duração (min)"] = {"number": minutes}
    if kind:
        props["Tipo"] = {"select": {"name": kind}}
    if status is not None:
        props["Status"] = {"select": {"name": status}}
    if minimum is not None:
        props["Versão mínima"] = _rich(minimum)
    if notes is not None:
        props["Notas"] = _rich(notes)
    return props


class NotionRoutine(RoutineSourcePort, RoutineWriterPort):
    """Notion REST API with an internal integration token, shared with the Rotina page."""

    def __init__(self, token: str, page_id: str, tasks_db: str, timeout: float = 10.0) -> None:
        self._headers = {"Authorization": f"Bearer {token}", "Notion-Version": VERSION}
        self._page_id = page_id
        self._tasks_db = tasks_db
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None

    def _http(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=self._timeout, headers=self._headers)
        return self._session

    async def _call(self, method: str, path: str, body: object = None) -> dict[str, Any]:
        try:
            async with self._http().request(method, f"{API}{path}", json=body) as res:
                if res.status != OK:
                    raise RoutineSourceError(f"notion {res.status}")
                data: dict[str, Any] = await res.json()
                return data
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            raise RoutineSourceError("notion unreachable") from exc

    async def _lines(self, block_id: str, depth: int) -> list[str]:
        # ponytail: first 100 blocks per level; follow next_cursor if the page ever grows past it
        data = await self._call("GET", f"/blocks/{block_id}/children?page_size={PAGE_SIZE}")
        lines: list[str] = []
        for block in data.get("results", []):
            if line := block_line(block):
                lines.append("  " * depth + line)
            if block.get("has_children") and depth < MAX_DEPTH and block.get("type") in DESCEND:
                lines += await self._lines(block["id"], depth + 1)
        return lines

    async def notes(self) -> str:
        return "\n".join(await self._lines(self._page_id, 0))

    async def tasks(self, start: date, end: date) -> tuple[RoutineTask, ...]:
        body = {
            "filter": {
                "and": [
                    {"property": "Data", "date": {"on_or_after": start.isoformat()}},
                    {"property": "Data", "date": {"before": end.isoformat()}},
                ]
            },
            "sorts": [{"property": "Data", "direction": "ascending"}],
            "page_size": PAGE_SIZE,
        }
        data = await self._call("POST", f"/databases/{self._tasks_db}/query", body)
        return tuple(t for page in data.get("results", []) if (t := parse_task(page)))

    async def set_status(self, task_id: str, status: str) -> None:
        body = {"properties": task_properties(status=status)}
        await self._call("PATCH", f"/pages/{task_id}", body)

    async def update(
        self,
        task_id: str,
        *,
        day: date | None = None,
        start: str | None = None,
        minutes: int | None = None,
        title: str | None = None,
        minimum: str | None = None,
        notes: str | None = None,
    ) -> None:
        props = task_properties(
            day=day, start=start, minutes=minutes, title=title, minimum=minimum, notes=notes
        )
        await self._call("PATCH", f"/pages/{task_id}", {"properties": props})

    async def create(
        self,
        day: date,
        *,
        start: str,
        minutes: int | None,
        title: str,
        kind: str,
        minimum: str,
        notes: str,
    ) -> RoutineTask:
        props = task_properties(
            day=day,
            start=start,
            minutes=minutes,
            title=title,
            kind=kind,
            status="Planejada",
            minimum=minimum,
            notes=notes,
        )
        page = await self._call(
            "POST", "/pages", {"parent": {"database_id": self._tasks_db}, "properties": props}
        )
        if (task := parse_task(page)) is None:
            raise RoutineSourceError("notion returned an unreadable task")
        return task

    async def aclose(self) -> None:
        if self._session is not None:
            await self._session.close()

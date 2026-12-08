"""MCP server that lets Muse pull tasks from the SQLite queue Byte fills."""

import hmac
import json
import logging
import os
import re
import sys
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime

import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.types import ASGIApp, Receive, Scope, Send

import task_queue as q

log = logging.getLogger("muse-bridge")

MIN_TOKEN = 32
_TASK_ID = re.compile(r"[0-9a-f]{12}")
_NOT_FOUND = "Tarefa inexistente, já concluída ou não reservada."
FUNNEL_PORT = 10000
INSTRUCTIONS = """\
Você executa tarefas enviadas pelo Byte, o assistente da casa do dono.
1. Chame take_next_task.
2. Se vier {"empty": true}, encerre: não há nada a fazer.
3. Execute a "instruction" com as suas próprias ferramentas e conectores.
4. Chame submit_result com o task_id e um resultado objetivo em texto.
   Se não conseguir, chame report_failure explicando o motivo
   (retry=true só para falha temporária).
5. Repita até a fila esvaziar, no máximo 5 tarefas por execução.
Regras: uma tarefa por vez; nunca faça compras, pagamentos, envio de mensagens ou e-mails
nem nada irreversível sem aprovação explícita do dono; nunca ponha senhas ou dados de
cartão no resultado.
"""


class _BearerAuth:
    def __init__(self, app: ASGIApp, token: str) -> None:
        self._app = app
        self._expected = b"Bearer " + token.encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._app(scope, receive, send)
            return
        if scope["type"] != "http":
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return
        if scope["path"] == "/health":
            await _json(send, 200, {"status": "ok"})
            return
        given = dict(scope["headers"]).get(b"authorization", b"")
        if not hmac.compare_digest(given, self._expected):
            await _json(send, 401, {"error": "unauthorized"})
            return
        await self._app(scope, receive, send)


async def _json(send: Send, status: int, body: dict[str, str]) -> None:
    raw = json.dumps(body).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(raw)).encode())]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": raw})


def build_app(token: str, public_host: str, db_path: str, clock: Callable[[], datetime]) -> ASGIApp:
    public = f"{public_host}:{FUNNEL_PORT}"
    mcp = FastMCP(
        "muse-bridge",
        instructions=INSTRUCTIONS,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["127.0.0.1:*", "localhost:*", public_host, public],
            allowed_origins=[f"https://{public_host}", f"https://{public}"],
        ),
    )

    @mcp.tool()
    def take_next_task() -> dict[str, object]:
        """Reserve the oldest pending task, or report that the queue is empty."""
        with closing(q.connect(db_path)) as con:
            task = q.take_next(con, clock())
        log.info("take_next_task %s", task["task_id"] if task else "empty")
        return {"empty": True} if task is None else {"empty": False, **task}

    @mcp.tool()
    def submit_result(task_id: str, result: str) -> dict[str, object]:
        """Finish a reserved task with its result text."""
        if not _TASK_ID.fullmatch(task_id):
            log.info("submit_result invalid task id")
            return {"ok": False, "error": _NOT_FOUND}
        with closing(q.connect(db_path)) as con:
            ok = q.submit(con, task_id, result, clock())
        log.info("submit_result %s ok=%s", task_id, ok)
        return {"ok": ok} if ok else {"ok": False, "error": _NOT_FOUND}

    @mcp.tool()
    def report_failure(task_id: str, reason: str, retry: bool = False) -> dict[str, object]:
        """Report that a reserved task failed; retry=true puts it back in the queue."""
        if not _TASK_ID.fullmatch(task_id):
            log.info("report_failure invalid task id")
            return {"ok": False}
        with closing(q.connect(db_path)) as con:
            ok = q.fail(con, task_id, reason, retry, clock())
        log.info("report_failure %s ok=%s retry=%s", task_id, ok, retry)
        return {"ok": ok} if ok else {"ok": False, "error": _NOT_FOUND}

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def queue_status() -> dict[str, int]:
        """Count tasks by status."""
        with closing(q.connect(db_path)) as con:
            return q.counts(con, clock())

    return _BearerAuth(mcp.streamable_http_app(), token)


def main() -> None:
    token = os.environ.get("MUSE_BRIDGE_TOKEN", "")
    if len(token) < MIN_TOKEN:
        sys.exit(f"MUSE_BRIDGE_TOKEN must be at least {MIN_TOKEN} characters")
    public_host = os.environ.get("MUSE_BRIDGE_PUBLIC_HOST", "")
    if not public_host:
        sys.exit("MUSE_BRIDGE_PUBLIC_HOST must be set")
    logging.basicConfig(level=logging.INFO)
    app = build_app(
        token,
        public_host,
        os.environ.get("MUSE_BRIDGE_DB", "/data/muse/queue.db"),
        lambda: datetime.now(UTC),
    )
    uvicorn.run(app, host="0.0.0.0", port=8765)


if __name__ == "__main__":
    main()

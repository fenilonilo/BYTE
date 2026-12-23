from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from app.application.persona import persona_line
from app.application.prompts import (
    base_prompt,
    now_line,
    projects_line,
    stored_memory_line,
    stored_question_line,
)
from app.domain.entities import Message
from app.domain.exceptions import AgentError, DomainError
from app.domain.fast_path import FastCommand, match
from app.domain.model import ModelMessage
from app.domain.phrases import PHRASES
from app.domain.tools import ToolCall

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from app.application.pending_actions import PendingActionStore
    from app.application.questions import Questions
    from app.application.tool_runner import ToolRunner
    from app.domain.phrases import Phrases
    from app.ports.chat_model import ChatModelPort
    from app.ports.conversation_store import ConversationStorePort
    from app.ports.logger import LoggerPort
    from app.ports.memory import MemoryStorePort
    from app.ports.scenes import ScenesPort


@dataclass(frozen=True, slots=True)
class ChatReply:
    message: Message
    pending_summary: str | None


def _role(role: str) -> Literal["user", "assistant"]:
    return "assistant" if role == "assistant" else "user"


class ProcessChatMessage:
    """One chat request: history + new text -> model/tool loop -> reply, then persist."""

    def __init__(
        self,
        model: ChatModelPort,
        store: ConversationStorePort,
        runner: ToolRunner,
        pending: PendingActionStore,
        log: LoggerPort,
        *,
        clock: Callable[[], datetime],
        phrases: Phrases,
        max_steps: int = 6,
        history_limit: int = 20,
        timeout_seconds: float = 30.0,
        projects: Sequence[str] = (),
        memory: MemoryStorePort | None = None,
        memory_chars: int = 1500,
        fast_path: bool = False,
        scenes: ScenesPort | None = None,
        questions: Questions | None = None,
        persona_path: Path | None = None,
    ) -> None:
        self._model = model
        self._store = store
        self._runner = runner
        self._pending = pending
        self._log = log
        self._clock = clock
        self._max_steps = max_steps
        self._history_limit = history_limit
        self._timeout = timeout_seconds
        self._projects_line = projects_line(projects)
        self._memory = memory
        self._memory_chars = memory_chars
        self._fast_path = fast_path
        self._scenes = scenes
        self._questions = questions
        self._phrases = phrases
        self._persona_path = persona_path

    async def execute(
        self, conversation_id: str, text: str, segment: str | None, *, panel: bool = False
    ) -> ChatReply:
        """`panel`: the request comes from the web panel, which alone gets panel-only tools."""
        try:
            return await asyncio.wait_for(
                self._run(conversation_id, text, segment, panel), self._timeout
            )
        except TimeoutError as exc:
            raise AgentError("chat request timed out") from exc

    async def _run(
        self, conversation_id: str, text: str, segment: str | None, panel: bool
    ) -> ChatReply:
        command = None
        if self._fast_path and self._pending.peek(conversation_id) is None:
            command = match(text, await self._scene_names())
        self._pending.on_user_utterance(conversation_id, text)
        if command is not None and (
            fast := await self._fast(command, conversation_id, text, segment, panel)
        ):
            return fast
        user_msg = Message(
            id=str(uuid4()), role="user", content=text, timestamp=datetime.now(tz=UTC)
        )
        history = await self._store.recent(conversation_id, self._history_limit)
        messages = [
            ModelMessage(role="system", content=await self._system_prompt(conversation_id)),
            *(ModelMessage(role=_role(m.role), content=m.content) for m in history),
            ModelMessage(role="user", content=text),
        ]
        tools = self._runner.specs(segment, panel=panel)
        self._log.info("chat.start", conversation_id=conversation_id)

        for _ in range(self._max_steps):
            turn = await self._model.complete(messages, tools)
            if not turn.tool_calls:
                return await self._finish(conversation_id, user_msg, turn.text)
            messages.append(
                ModelMessage(role="assistant", content=turn.text, tool_calls=turn.tool_calls)
            )
            for call in turn.tool_calls:
                result = await self._runner.run(call, conversation_id, segment, panel=panel)
                messages.append(
                    ModelMessage(role="tool", content=result.output, tool_call_id=result.call_id)
                )
        raise AgentError("tool loop exceeded the step limit")

    async def _scene_names(self) -> list[str]:
        if self._scenes is None:
            return []
        try:
            return [s.name for s in await self._scenes.all()]
        except DomainError:
            return []

    async def _fast(
        self,
        command: FastCommand,
        conversation_id: str,
        text: str,
        segment: str | None,
        panel: bool,
    ) -> ChatReply | None:
        """Runs the command without the model; None when the tool is not offered here."""
        if command.tool not in {t.name for t in self._runner.specs(segment, panel=panel)}:
            return None
        call = ToolCall(id=uuid4().hex, name=command.tool, arguments=json.dumps(command.args))
        output = (await self._runner.run(call, conversation_id, segment, panel=panel)).output
        self._log.info("chat.fast_path", conversation_id=conversation_id, tool=command.tool)
        if output.startswith(("erro", "estado desconhecido", "needs_confirmation")):
            answer = f"Não consegui: {output}"
        else:
            reply = command.reply
            if reply is not None and reply in PHRASES:
                reply = self._phrases.say(reply)
            answer = reply or output
        user_msg = Message(
            id=str(uuid4()), role="user", content=text, timestamp=datetime.now(tz=UTC)
        )
        return await self._finish(conversation_id, user_msg, answer)

    async def _system_prompt(self, conversation_id: str) -> str:
        known = await stored_memory_line(self._memory, self._memory_chars)
        prompt = base_prompt(await persona_line(self._persona_path, log=self._log))
        base = " ".join(
            p for p in (prompt, now_line(self._clock()), known, self._projects_line) if p
        )
        action = self._pending.peek(conversation_id)
        if action is None:
            # never beside an action to confirm: one "sim" must not mean two things
            asked = await stored_question_line(self._questions, self._log)
            return f"{base} {asked}" if asked else base
        if not action.armed:
            return base
        return (
            f"{base} Há uma ação pendente de confirmação: {action.summary}. "
            "Se a fala do usuário a confirmar, chame confirm_action."
        )

    async def _finish(self, conversation_id: str, user_msg: Message, text: str) -> ChatReply:
        if not text.strip():
            raise AgentError("model returned no text")
        assistant_msg = Message(
            id=str(uuid4()), role="assistant", content=text, timestamp=datetime.now(tz=UTC)
        )
        await self._store.append(conversation_id, (user_msg, assistant_msg))
        action = self._pending.peek(conversation_id)
        summary = action.summary if action is not None and not action.armed else None
        self._log.info("chat.done", conversation_id=conversation_id)
        return ChatReply(message=assistant_msg, pending_summary=summary)

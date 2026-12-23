from __future__ import annotations

import asyncio
import hashlib
from typing import TYPE_CHECKING, cast

from app.application.questions import Question
from app.application.tool import Tool
from app.application.tools.args import same, str_arg
from app.application.tools.lists import resolve_list
from app.domain.diary import (
    MAX_SUMMARY_CHARS,
    MAX_TASK_CHARS,
    MAX_TASKS,
    MAX_TEXT_CHARS,
    DiaryEntry,
    tidy,
)
from app.domain.exceptions import ToolArgumentError
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    from app.application.questions import Questions
    from app.ports.diary import DiaryPort
    from app.ports.lists import TaskListsPort
    from app.ports.logger import LoggerPort

_KIND = "diary"
_TODO = "tarefas"  # also matches Google's "Minhas tarefas"
_NAMED = 3
_SAVED = "Guardei no diário."


def _tasks(value: object) -> list[str]:
    """Whatever cannot be read as a task is dropped: it must never cost the entry."""
    if not isinstance(value, list):
        return []
    titles = (tidy(t, MAX_TASK_CHARS) for t in cast("list[object]", value) if isinstance(t, str))
    return [t for t in titles if t][:MAX_TASKS]


def _count(n: int) -> str:
    return f"{n} tarefa{'' if n == 1 else 's'}"


def _question(entry_id: str, tasks: list[str]) -> Question:
    named = ", ".join(tasks[:_NAMED])
    if len(tasks) > _NAMED:
        named += f" e mais {len(tasks) - _NAMED}"
    text = f"Achei {_count(len(tasks))}: {named}. Coloco na lista?"
    return Question(f"{_KIND}-{entry_id}", text, ("sim", "não"))


class WriteDiary(Tool):
    spec = ToolSpec(
        name="write_diary",
        description=(
            "Guarda no diário particular do dono, só quando ele pedir claramente "
            '("anota no diário", "diário:", "quero desabafar e guardar"), '
            "nunca para um comentário qualquer."
        ),
        parameters={
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "As palavras dele."},
                "summary": {"type": "string", "description": "Resumo de uma linha."},
                "tasks": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Tarefas que ele citou.",
                },
            },
            "required": ["text", "summary"],
            "additionalProperties": False,
        },
        segment="agenda",
    )

    def __init__(
        self,
        diary: DiaryPort,
        clock: Callable[[], datetime],
        log: LoggerPort,
        *,
        questions: Questions | None = None,
        lists: TaskListsPort | None = None,
    ) -> None:
        """Without `questions` and `lists` the tasks heard are not offered."""
        self._diary = diary
        self._clock = clock
        self._log = log
        self._questions = questions
        self._lists = lists
        if questions is not None and lists is not None:
            questions.register(_KIND, self._answer)

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        text = tidy(str_arg(args, "text"), MAX_TEXT_CHARS)
        if not text:
            raise ToolArgumentError("argumento 'text' ausente")
        summary = args.get("summary")
        summary = tidy(summary if isinstance(summary, str) else "", MAX_SUMMARY_CHARS)
        now = self._clock()
        # providers reuse call ids ("call-0"): the key alone would drop a later entry
        digest = hashlib.sha256(f"{key}\n{now.date()}\n{text}".encode()).hexdigest()[:16]
        await self._diary.add(DiaryEntry(digest, now, text, summary or text[:MAX_SUMMARY_CHARS]))
        tasks = _tasks(args.get("tasks"))
        if not tasks or self._questions is None or self._lists is None:
            return _SAVED
        question = _question(digest, tasks)
        try:
            await self._questions.ask_now(_KIND, question, {"tasks": tasks})
        except Exception as exc:  # the entry is kept: an error would make the model write it again
            self._log.warning("diary.question_failed", error=type(exc).__name__)
            return f"{_SAVED} Não consegui anotar a pergunta das tarefas."
        return f"{_SAVED} {question.text}"

    async def _answer(self, data: Mapping[str, object], option: str) -> str:
        """Never raises: the question would stay open and a second yes would add twice."""
        if option != "sim" or self._lists is None:
            return "Certo, não coloquei na lista."
        try:
            title = await resolve_list(self._lists, _TODO)
            known = [i.title for i in await self._lists.items(title)]
        except Exception as exc:
            self._log.warning("diary.list_failed", error=type(exc).__name__)
            return "Não consegui abrir a lista de tarefas; nada foi colocado."
        tasks = cast("list[str]", data["tasks"])
        new = list[str]()
        for task in tasks:
            if not any(same(task, t) for t in (*known, *new)):
                new.append(task)
        # at once: one by one, ten of them would outlive the tool timeout and report nothing
        results = await asyncio.gather(
            *(self._lists.add(title, t) for t in new), return_exceptions=True
        )
        errors = [r for r in results if isinstance(r, BaseException)]
        failed = [t for t, r in zip(new, results, strict=True) if isinstance(r, BaseException)]
        if errors:
            self._log.warning(
                "diary.tasks_failed", error=type(errors[0]).__name__, count=len(errors)
            )
        added, skipped = len(new) - len(failed), len(tasks) - len(new)
        parts = [f"Coloquei {_count(added)} na lista."]
        if skipped:
            parts.append(f"{skipped} já estava{'' if skipped == 1 else 'm'}.")
        if failed:
            parts.append(f"Não consegui: {', '.join(failed)}.")
        return " ".join(parts)

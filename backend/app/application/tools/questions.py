from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import object_schema, str_arg
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.application.questions import Questions


class AnswerQuestion(Tool):
    spec = ToolSpec(
        name="answer_question",
        description="Registra a resposta do dono à pergunta que você fez.",
        parameters=object_schema({"answer": ("string", "uma das opções")}),
        segment="agenda",
    )

    def __init__(self, questions: Questions) -> None:
        self._questions = questions

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        return await self._questions.answer(str_arg(args, "answer"))

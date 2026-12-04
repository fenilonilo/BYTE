from __future__ import annotations

import pytest
from mcp.types import CallToolResult, TextContent

from app.adapters.finflow.client import FinFlowClient, parse_result
from app.domain.exceptions import FinanceError

pytestmark = pytest.mark.unit


def result(
    *texts: str, structured: dict[str, object] | None = None, error: bool = False
) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=t) for t in texts],
        structuredContent=structured,
        isError=error,
    )


def test_a_wrapped_list_is_unwrapped() -> None:
    assert parse_result(result("x", structured={"result": [{"a": 1}]})) == [{"a": 1}]


def test_a_dict_result_comes_back_whole() -> None:
    assert parse_result(result("x", structured={"id": 1, "created": True})) == {
        "id": 1,
        "created": True,
    }
    assert parse_result(result("x", structured={"only": 1})) == {"only": 1}


def test_without_structured_content_the_text_blocks_are_parsed() -> None:
    assert parse_result(result('{"a": 1}')) == {"a": 1}
    assert parse_result(result('{"a": 1}', '{"a": 2}')) == [{"a": 1}, {"a": 2}]


def test_unreadable_text_is_a_finance_error() -> None:
    with pytest.raises(FinanceError, match="ilegível"):
        parse_result(result("not json"))


def test_a_tool_error_carries_the_message_meant_for_the_model() -> None:
    with pytest.raises(FinanceError, match="Opções: Mercado"):
        parse_result(result("Categoria 'x' não encontrada. Opções: Mercado.", error=True))
    with pytest.raises(FinanceError, match="recusou"):
        parse_result(result(error=True))


async def test_an_unreachable_server_is_a_finance_error_and_never_leaks_the_token() -> None:
    client = FinFlowClient("http://127.0.0.1:1/mcp", "secret-token-value", timeout=2.0)
    with pytest.raises(FinanceError) as info:
        await client.call("list_categories", {})
    assert "secret-token-value" not in str(info.value)
    assert info.value.__cause__ is not None

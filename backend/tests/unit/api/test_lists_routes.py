from __future__ import annotations

import pytest

from tests.unit.api.test_control import Panel


@pytest.mark.unit
def test_add_list_and_check_off() -> None:
    panel = Panel()
    res = panel.send("POST", "/lists/compras/items", {"items": "leite, café"})
    assert res.status_code == 200
    assert res.json()["message"] == "compras: +leite, café"
    body = panel.get("/lists").json()
    assert [(x["title"], [i["title"] for i in x["items"]]) for x in body["lists"]] == [
        ("compras", ["leite", "café"]),
        ("tarefas", []),
    ]
    item_id = body["lists"][0]["items"][0]["id"]
    assert panel.send("POST", f"/lists/compras/items/{item_id}/done").status_code == 200
    items = panel.get("/lists").json()["lists"][0]["items"]
    assert [i["title"] for i in items] == ["café"]


@pytest.mark.unit
def test_unknown_list_and_item() -> None:
    panel = Panel()
    assert panel.send("POST", "/lists/cofre/items", {"items": "x"}).status_code == 422
    assert panel.send("POST", "/lists/cofre/items/i1/done").status_code == 404
    assert panel.send("POST", "/lists/compras/items/zzz/done").status_code == 404


@pytest.mark.unit
def test_body_is_validated() -> None:
    panel = Panel()
    assert panel.send("POST", "/lists/compras/items", {"items": ""}).status_code == 422
    assert panel.send("POST", "/lists/compras/items", {"id": "x", "items": "a"}).status_code == 422

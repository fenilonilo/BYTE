from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from app.domain.parcels import (
    Parcel,
    ParcelStatus as S,
    Sighting,
    day_line,
    due_notices,
    match,
    matches,
    merge,
    parse_value,
    told_about,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
CODE = "AB123456789BR"


def seen(status: S = S.DESCONHECIDO, at: datetime = NOW, **fields: object) -> Sighting:
    fields.setdefault("source", "gmail")
    fields.setdefault("code", CODE)
    return Sighting(status=status, at=at, **fields)  # type: ignore[arg-type]


def test_a_new_parcel_takes_the_sighting_cleaned() -> None:
    p = merge(None, seen(S.ENVIADO, product="Fone\x00\n  novo " + "x" * 200, code="ab 123456789br"))
    assert p.code == CODE
    assert p.product.startswith("Fone novo x")
    assert len(p.product) == 80
    assert p.sources == {"gmail"}
    assert len(p.id) == 16
    assert merge(None, seen()).id != p.id


@pytest.mark.parametrize(
    ("start", "then", "end"),
    [
        (S.PEDIDO, S.ENVIADO, S.ENVIADO),
        (S.EM_TRANSITO, S.ENVIADO, S.EM_TRANSITO),
        (S.ENVIADO, S.DESCONHECIDO, S.ENVIADO),
        (S.DESCONHECIDO, S.PEDIDO, S.PEDIDO),
        (S.SAIU_PARA_ENTREGA, S.PROBLEMA, S.PROBLEMA),
        (S.PROBLEMA, S.SAIU_PARA_ENTREGA, S.SAIU_PARA_ENTREGA),
        (S.PROBLEMA, S.ENTREGUE, S.ENTREGUE),
        (S.PROBLEMA, S.EM_TRANSITO, S.EM_TRANSITO),
        (S.PROBLEMA, S.ENVIADO, S.PROBLEMA),
        (S.ENTREGUE, S.SAIU_PARA_ENTREGA, S.ENTREGUE),
        (S.ENTREGUE, S.PROBLEMA, S.PROBLEMA),
    ],
)
def test_a_parcel_never_goes_back(start: S, then: S, end: S) -> None:
    p = merge(merge(None, seen(start)), seen(then, NOW + timedelta(hours=1)))
    assert p.status is end


def test_older_news_never_changes_the_status() -> None:
    p = merge(None, seen(S.ENVIADO))
    old = merge(p, seen(S.PROBLEMA, NOW - timedelta(hours=1)))
    assert (old.status, old.updated) == (S.ENVIADO, NOW)


def test_typing_a_code_is_not_news() -> None:
    typed = merge(None, seen(source="manual"))
    first = merge(typed, seen(S.EM_TRANSITO, NOW - timedelta(days=1), source="tracker"))
    assert (first.status, first.updated) == (S.EM_TRANSITO, NOW - timedelta(days=1))


def test_the_same_news_again_changes_nothing() -> None:
    s = seen(S.ENVIADO, eta=date(2026, 12, 24), note="nota", store="amazon", order="1")
    p = merge(None, s)
    assert merge(p, s) == p


def test_delivery_is_dated_and_a_wrong_delivery_undoes_it() -> None:
    p = merge(None, seen(S.ENTREGUE))
    assert p.delivered_at == NOW
    assert merge(p, seen(S.PROBLEMA, NOW + timedelta(hours=1))).delivered_at is None


def test_match_is_by_code_then_order_then_link() -> None:
    by_order = merge(None, seen(code="", store="amazon", order="701-1"))
    by_code = merge(None, seen())
    by_link = merge(None, seen(code="", url="https://x.test/1"))
    all_three = [by_order, by_code, by_link]
    assert match(all_three, seen(code="ab123456789br", store="amazon", order="701-1")) is by_code
    assert match(all_three, seen(code="", store="AMAZON", order="701-1")) is by_order
    assert match(all_three, seen(code="", url="https://x.test/1")) is by_link
    assert match(all_three, seen(code="ZZ999999999BR", order="701-1")) is None


def test_two_codes_of_one_order_are_two_parcels() -> None:
    one = merge(None, seen(store="amazon", order="701-1"))
    other = seen(code="ZZ999999999BR", store="amazon", order="701-1")
    assert match([one], other) is None
    two = merge(None, other)
    # news that names only the order is about one of them: it must not fold one into the other
    assert matches([one, two], seen(code="", store="amazon", order="701-1")) == [one]


def test_order_news_goes_to_the_package_still_on_its_way() -> None:
    one = merge(None, seen(S.ENTREGUE, store="amazon", order="701-1"))
    two = merge(None, seen(S.ENVIADO, code="ZZ999999999BR", store="amazon", order="701-1"))
    news = seen(code="", store="amazon", order="701-1")
    assert matches([one, two], news) == [two]
    assert matches([replace(one, removed_at=NOW, status=S.ENVIADO), two], news) == [two]
    assert matches([one, replace(two, removed_at=NOW)], news) == [one]  # none left: the first


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ab123456789br", ("code", CODE)),
        (" AB 123 456 789 BR ", ("code", CODE)),
        ("https://loja.test/rastreio?c=1", ("url", "https://loja.test/rastreio?c=1")),
        ("https://loja.test:443/r", ("url", "https://loja.test:443/r")),
    ],
)
def test_a_code_or_an_https_link(text: str, expected: tuple[str, str]) -> None:
    assert parse_value(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "1234567",
        "abcdefgh123",
        "A" * 37 + "1234",
        "meu pedido AB123456789BR",
        "AB123456789BR.",
        "١٢٣٤٥٦٧٨",
        "o AB123456789BR",
        "AB123456789BR CD987654321BR",
        "1234 5678",
        "http://loja.test/r",
        "https://",
        "https://[oops",
        "https://user@loja.test/r",
        "https://loja.test:8080/r",
        "https://loja.test:abc/r",
        "veja https://loja.test/r",
        "https://loja.test/a b",
    ],
)
def test_anything_else_is_refused(text: str) -> None:
    assert parse_value(text) is None


def kinds(status: S) -> list[str]:
    return [n.kind for n in due_notices(merge(None, seen(status)), NOW)]


def test_status_notices() -> None:
    assert kinds(S.EM_TRANSITO) == []
    assert kinds(S.SAIU_PARA_ENTREGA) == ["out"]
    assert kinds(S.ENTREGUE) == ["delivered"]
    assert kinds(S.PROBLEMA) == ["problem"]


def test_what_is_said() -> None:
    said = [
        due_notices(merge(None, seen(S.ENTREGUE, **f)), NOW)[0].text  # type: ignore[arg-type]
        for f in ({"product": "Fone", "store": "amazon"}, {"store": "mercadolivre"}, {})
    ]
    assert said == [
        "Sua encomenda, Fone, foi entregue.",
        "Sua encomenda do Mercado Livre foi entregue.",
        "Sua encomenda foi entregue.",
    ]
    assert all(CODE not in text for text in said)


def test_out_expires_with_the_day_and_the_rest_after_24h() -> None:
    (out,) = due_notices(merge(None, seen(S.SAIU_PARA_ENTREGA)), NOW)
    (done,) = due_notices(merge(None, seen(S.ENTREGUE)), NOW)
    assert out.expires_at == datetime(2026, 12, 24, tzinfo=UTC)
    assert done.expires_at == NOW + timedelta(days=1)


def test_late_is_the_day_after_the_promise_at_ten() -> None:
    p = merge(None, seen(S.ENVIADO, eta=date(2026, 12, 23)))
    ten = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
    assert due_notices(p, ten - timedelta(minutes=1)) == ()
    assert [n.kind for n in due_notices(p, ten)] == ["late"]
    done = merge(p, seen(S.ENTREGUE, NOW + timedelta(hours=1)))
    assert [n.kind for n in due_notices(done, ten)] == ["delivered"]


def test_quiet_after_7_days_only_for_what_a_source_follows() -> None:
    week = NOW + timedelta(days=7)
    followed = merge(None, seen(S.ENVIADO))
    typed = merge(None, seen(source="manual"))
    assert due_notices(followed, week - timedelta(minutes=1)) == ()
    assert [n.kind for n in due_notices(followed, week)] == ["quiet"]
    assert due_notices(typed, week) == ()


def test_day_line_is_what_arrives_today() -> None:
    today = NOW.date()
    parcels = [
        merge(None, seen(S.SAIU_PARA_ENTREGA, product="Fone")),
        merge(None, seen(S.ENVIADO, product="Livro", eta=today)),
        merge(None, seen(S.ENTREGUE, product="Capa", eta=today)),
        merge(None, seen(S.ENVIADO, product="Mesa", eta=today + timedelta(days=1))),
    ]
    assert day_line(parcels, today) == (
        'Encomendas de hoje: "Fone", saiu para entrega; "Livro", enviada, previsto para hoje.'
    )
    assert day_line(parcels[2:], today) is None


def held(pid: str, status: S = S.ENVIADO, **fields: str) -> Parcel:
    fields.setdefault("store", "amazon")
    return Parcel(pid, NOW, status=status, **fields)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("parcels", "words", "found"),
    [
        ([held("a")], "Seu pedido", "a"),  # the only one still to come
        ([held("a"), held("b")], "Seu pedido", None),
        ([held("a", S.ENTREGUE)], "Seu pedido", None),
        ([held("a", store="magalu"), held("b", store="")], "Seu pedido", None),
        ([held("a", product="Câmera Wi-Fi"), held("b")], "a CAMERA  WI-FI chegou", "a"),
        ([held("a", label="fone novo"), held("b")], "Fone Novo", "a"),
        ([held("a", S.ENTREGUE, product="Câmera Wi-Fi"), held("b")], "camera wi-fi", "a"),
        ([held("a", product="Fone"), held("b")], "Fone", None),  # too short to tell apart
        (
            [held("a", S.ENTREGUE, product="Cabo USB"), held("b", product="Cabo USB")],
            "cabo usb",
            "b",
        ),
        ([held("a", product="Cabo USB"), held("b", product="Cabo USB")], "cabo usb", None),
    ],
)
def test_news_without_a_number_goes_to_a_listed_parcel(
    parcels: list[Parcel], words: str, found: str | None
) -> None:
    parcel = told_about(parcels, "amazon", "", words)
    assert (parcel.id if parcel else None) == found


def test_another_tracking_code_is_another_parcel() -> None:
    parcels = [held("a", code=CODE)]
    assert told_about(parcels, "amazon", "XY987654321BR", "x") is None
    assert told_about(parcels, "amazon", CODE, "x") is parcels[0]


def test_a_tracking_code_settles_it_whatever_the_store() -> None:
    parcels = [held("a", code=CODE, store=""), held("b")]
    assert told_about(parcels, "amazon", CODE, "x") is parcels[0]

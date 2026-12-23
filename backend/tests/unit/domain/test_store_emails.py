"""Every subject and body here is INVENTED: no real store e-mail was available."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.domain.parcels import MAX_PRODUCT, ParcelStatus as S, Sighting
from app.domain.store_emails import parse_store_email, parse_store_notice

pytestmark = pytest.mark.unit

AT = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)
AMAZON = "701-1234567-7654321"
ML = "2000001234567890"
MAGALU = "1234567890123456"
CODE = "AB123456789BR"
_BODIES = {
    "amazon": f"Texto inventado. Pedido {AMAZON}.",
    "mercadolivre": f"Texto inventado. Compra #{ML}.",
    "magalu": f"Texto inventado. Número do pedido: pedido nº {MAGALU}.",
}


@pytest.mark.parametrize(
    ("store", "order"), [("amazon", AMAZON), ("mercadolivre", ML), ("magalu", MAGALU)]
)
@pytest.mark.parametrize(
    ("subject", "status"),
    [
        ("Pedido confirmado", S.PEDIDO),
        ("Seu pedido foi enviado", S.ENVIADO),
        ("Seu pacote está a caminho", S.EM_TRANSITO),
        ("Saiu para entrega: sua compra", S.SAIU_PARA_ENTREGA),
        ("Seu pedido foi entregue", S.ENTREGUE),
        ("Entregue: sua compra", S.ENTREGUE),
        ("Não foi possível entregar o seu pedido", S.PROBLEMA),
        ("Seu pedido não foi entregue", S.PROBLEMA),
        ("Seu pedido foi entregue à transportadora", None),
        ("Seu pedido foi enviado e será entregue amanhã", S.ENVIADO),
    ],
)
def test_status_and_order(store: str, order: str, subject: str, status: S | None) -> None:
    found = parse_store_email(store, subject, _BODIES[store], at=AT, source="gmail")
    if status is None:
        assert found is None
        return
    assert found is not None
    assert (found.store, found.order, found.status) == (store, order, status)
    assert (found.source, found.at, found.code, found.product, found.eta) == (
        "gmail",
        AT,
        "",
        "",
        None,
    )


@pytest.mark.parametrize(
    "subject",
    [
        "Seu pedido foi cancelado",
        "Reembolso do seu pedido entregue",
        "Avalie: seu pedido foi entregue",
        "Seu pedido foi entregue?",
        "Nota fiscal do pedido enviado",
        "Ofertas a caminho para você",
        "Seu pedido será entregue amanhã",
        "Seu pedido ainda não foi enviado",
        "Atualização sobre a sua compra",
        "Pedido enviado. Saiu para entrega",
    ],
)
def test_anything_else_is_not_guessed(subject: str) -> None:
    assert parse_store_email("amazon", subject, _BODIES["amazon"], at=AT, source="gmail") is None


def test_the_status_is_never_taken_from_the_body() -> None:
    body = f"Pedido {AMAZON}. Enviado > Saiu para entrega > Entregue. Foi entregue."
    assert parse_store_email("amazon", "Atualização", body, at=AT, source="gmail") is None


@pytest.mark.parametrize(
    ("store", "body"),
    [
        ("amazon", "sem número"),
        ("amazon", f"{AMAZON} e 701-7654321-1234567"),
        ("mercadolivre", ML),  # a long number with no "pedido" or "compra" before it
        ("magalu", f"protocolo {MAGALU}"),
        ("outra", f"pedido {AMAZON}"),
    ],
)
def test_without_one_order_number_there_is_nothing(store: str, body: str) -> None:
    assert parse_store_email(store, "Pedido enviado", body, at=AT, source="gmail") is None


def test_code_product_and_date_only_when_named() -> None:
    body = (
        f"Pedido {AMAZON}\nProduto:\nFone de ouvido\n"
        f"Código de rastreio: {CODE}\nPrevisão de entrega: 28/12"
    )
    found = parse_store_email("amazon", "Pedido enviado", body, at=AT, source="gmail")
    assert found is not None
    assert (found.code, found.product, found.eta) == (CODE, "Fone de ouvido", date(2026, 12, 28))
    loose = f"Pedido {AMAZON}. {CODE}. Produtos que você pode gostar. 28/12"
    found = parse_store_email("amazon", 'Enviado: "Fone"', loose, at=AT, source="gmail")
    assert found is not None
    assert (found.code, found.product, found.eta) == ("", "Fone", None)


def test_two_products_name_none() -> None:
    body = f"Pedido {AMAZON}\nProduto: Fone\nProduto: Capa"
    found = parse_store_email("amazon", "Pedido enviado", body, at=AT, source="gmail")
    assert found is not None
    assert found.product == ""


@pytest.mark.parametrize(
    ("at", "written", "eta"),
    [
        (AT, "chega até 3 de janeiro", date(2027, 1, 3)),
        (datetime(2027, 1, 2, tzinfo=UTC), "entrega prevista para 30/12", date(2026, 12, 30)),
        (AT, "previsto para o dia 24/12/2026", date(2026, 12, 24)),
        (AT, "previsão de entrega: 31/02", None),
        (AT, "chega entre 24/12 e 26/12", None),
        (AT, "chega dia 24", None),
    ],
)
def test_the_year_comes_from_the_message(at: datetime, written: str, eta: date | None) -> None:
    body = f"Pedido {AMAZON}. {written}."
    found = parse_store_email("amazon", "Pedido enviado", body, at=at, source="gmail")
    assert found is not None
    assert found.eta == eta


@pytest.mark.parametrize(
    "subject",
    [
        "Seu pedido foi entregue aos Correios",
        "Seu pedido foi entregue para os Correios",
        "Seu pedido foi entregue no ponto de retirada",
        "Seu pedido foi entregue na agência",
        "Seu pedido ainda não foi entregue",
    ],
)
def test_no_delivery_or_problem_is_made_up(subject: str) -> None:
    assert parse_store_email("amazon", subject, _BODIES["amazon"], at=AT, source="gmail") is None


@pytest.mark.parametrize(
    "written",
    [
        "Previsão de entrega: 28/12 a 30/12",
        "Previsão de entrega: 28/12 - 30/12",
        "chega até 28 de dezembro a 2 de janeiro",
        "previsto para 28/12 ou 29/12",
    ],
)
def test_a_range_is_not_a_date(written: str) -> None:
    body = f"Pedido {AMAZON}. {written}."
    found = parse_store_email("amazon", "Pedido enviado", body, at=AT, source="gmail")
    assert found is not None
    assert found.eta is None


@pytest.mark.parametrize(
    ("subject", "status"),
    [
        ('"A caminho do sucesso": atualização', None),
        ('Enviado: "Quando tudo muda"', S.ENVIADO),
    ],
)
def test_the_product_name_is_not_a_status(subject: str, status: S | None) -> None:
    found = parse_store_email("amazon", subject, _BODIES["amazon"], at=AT, source="gmail")
    assert (found.status if found else None) == status


def test_a_long_product_line_is_cut() -> None:
    body = f"Pedido {AMAZON}\nProduto: {'Fone ' * 20}Entrega: Rua Inventada 42"
    found = parse_store_email("amazon", "Pedido enviado", body, at=AT, source="gmail")
    assert found is not None
    assert len(found.product) <= MAX_PRODUCT
    assert "Rua" not in found.product


LATER = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
NUMBER = "701-1234567-1234567"


def _notice(title: str, text: str) -> Sighting | None:
    return parse_store_notice("amazon", title, text, at=LATER, source="notificacao")


@pytest.mark.parametrize(
    ("title", "text", "status"),
    [
        ("Seu pedido foi entregue", "Toque para ver.", S.ENTREGUE),
        ("Amazon", "Seu pacote saiu para entrega. Receba hoje.", S.SAIU_PARA_ENTREGA),
        ("Amazon", 'Seu "Kit cupom" foi enviado\nVeja', S.ENVIADO),
        ("Amazon", "Olá. Seu pedido foi entregue.", None),  # only the first sentence
        ("Avalie sua compra", "Seu pedido foi entregue.", None),  # a vetoed title ends it
        ("Seu pedido ainda não saiu", "Seu pedido foi enviado.", None),
        ("Amazon", "Seu pedido foi entregue? Confirme.", None),
        ("Amazon", "Seu pedido foi enviado e já está a caminho.", None),  # two statuses
        ("Amazon", "Receba hoje o seu pacote.", None),
    ],
)
def test_a_notice_reads_the_title_then_the_first_sentence(
    title: str, text: str, status: S | None
) -> None:
    seen = _notice(title, text)
    assert (seen.status if seen else None) is status


def test_a_notice_keeps_the_order_number_when_it_has_one() -> None:
    seen = _notice("Pedido enviado", f"Pedido {NUMBER}")
    assert seen is not None
    assert (seen.order, seen.store, seen.source) == (NUMBER, "amazon", "notificacao")
    assert seen.at == LATER
    bare = _notice("Pedido enviado", "")
    assert bare is not None
    assert bare.order == ""
    assert _notice("Pedido enviado", f"{NUMBER} e 701-7654321-7654321") is None
    assert parse_store_notice("shopee", "Pedido enviado", "", at=LATER, source="x") is None

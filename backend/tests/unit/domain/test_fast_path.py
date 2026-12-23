from __future__ import annotations

import pytest

from app.domain.fast_path import match

SCENES = ["Boa noite", "Modo cinema"]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "tool", "args"),
    [
        ("Apaga a luz", "set_light", {"power": False}),
        ("Só me escuta", "set_owner_filter", {"on": True}),
        ("Escuta todo mundo", "set_owner_filter", {"on": False}),
        ("desligue luz.", "set_light", {"power": False}),
        ("acende a luz!", "set_light", {"power": True}),
        ("Liga luz", "set_light", {"power": True}),
        ("byte, apaga a luz", "set_light", {"power": False}),
        ("baite acende a luz", "set_light", {"power": True}),
        ("vai liga o ar", "set_climate", {"power": True}),
        ("baixa desliga o ar condicionado", "set_climate", {"power": False}),
        ("Liga o ar condicionado", "set_climate", {"power": True}),
        ("pausa", "control_music", {"paused": True}),
        ("Pause a música", "control_music", {"paused": True}),
        ("para a música", "control_music", {"paused": True}),
        ("continua", "control_music", {"paused": False}),
        ("volta a música", "control_music", {"paused": False}),
        ("play", "control_music", {"paused": False}),
        ("próxima", "control_music", {"skip": "next"}),
        ("Próxima música", "control_music", {"skip": "next"}),
        ("volume 30", "control_music", {"volume": 30}),
        ("volume 100", "control_music", {"volume": 100}),
        ("bom dia", "daily_briefing", {}),
        ("diagnóstico", "diagnostics", {}),
        ("Byte, o que está fora do ar?", "diagnostics", {}),
        ("status do sistema", "diagnostics", {}),
        ("Bite, bom dia!", "daily_briefing", {}),
        ("Fica quieto hoje", "quiet", {"mode": "quieto"}),
        ("Byte, fica quieto", "quiet", {"mode": "quieto"}),
        ("pode falar", "quiet", {"mode": "normal"}),
        ("Algo que eu deva saber?", "anything_to_know", {}),
        ("Byte, tem algo que eu deva saber?", "anything_to_know", {}),
        ("alguma novidade", "anything_to_know", {}),
        ("O que eu perdi?", "anything_to_know", {}),
        ("Menos disso.", "quiet", {"mode": "menos"}),
        ("Cadê minhas encomendas?", "list_parcels", {}),
        ("Byte, cadê a minha encomenda", "list_parcels", {}),
        ("boa noite", "run_scene", {"name": "Boa noite"}),
        ("modo cinema", "run_scene", {"name": "Modo cinema"}),
        ("ativa a cena boa noite", "run_scene", {"name": "Boa noite"}),
        ("ative modo cinema", "run_scene", {"name": "Modo cinema"}),
    ],
)
def test_positive(text: str, tool: str, args: dict[str, object]) -> None:
    command = match(text, SCENES)
    assert command is not None
    assert (command.tool, dict(command.args)) == (tool, args)


@pytest.mark.unit
@pytest.mark.parametrize(
    "text",
    [
        "",
        "atrasei uma hora",  # only the model, so that a confirmation makes it real
        "byte",
        "apaga a luz às 10",
        "apaga a luz em 5 minutos",
        "apaga a luz e liga o ar",
        "apaga a luz depois",
        "apaga a luz da sala",
        "liga o ar em 22",
        "liga o ar se estiver quente",
        "você apaga a luz?",
        "pausa a música em 5 minutos",
        "volume 101",
        "volume 30 e próxima",
        "volume trinta",
        "próxima semana",
        "bom dia, como está o tempo",
        "bom dia para você",
        "play uma música do queen",
        "boa noite para você também",
        "modo inexistente",
        "ativa cinema",
        "apaga a luz agora por favor obrigado",
    ],
)
def test_negative(text: str) -> None:
    assert match(text, SCENES) is None


@pytest.mark.unit
def test_scene_names_are_optional() -> None:
    assert match("boa noite") is None


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "minutes"),
    [
        ("Foco por 25 minutos", 25),
        ("Byte, foco por 1 minuto.", 1),
        ("foco por 180 minutos", 180),
        ("foco por meia hora", 30),
        ("foco por uma hora", 60),
        ("para o foco", 0),
        ("Sai do foco!", 0),
    ],
)
def test_focus(text: str, minutes: int) -> None:
    command = match(text)
    assert command is not None
    assert (command.tool, dict(command.args), command.reply) == (
        "focus",
        {"minutes": minutes},
        None,
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    "text", ["foco por 0 minutos", "foco por 181 minutos", "foco por duas horas", "foco"]
)
def test_other_focus_requests_go_to_the_model(text: str) -> None:
    assert match(text) is None

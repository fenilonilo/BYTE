"""The fixed lines Byte says, in a few versions each."""

from __future__ import annotations

import secrets
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

# no phrase may say more than was done; the first of each is the original line
PHRASES: Mapping[str, tuple[str, ...]] = {
    "light_on": (
        "Pronto, luz acesa.",
        "Luz acesa.",
        "Acendi a luz.",
        "Feito, luz acesa.",
        "Certo, acendi.",
    ),
    "light_off": (
        "Pronto, luz apagada.",
        "Luz apagada.",
        "Apaguei a luz.",
        "Feito, luz apagada.",
        "Certo, apaguei.",
    ),
    "air_on": (
        "Pronto, ar ligado.",
        "Ar ligado.",
        "Liguei o ar.",
        "Feito, ar ligado.",
        "Certo, liguei o ar.",
    ),
    "air_off": (
        "Pronto, ar desligado.",
        "Ar desligado.",
        "Desliguei o ar.",
        "Feito, ar desligado.",
        "Certo, desliguei o ar.",
    ),
    "music_paused": (
        "Pronto, música pausada.",
        "Música pausada.",
        "Pausei a música.",
        "Feito, pausei.",
        "Certo, música pausada.",
    ),
    "music_resumed": (
        "Pronto, música retomada.",
        "Música retomada.",
        "Voltei com a música.",
        "A música voltou.",
        "Certo, música de volta.",
    ),
    "music_next": (
        "Pronto, próxima música.",
        "Próxima música.",
        "Passei para a próxima.",
        "Feito, pulei essa.",
        "Certo, fui para a próxima.",
    ),
    # opens several held notices; ": <notices>." follows
    "held": (
        "Enquanto você estava ocupado",
        "Guardei uns avisos para você",
        "Segurei estes avisos",
        "Uns avisos ficaram esperando",
    ),
    "nothing_new": (
        "Nada fora do normal.",
        "Nada de novo por aqui.",
        "Sem novidades por agora.",
        "Nenhum aviso por agora.",
    ),
    "focus_done": (
        "Foco encerrado.",
        "Acabou o tempo de foco.",
        "Fim do foco.",
        "O foco terminou.",
    ),
}


class Phrases:
    """Picks a version of a line, never the one it gave last for that key."""

    def __init__(self, choose: Callable[[int], int] = secrets.randbelow) -> None:
        self._choose = choose
        self._last: dict[str, str] = {}

    def say(self, key: str) -> str:
        options = [p for p in PHRASES[key] if p != self._last.get(key)]
        said = self._last[key] = options[self._choose(len(options))]
        return said

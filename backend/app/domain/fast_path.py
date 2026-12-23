from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

MAX_WORDS = 6
MAX_VOLUME = 100
WAKE_NAMES = frozenset({"byte", "bite", "baite", "vai", "baixa"})
_NOISE = re.compile(r"[^a-z0-9]+")

_AIR = r" o ar( condicionado)?"


@dataclass(frozen=True, slots=True)
class FastCommand:
    tool: str
    args: Mapping[str, object]
    reply: str | None  # a key of PHRASES or the line itself; None: the tool's output (briefing)


def plain(text: str) -> str:
    """Lowercase, no accents, no punctuation, single spaces."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return _NOISE.sub(" ", stripped).strip()


_FIXED = tuple(
    (re.compile(pattern), FastCommand(tool, args, reply))
    for pattern, tool, args, reply in (
        (
            r"(apaga|apague|desliga|desligue) (a )?luz",
            "set_light",
            {"power": False},
            "light_off",
        ),
        (
            r"(acende|acenda|liga|ligue) (a )?luz",
            "set_light",
            {"power": True},
            "light_on",
        ),
        (rf"(desliga|desligue){_AIR}", "set_climate", {"power": False}, "air_off"),
        (rf"(liga|ligue){_AIR}", "set_climate", {"power": True}, "air_on"),
        (
            r"(pausa|pause)( a musica)?|para a musica",
            "control_music",
            {"paused": True},
            "music_paused",
        ),
        (
            r"continua|continue|volta a musica|play",
            "control_music",
            {"paused": False},
            "music_resumed",
        ),
        (r"proxima( musica)?", "control_music", {"skip": "next"}, "music_next"),
        (r"bom dia", "daily_briefing", {}, None),
        (r"(cade|acha) (o )?meu celular", "find_phone", {}, None),
        (r"cade (as |a )?minhas? encomendas?", "list_parcels", {}, None),
        (
            r"(tem )?algo que eu deva saber|alguma novidade|o que eu perdi",
            "anything_to_know",
            {},
            None,
        ),
        (r"fica quieto( hoje)?", "quiet", {"mode": "quieto"}, None),
        (r"pode falar", "quiet", {"mode": "normal"}, None),
        (r"menos disso", "quiet", {"mode": "menos"}, None),
        # no fixed reply: the voice service may refuse, so only the tool knows what happened
        (r"so me escuta", "set_owner_filter", {"on": True}, None),
        (r"escuta todo mundo", "set_owner_filter", {"on": False}, None),
        (
            r"diagnostico|o que esta fora do ar|status do sistema",
            "diagnostics",
            {},
            None,
        ),
    )
)
_VOLUME = re.compile(r"volume (\d{1,3})")
_FOCUS = re.compile(r"foco por (?:(\d{1,3}) minutos?|(meia hora)|uma hora)")
_FOCUS_OFF = re.compile(r"(para|pare) o foco|sai do foco")
MAX_FOCUS_MINUTES = 180
_SCENE_PREFIX = re.compile(r"(modo|ativa|ative)( a cena)? (.+)")


def _scene(name: str) -> FastCommand:
    return FastCommand("run_scene", {"name": name}, f"Pronto, cena {name}.")


def _focus(said: str) -> FastCommand | None:
    if _FOCUS_OFF.fullmatch(said):
        minutes = 0
    elif m := _FOCUS.fullmatch(said):
        minutes = int(m[1]) if m[1] else 30 if m[2] else 60
        if not 0 < minutes <= MAX_FOCUS_MINUTES:
            return None
    else:
        return None
    return FastCommand("focus", {"minutes": minutes}, None)


def match(text: str, scene_names: Iterable[str] = ()) -> FastCommand | None:
    """Exact whole-utterance patterns only; anything else returns None (the model decides)."""
    words = plain(text).split()
    if words and words[0] in WAKE_NAMES:
        words = words[1:]
    if not 0 < len(words) <= MAX_WORDS:
        return None
    said = " ".join(words)
    scenes = {plain(n): n for n in scene_names}
    if said in scenes:
        return _scene(scenes[said])
    if (m := _SCENE_PREFIX.fullmatch(said)) and m[3] in scenes:
        return _scene(scenes[m[3]])
    if (m := _VOLUME.fullmatch(said)) and int(m[1]) <= MAX_VOLUME:
        return FastCommand("control_music", {"volume": int(m[1])}, f"Pronto, volume {int(m[1])}.")
    fixed = next((c for pattern, c in _FIXED if pattern.fullmatch(said)), None)
    return fixed or _focus(said)

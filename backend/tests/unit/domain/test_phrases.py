import itertools
import re

import pytest

from app.domain.fast_path import match
from app.domain.phrases import PHRASES, Phrases

pytestmark = pytest.mark.unit

# the first phrase is what Byte said before it had variants, plus what each one must report
EXPECTED = {
    "light_on": ("Pronto, luz acesa.", r"aces|acendi"),
    "light_off": ("Pronto, luz apagada.", r"apag"),
    "air_on": ("Pronto, ar ligado.", r"ar ligado|liguei o ar"),
    "air_off": ("Pronto, ar desligado.", r"desliga|desliguei"),
    "music_paused": ("Pronto, música pausada.", r"pausa|pausei"),
    "music_resumed": ("Pronto, música retomada.", r"retom|voltei|voltou|de volta"),
    "music_next": ("Pronto, próxima música.", r"próxima|pulei"),
    "held": ("Enquanto você estava ocupado", r"avisos|ocupado|segurei|esper"),
    "nothing_new": ("Nada fora do normal.", r"(?i)nada|sem|nenhum"),
    "focus_done": ("Foco encerrado.", r"(?i)foco"),
}


def test_every_key_has_its_variants() -> None:
    assert set(PHRASES) == set(EXPECTED)
    for key, options in PHRASES.items():
        first, said = EXPECTED[key]
        assert 4 <= len(options) <= 6, key
        assert len(set(options)) == len(options), key
        assert options[0] == first, key
        for phrase in options:
            assert re.search(said, phrase.lower()), phrase
            # nothing promised beyond what was done
            assert not re.search(r"\b(vou|todas|tudo|já)\b|!", phrase.lower()), phrase


def _first(_count: int) -> int:
    return 0


def _last(count: int) -> int:
    return count - 1


@pytest.mark.parametrize("key", list(EXPECTED))
def test_never_the_same_phrase_twice_in_a_row(key: str) -> None:
    for choose in (_first, _last):
        phrases = Phrases(choose)
        said = [phrases.say(key) for _ in range(5)]
        assert all(a != b for a, b in itertools.pairwise(said))


def test_the_default_chooser_stays_in_the_table_and_each_key_keeps_its_own_last() -> None:
    phrases = Phrases()
    assert phrases.say("light_on") in PHRASES["light_on"]
    fixed = Phrases(lambda _n: 0)
    assert fixed.say("light_on") == PHRASES["light_on"][0]
    assert fixed.say("light_off") == PHRASES["light_off"][0]
    assert fixed.say("light_on") == PHRASES["light_on"][1]


@pytest.mark.parametrize(
    ("said", "key"),
    [
        ("apaga a luz", "light_off"),
        ("acende a luz", "light_on"),
        ("liga o ar", "air_on"),
        ("desliga o ar", "air_off"),
        ("pausa", "music_paused"),
        ("continua", "music_resumed"),
        ("proxima", "music_next"),
    ],
)
def test_the_fast_path_replies_with_a_key(said: str, key: str) -> None:
    command = match(said)
    assert command is not None
    assert command.reply == key

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from app.domain.exceptions import UnknownExamError
from app.domain.weather import fold

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import date

STABLE_BAND = 0.02  # a change under 2% of the previous value is noise, not a trend
MAX_OPTIONS = 5

# What the owner says -> the analyte slug the Saúde app uses.
SYNONYMS = {
    "colesterol": "colesterol_total",
    "colesterol ruim": "ldl",
    "colesterol bom": "hdl",
    "glicose": "glicose_jejum",
    "glicemia": "glicose_jejum",
    "acucar": "glicose_jejum",
    "trigliceride": "triglicerides",
    "trigliceridos": "triglicerides",
    "triglicerideos": "triglicerides",
    "vitamina d": "vitamina_d",
    "b12": "vitamina_b12",
    "tireoide": "tsh",
    "hemoglobina glicada": "hba1c",
}


class Flag(StrEnum):
    OK = "ok"
    HIGH = "alto"
    LOW = "baixo"
    NO_REFERENCE = "sem_ref"


class Trend(StrEnum):
    UP = "subindo"
    DOWN = "caindo"
    STABLE = "estável"


@dataclass(frozen=True, slots=True)
class ExamResult:
    slug: str
    name: str
    value: float
    unit: str
    ref_min: float | None
    ref_max: float | None
    day: date
    flag: Flag

    @property
    def out_of_range(self) -> bool:
        return self.flag in (Flag.HIGH, Flag.LOW)


@dataclass(frozen=True, slots=True)
class ExamHistory:
    latest: ExamResult
    previous: tuple[date, float] | None = None

    @property
    def trend(self) -> Trend | None:
        if self.previous is None:
            return None
        before = self.previous[1]
        change = self.latest.value - before
        if abs(change) <= abs(before) * STABLE_BAND:
            return Trend.STABLE
        return Trend.UP if change > 0 else Trend.DOWN


def find_exam(query: str, histories: Sequence[ExamHistory]) -> ExamHistory:
    """Accent- and case-blind: synonym, then exact name or slug, then a single partial match."""
    q = fold(query)
    wanted = SYNONYMS.get(q, q)
    by_slug = [h for h in histories if h.latest.slug == wanted]
    if by_slug:
        return by_slug[0]
    exact = [h for h in histories if q in (fold(h.latest.name), fold(h.latest.slug))]
    if exact:
        return exact[0]
    partial = [h for h in histories if q and (q in fold(h.latest.name) or q in fold(h.latest.slug))]
    if len(partial) == 1:
        return partial[0]
    if partial:
        names = ", ".join(h.latest.name for h in partial[:MAX_OPTIONS])
        raise UnknownExamError(f"Vários exames combinam: {names}.")
    raise UnknownExamError("Não encontrei esse exame.")

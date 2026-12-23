from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.domain.diagnostics import Check, ConfigIssue, RuntimeIssue, Status
from app.domain.exceptions import DomainError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence
    from datetime import datetime

    from app.ports.logger import LoggerPort
    from app.ports.push import PushPort

ProbeResult = tuple[Status, str]
CHECK_TIMEOUT_SECONDS = 5.0
CACHE_SECONDS = 60.0
ALERT_POLL_SECONDS = 600.0
CONFIG_AREA = "Configuração"
_REFUSED = re.compile(r"\b(401|403)\b")
_RATE = re.compile(r"\b429\b")
_SERVER = re.compile(r"\b5\d\d\b")


@dataclass(frozen=True, slots=True)
class CheckSpec:
    """One thing to verify. `probe` None means the owner did not configure it (status `off`)."""

    key: str
    label: str
    area: str
    hint: str
    probe: Callable[[], Awaitable[ProbeResult]] | None
    off_reason: str = "não configurado"


@dataclass(frozen=True, slots=True)
class Report:
    checked_at: datetime
    checks: tuple[Check, ...]

    @property
    def ok(self) -> bool:
        return not any(c.status in ("error", "degraded") for c in self.checks)


def reason_for(exc: BaseException) -> str:
    """Short pt-BR reason from the exception type and any HTTP code; never its message."""
    text = str(exc)
    if (m := _REFUSED.search(text)) is not None:
        return f"credencial recusada ({m[0]})"
    if _RATE.search(text):
        return "limite de requisições (429)"
    if (m := _SERVER.search(text)) is not None:
        return f"erro do servidor ({m[0]})"
    return "indisponível" if isinstance(exc, DomainError) else f"falhou ({type(exc).__name__})"


class Diagnostics:
    """Runs every check at once, each bounded by a timeout; the result is cached for a minute."""

    def __init__(
        self,
        specs: Sequence[CheckSpec],
        *,
        config_issues: Sequence[ConfigIssue],
        runtime_issues: Callable[[], Sequence[RuntimeIssue]],
        clock: Callable[[], datetime],
        monotonic: Callable[[], float],
        timeout: float = CHECK_TIMEOUT_SECONDS,
        ttl: float = CACHE_SECONDS,
    ) -> None:
        self._specs = tuple(specs)
        self._config = tuple(config_issues)
        self._runtime = runtime_issues
        self._clock = clock
        self._monotonic = monotonic
        self._timeout = timeout
        self._ttl = ttl
        self._cached: tuple[float, Report] | None = None

    async def run(self, *, refresh: bool = False) -> Report:
        now = self._monotonic()
        if not refresh and self._cached is not None and now - self._cached[0] < self._ttl:
            return self._cached[1]
        broken = {i.feature: i for i in self._runtime()}
        rows = await asyncio.gather(*(self._one(s, broken) for s in self._specs))
        extra = [self._issue_row(i) for i in broken.values() if i.feature not in self._keys()]
        report = Report(self._clock(), (*rows, *extra, *map(self._config_row, self._config)))
        self._cached = (now, report)
        return report

    def latest(self) -> Report | None:
        """The last report, however old; checks nothing."""
        return None if self._cached is None else self._cached[1]

    def _keys(self) -> set[str]:
        return {s.key for s in self._specs}

    async def _one(self, spec: CheckSpec, broken: dict[str, RuntimeIssue]) -> Check:
        def row(status: Status, reason: str) -> Check:
            return Check(spec.key, spec.label, spec.area, status, reason, spec.hint)

        if (issue := broken.get(spec.key)) is not None:
            return row("error", issue.reason)
        if spec.probe is None:
            return row("off", spec.off_reason)
        try:
            return row(*await asyncio.wait_for(spec.probe(), self._timeout))
        except TimeoutError:
            return row("error", "tempo esgotado")
        except Exception as exc:  # a probe never takes the report down
            return row("error", reason_for(exc))

    @staticmethod
    def _issue_row(issue: RuntimeIssue) -> Check:
        return Check(
            issue.feature, issue.feature, CONFIG_AREA, "error", issue.reason, "veja os logs do Byte"
        )

    @staticmethod
    def _config_row(issue: ConfigIssue) -> Check:
        return Check(
            f"config.{issue.field}",
            issue.env_name,
            CONFIG_AREA,
            "error",
            f"configuração inválida: {issue.env_name}",
            ".env.example",
        )


async def run_diagnostic_alerts(
    diagnostics: Diagnostics,
    push: PushPort,
    log: LoggerPort,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Lifespan loop: each NEW `error` reaches the phone once; `off` and `degraded` never do."""
    told: set[str] = set()
    while True:
        try:
            errors = [
                c for c in (await diagnostics.run(refresh=True)).checks if c.status == "error"
            ]
            now_bad = {c.key for c in errors}
            fresh = [c for c in errors if c.key not in told]
            told &= now_bad
            body = "; ".join(f"{c.label}: {c.reason}" for c in fresh)
            if fresh and await push.send("Diagnóstico", body, "default", "system"):
                told |= {c.key for c in fresh}  # an undelivered alert is retried on the next poll
        except Exception as exc:  # never let the loop die
            log.error("diagnostic_alerts.failed", error=type(exc).__name__)
        await sleep(ALERT_POLL_SECONDS)

"""Usage limits on the things that cost money: starting investigations (each can make a billed model call).

Counts come from the runs table, so they hold across server processes and restarts. They are checked before
a new investigation starts; two starts at the same instant can both pass the last free slot, so a limit can be
exceeded by one in a race. A run already in progress is never stopped by a limit.
"""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.core.errors import TooManyRequestsError
from app.storage.repositories import IncidentRepository, RunRepository


@dataclass(frozen=True)
class UsageLimits:
    runs_per_user_per_hour: int = 10
    runs_per_user_per_day: int = 30
    incidents_per_user_per_day: int = 50
    model_runs_per_day: int = 100          # across all users: investigations that reached a real model call
    tokens_per_day: int = 1_000_000        # across all users: model input + output tokens; 0 means no limit

    @classmethod
    def from_settings(cls, s) -> "UsageLimits":
        return cls(s.runs_per_user_per_hour, s.runs_per_user_per_day, s.incidents_per_user_per_day,
                   s.model_runs_per_day, s.tokens_per_day)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _midnight(now: datetime) -> datetime:
    return now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


class LimitChecker:
    def __init__(self, runs: RunRepository, incidents: IncidentRepository, limits: UsageLimits,
                 clock: Callable[[], datetime] = _now):
        self._runs, self._incidents, self._limits, self._clock = runs, incidents, limits, clock

    def check_start_run(self, username: str) -> None:
        now, lim = self._clock(), self._limits
        until_midnight = int((_midnight(now) + timedelta(days=1) - now).total_seconds()) + 1
        hour = self._runs.usage_since(now - timedelta(hours=1), started_by=username)
        if lim.runs_per_user_per_hour and hour["runs"] >= lim.runs_per_user_per_hour:
            raise TooManyRequestsError(f"you have started {hour['runs']} investigations in the last hour "
                                       f"(the limit is {lim.runs_per_user_per_hour})", retry_after=3600,
                                       code="rate_limited")
        mine = self._runs.usage_since(_midnight(now), started_by=username)
        if lim.runs_per_user_per_day and mine["runs"] >= lim.runs_per_user_per_day:
            raise TooManyRequestsError(f"you have started {mine['runs']} investigations today "
                                       f"(the limit is {lim.runs_per_user_per_day})", retry_after=until_midnight,
                                       code="rate_limited")
        everyone = self._runs.usage_since(_midnight(now))
        if lim.model_runs_per_day and everyone["model_runs"] >= lim.model_runs_per_day:
            raise TooManyRequestsError(f"the daily limit of {lim.model_runs_per_day} model calls has been reached",
                                       retry_after=until_midnight, code="budget_exhausted")
        if lim.tokens_per_day and everyone["tokens"] >= lim.tokens_per_day:
            raise TooManyRequestsError(f"today's token budget ({lim.tokens_per_day}) has been used up",
                                       retry_after=until_midnight, code="budget_exhausted")

    def check_create_incident(self, username: str) -> None:
        now = self._clock()
        count = self._incidents.count_since(_midnight(now), created_by=username)
        if self._limits.incidents_per_user_per_day and count >= self._limits.incidents_per_user_per_day:
            raise TooManyRequestsError(f"you have created {count} incidents today "
                                       f"(the limit is {self._limits.incidents_per_user_per_day})",
                                       retry_after=int((_midnight(now) + timedelta(days=1) - now).total_seconds()) + 1,
                                       code="rate_limited")

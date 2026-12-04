"""The runtime fixture file format. Expected outcomes are NOT part of it (see data/evals/).

A fixture is either synthetic (fabricated for the demo) or real (a slice of a public dataset). The label is
explicit and must agree everywhere: on the fixture, its incident and every host. A real fixture must say where
its data came from, under which license, and what was changed.
"""
from pydantic import Field, HttpUrl, model_validator

from app.schemas.common import StrictModel, UtcDatetime
from app.schemas.domain import (
    Host,
    HostConfiguration,
    Incident,
    LogRecord,
    MetricSample,
)


class DataSource(StrictModel):
    """Where a real fixture's data came from. Shown in the UI and kept with the data (license attribution)."""

    name: str = Field(min_length=1)
    publisher: str = Field(min_length=1)
    url: HttpUrl
    license: str = Field(min_length=1)
    license_url: HttpUrl
    citation: str = Field(min_length=1)
    files: list[str] = Field(min_length=1)  # the source files used, with their published checksums
    modifications: list[str] = Field(min_length=1)  # what was changed (required by CC BY 4.0)


class ScenarioFixture(StrictModel):
    synthetic: bool
    data_notice: str = Field(min_length=1)
    scenario_id: str
    # The "as of" time for freshness checks, so tests do not depend on the wall clock.
    reference_time: UtcDatetime
    incident: Incident
    hosts: list[Host]
    metrics: list[MetricSample] = []
    logs: list[LogRecord] = []
    configs: list[HostConfiguration] = []
    source: DataSource | None = None

    @model_validator(mode="after")
    def _cross_checks(self) -> "ScenarioFixture":
        known = {h.id for h in self.hosts}
        if len(known) != len(self.hosts):
            raise ValueError("duplicate host ids")
        label = "synthetic" if self.synthetic else "real"
        if self.synthetic:
            if "SYNTHETIC" not in self.data_notice.upper():
                raise ValueError("a synthetic fixture's data_notice must say SYNTHETIC")
        else:
            if self.source is None:
                raise ValueError("a real (non-synthetic) fixture must name its data source and license")
            if "REAL" not in self.data_notice.upper():
                raise ValueError("a real fixture's data_notice must say REAL")
        if self.incident.synthetic != self.synthetic:
            raise ValueError(f"incident must be marked synthetic: {str(self.synthetic).lower()} like its {label} fixture")
        mislabelled = sorted(h.id for h in self.hosts if h.synthetic != self.synthetic)
        if mislabelled:
            raise ValueError(f"host(s) {mislabelled} must be marked synthetic: {str(self.synthetic).lower()}")
        refs: list[tuple[str, str]] = [("incident.affected_hosts", h) for h in self.incident.affected_hosts]
        refs += [("metrics", m.host_id) for m in self.metrics]
        refs += [("logs", r.host_id) for r in self.logs]
        refs += [("configs", c.host_id) for c in self.configs]
        unknown = sorted({f"{where}: '{hid}'" for where, hid in refs if hid not in known})
        if unknown:
            raise ValueError(f"unknown host reference(s): {unknown}; known hosts: {sorted(known)}")
        return self

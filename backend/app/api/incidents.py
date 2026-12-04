import re

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.deps import (
    get_fixtures,
    get_incident_service,
    get_limit_checker,
    get_proposal_service,
    get_run_service,
    get_workflow,
)
from app.auth.deps import current_user, require_operator
from app.auth.limits import LimitChecker
from app.auth.service import User
from app.schemas.common import ScenarioType, Severity
from app.schemas.domain import Incident, Run
from app.schemas.common import RunStatus
from app.services.proposals import ProposalService
from app.services.services import IncidentService, RunService
from app.workflow.engine import InvestigationWorkflow

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])

_HOST_ID = r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$"
# C0 control characters except tab, line feed and carriage return, and DEL.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class IncidentCreate(BaseModel):
    """Request body. The server generates `id` and `created_at`; clients cannot set them."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=5000)
    scenario_type: ScenarioType
    severity: Severity = Severity.UNKNOWN
    affected_hosts: list[str] = Field(min_length=1, max_length=50)

    @field_validator("title")
    @classmethod
    def _title_is_plain_text(cls, v: str) -> str:
        if _CONTROL.search(v) or "\n" in v or "\r" in v or "\t" in v:
            raise ValueError("must be a single line of plain text (no control characters)")
        return v

    @field_validator("description")
    @classmethod
    def _description_is_plain_text(cls, v: str) -> str:
        if _CONTROL.search(v):
            raise ValueError("must not contain control characters (line breaks and tabs are allowed)")
        return v

    @field_validator("affected_hosts")
    @classmethod
    def _valid_host_ids(cls, hosts: list[str]) -> list[str]:
        bad = [h for h in hosts if not re.match(_HOST_ID, h)]
        if bad:
            raise ValueError(f"invalid host id(s): {bad}")
        return hosts


class IncidentList(BaseModel):
    items: list[Incident]
    total: int
    limit: int
    offset: int


@router.post("/incidents", response_model=Incident, status_code=status.HTTP_201_CREATED)
def create_incident(body: IncidentCreate, svc: IncidentService = Depends(get_incident_service),
                    user: User = Depends(require_operator), limits: LimitChecker = Depends(get_limit_checker),
                    fixtures: dict = Depends(get_fixtures)):
    limits.check_create_incident(user.username)
    fixture = fixtures.get(body.scenario_type)
    synthetic = True if fixture is None else fixture.synthetic  # the label follows the scenario's data
    return svc.create(**body.model_dump(), created_by=user.username, synthetic=synthetic)


@router.get("/incidents", response_model=IncidentList)
def list_incidents(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=2**31 - 1),
    svc: IncidentService = Depends(get_incident_service),
):
    items, total = svc.list(limit, offset)
    return IncidentList(items=items, total=total, limit=limit, offset=offset)


@router.get("/incidents/{incident_id}", response_model=Incident)
def get_incident(incident_id: str, svc: IncidentService = Depends(get_incident_service)):
    return svc.get(incident_id)


@router.get("/incidents/{incident_id}/runs", response_model=list[Run])
def list_incident_runs(incident_id: str, svc: RunService = Depends(get_run_service)):
    return svc.list_for_incident(incident_id)


@router.post("/incidents/{incident_id}/runs", response_model=Run, status_code=status.HTTP_202_ACCEPTED)
def start_investigation(
    incident_id: str,
    request: Request,
    background: BackgroundTasks,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", min_length=1, max_length=64,
                                         pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$"),
    svc: RunService = Depends(get_run_service),
    workflow: InvestigationWorkflow = Depends(get_workflow),
    proposals: ProposalService = Depends(get_proposal_service),
    user: User = Depends(require_operator),
    limits: LimitChecker = Depends(get_limit_checker),
):
    """Start an investigation and return immediately (202). Poll `GET /api/runs/{id}` and
    `GET /api/runs/{id}/events`. With the default background execution the work starts by itself; with
    request execution (serverless hosts), send `POST /api/runs/{id}/execute` next, which does the work.

    Repeating the request does not start a second investigation: the same Idempotency-Key, or
    an investigation already in flight for this incident, returns the existing run with 200.
    """
    svc.close_stale_runs(request.app.state.workflow_limits)
    # Expiry is applied when a proposal is read. Read the ones still waiting, so a run whose approval
    # window has closed is cancelled now and does not block this new start.
    for waiting in svc.list_for_incident(incident_id):
        if waiting.status == RunStatus.WAITING_APPROVAL:
            proposals.latest_for_run(waiting.id)
    existing = [r for r in svc.list_for_incident(incident_id)
                if r.status in (RunStatus.CREATED, RunStatus.RUNNING, RunStatus.WAITING_APPROVAL)]
    if not existing and not _is_replay(svc, incident_id, idempotency_key):
        limits.check_start_run(user.username)  # only a genuinely new investigation counts against the limits
    run, created = svc.start(incident_id, idempotency_key, started_by=user.username)
    if not created:
        response.status_code = status.HTTP_200_OK
    elif request.app.state.run_execution == "background":
        background.add_task(workflow.execute, run.id)
    return run


def _is_replay(svc: RunService, incident_id: str, key: str | None) -> bool:
    """A repeated request with the same Idempotency-Key returns the old run and must not use up a limit."""
    if key is None:
        return False
    return svc.has_idempotency_key(incident_id, key)

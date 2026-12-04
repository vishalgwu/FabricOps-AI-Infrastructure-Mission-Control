"""FastAPI dependencies: build services from the app's Database."""
from fastapi import Depends, Request

from app.services.services import IncidentService, RunService
from app.workflow.engine import InvestigationWorkflow
from app.storage.db import Database
from app.services.proposals import ProposalService
from app.storage.repositories import (
    EvidenceRepository,
    IncidentRepository,
    ProposalRepository,
    RunRepository,
)


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_incident_service(db: Database = Depends(get_db)) -> IncidentService:
    return IncidentService(IncidentRepository(db))


def get_run_service(db: Database = Depends(get_db)) -> RunService:
    return RunService(RunRepository(db), IncidentRepository(db))


def get_proposal_service(request: Request) -> ProposalService:
    return build_proposal_service(request.app)


def build_proposal_service(app) -> ProposalService:
    from datetime import timedelta

    from app.core.config import get_settings

    settings = get_settings()
    db = app.state.db
    return ProposalService(
        ProposalRepository(db), EvidenceRepository(db), RunRepository(db),
        can_review=lambda name: _can_review(db, name),
        approval_ttl=timedelta(minutes=settings.approval_ttl_minutes), clock=app.state.clock,
    )


def _can_review(db: Database, username: str) -> bool:
    from app.auth.service import AuthService, Role

    user = AuthService(db).get_user(username)
    return user is not None and user.can(Role.REVIEWER)


def get_limit_checker(request: Request):
    from app.auth.limits import LimitChecker

    db = request.app.state.db
    return LimitChecker(RunRepository(db), IncidentRepository(db), request.app.state.usage_limits,
                        clock=request.app.state.clock)


def get_fixtures(request: Request):
    app = request.app
    if getattr(app.state, "fixtures", None) is None:
        from app.domain.fixture_loader import load_all_fixtures

        app.state.fixtures = {fx.incident.scenario_type: fx for fx in load_all_fixtures().values()}
    return app.state.fixtures


def get_docs(request: Request):
    app = request.app
    if getattr(app.state, "docs", None) is None:
        from app.retrieval.index import load_corpus

        app.state.docs = load_corpus()
    return app.state.docs


def get_workflow(request: Request) -> InvestigationWorkflow:
    """Build the workflow on first use (loads fixtures and the document corpus), then reuse it."""
    app = request.app
    if getattr(app.state, "workflow", None) is None:
        from app.core.config import get_settings
        from app.llm.factory import create_provider

        settings = get_settings()
        fixtures = get_fixtures(request)
        provider = app.state.provider
        app.state.workflow = InvestigationWorkflow(
            app.state.db, fixtures, get_docs(request),
            (lambda: provider) if provider is not None else (lambda: create_provider(settings)),
            build_proposal_service(app),
            limits=app.state.workflow_limits,
            **({"adapter_factory": app.state.adapter_factory} if app.state.adapter_factory else {}),
        )
    return app.state.workflow

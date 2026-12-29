"""Phase 4: AI Test Planning service persisting 12-capability test_plans."""

from __future__ import annotations

import json
import uuid

from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from vtron.agents.test_planning import (
    ModuleSnapshot,
    build_deterministic_test_plan,
    enhance_plan_with_llm,
)
from vtron.clock import Clock
from vtron.config import Settings
from vtron.db import repos
from vtron.db.audit import AuditLogger
from vtron.db.models import TestPlan
from vtron.errors import ErrorCode, VtronError
from vtron.llm.provider import LlmProvider
from vtron.schemas.enums import AuditDecision, EnvironmentType, RiskLevel, TestPlanStatus
from vtron.schemas.wave1 import (
    BrowserMatrixEntry,
    CapabilityMatrixEntry,
    GenerateTestPlanRequest,
    ModulePriorityEntry,
    TestPlanResponse,
)
from vtron.security.sanitizer import DataSanitizer


def _plan_to_dto(row: TestPlan) -> TestPlanResponse:
    caps_raw = json.loads(row.capabilities_json)
    return TestPlanResponse(
        id=row.id,
        project_id=row.project_id,
        environment_id=row.environment_id,
        knowledge_map_id=row.knowledge_map_id,
        plan_code=row.plan_code,
        title=row.title,
        strategy_summary=row.strategy_summary,
        capabilities={k: CapabilityMatrixEntry.model_validate(v) for k, v in caps_raw.items()},
        browser_matrix=[
            BrowserMatrixEntry.model_validate(b) for b in json.loads(row.browser_matrix_json)
        ],
        module_priorities=[
            ModulePriorityEntry.model_validate(m) for m in json.loads(row.module_priorities_json)
        ],
        risk_areas=json.loads(row.risk_areas_json),
        assumptions=json.loads(row.assumptions_json),
        status=TestPlanStatus(row.status),
        created_at=row.created_at,
    )


class PlanningService:
    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        clock: Clock,
        audit: AuditLogger,
        llm_provider: LlmProvider,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._clock = clock
        self._audit = audit
        self._llm_provider = llm_provider

    async def generate_plan(
        self, project_id: str, req: GenerateTestPlanRequest
    ) -> TestPlanResponse:
        with self._session_factory() as session:
            proj = repos.get_project(session, project_id)
            if proj is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project not found.",
                    http_status=404,
                    retryable=False,
                )
            env = (
                repos.get_environment(session, project_id, req.environment_id)
                if req.environment_id
                else repos.get_default_environment(session, project_id)
            )
            if env is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Environment not found.",
                    http_status=404,
                    retryable=False,
                )
            kmap = (
                repos.get_knowledge_map(session, project_id, req.knowledge_map_id)
                if req.knowledge_map_id
                else repos.get_latest_knowledge_map_for_project(session, project_id)
            )
            if kmap is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "No Knowledge Map found. Run exploration and understanding first.",
                    http_status=404,
                    retryable=False,
                )
            mods = repos.list_modules(session, project_id, knowledge_map_id=kmap.id)
            if not mods:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "No modules identified yet for this Knowledge Map.",
                    "Call POST /api/projects/{project_id}/understand first.",
                    http_status=422,
                    retryable=False,
                )
            workflows = repos.list_workflows(session, project_id, knowledge_map_id=kmap.id)
            _apis, api_total = repos.list_api_endpoints(session, project_id, kmap.id, limit=500)
            db_conns = repos.list_db_connections(session, project_id, environment_id=env.id)
            has_enabled_ro_db = any(
                bool(c.is_enabled) and bool(c.read_only_verified) for c in db_conns
            )

            mod_snaps = [
                ModuleSnapshot(
                    id=m.id,
                    module_code=m.module_code,
                    name=m.name,
                    risk_level=RiskLevel(m.risk_level),
                    page_count=len(json.loads(m.page_node_ids_json)),
                    missing_validation_count=len(json.loads(m.missing_validation_hints_json)),
                )
                for m in mods
            ]
            proj_name = proj.name
            add_reqs = proj.additional_requirements
            env_id = env.id
            env_type = EnvironmentType(env.env_type)
            kmap_id = kmap.id

        built = build_deterministic_test_plan(
            project_name=proj_name,
            env_type=env_type,
            modules=mod_snaps,
            workflow_count=len(workflows),
            api_count=api_total,
            has_enabled_ro_db=has_enabled_ro_db,
            requested_browsers=req.requested_browsers,
            additional_requirements=add_reqs,
        )

        if req.run_ai:
            built = await enhance_plan_with_llm(
                base_plan=built,
                modules=mod_snaps,
                llm_provider=self._llm_provider,
                prompts_dir=self._settings.prompts_dir,
                project_id=project_id,
                sanitizer=DataSanitizer(),
            )

        now_iso = self._clock.now_iso()
        with self._session_factory() as session:
            # Supersede previous active plan
            session.execute(
                update(TestPlan)
                .where(TestPlan.project_id == project_id, TestPlan.status == "active")
                .values(status="superseded")
            )
            seq = repos.next_plan_seq(session, project_id)
            row = TestPlan(
                id=str(uuid.uuid4()),
                project_id=project_id,
                environment_id=env_id,
                knowledge_map_id=kmap_id,
                plan_code=f"PLAN-{seq:03d}",
                title=built.title,
                strategy_summary=built.strategy_summary,
                capabilities_json=json.dumps(
                    {k: v.model_dump() for k, v in built.capabilities.items()}
                ),
                browser_matrix_json=json.dumps([b.model_dump() for b in built.browser_matrix]),
                module_priorities_json=json.dumps(
                    [m.model_dump() for m in built.module_priorities]
                ),
                risk_areas_json=json.dumps(built.risk_areas),
                assumptions_json=json.dumps(built.assumptions),
                status=TestPlanStatus.ACTIVE.value,
                created_at=now_iso,
            )
            session.add(row)
            session.commit()
            dto = _plan_to_dto(row)

        self._audit.append(
            project_id=project_id,
            actor="agent:test_planning_agent",
            event_type="test_plan.generated",
            target_ref=dto.plan_code,
            decision=AuditDecision.INFO,
            metadata={
                "env_type": env_type.value,
                "database_included": built.capabilities["database"].included,
                "ai_enhanced": req.run_ai,
            },
        )
        return dto

    def list_plans(self, project_id: str) -> list[TestPlanResponse]:
        with self._session_factory() as session:
            rows = repos.list_test_plans(session, project_id)
            return [_plan_to_dto(r) for r in rows]

"""Phase 10: End-to-end deterministic SDET Orchestrator pipeline helper."""

from __future__ import annotations

import asyncio

from vtron.schemas.exploration import StartExploreRequest
from vtron.schemas.wave1 import (
    GenerateTestCasesRequest,
    GenerateTestPlanRequest,
    StartExecutionRequest,
)
from vtron.schemas.wave2 import (
    BuildRegressionRequest,
    DetectBugsRequest,
    GenerateReportRequest,
    PipelineRequest,
    PipelineResponse,
)
from vtron.services.bug_service import BugService
from vtron.services.execution_service import ExecutionService
from vtron.services.explorer_service import ExplorerService
from vtron.services.planning_service import PlanningService
from vtron.services.regression_service import RegressionService
from vtron.services.report_service import ReportService
from vtron.services.test_case_service import TestCaseService
from vtron.services.understanding_service import UnderstandingService


class PipelineOrchestrator:
    """Runs bounded multi-stage pipelines strictly respecting human approval checkpoints."""

    def __init__(
        self,
        *,
        explorer_service: ExplorerService,
        understanding_service: UnderstandingService,
        planning_service: PlanningService,
        test_case_service: TestCaseService,
        execution_service: ExecutionService,
        bug_service: BugService,
        regression_service: RegressionService,
        report_service: ReportService,
    ) -> None:
        self._explorer = explorer_service
        self._understanding = understanding_service
        self._planning = planning_service
        self._test_cases = test_case_service
        self._execution = execution_service
        self._bugs = bug_service
        self._regression = regression_service
        self._reports = report_service

    async def run_pipeline(self, project_id: str, req: PipelineRequest) -> PipelineResponse:
        if req.mode == "full_until_approval":
            # 1) Explore (wait boundedly until terminal status)
            started = self._explorer.start_exploration(
                project_id,
                StartExploreRequest(
                    environment_id=req.environment_id,
                    max_pages=req.max_pages,
                    max_depth=req.max_depth,
                    run_ai_synthesis=False,
                ),
            )
            sess_id = started.crawl_session_id
            for _ in range(180):
                sess = self._explorer.get_crawl_session(project_id, sess_id)
                if sess.status.value in {
                    "completed",
                    "budget_exhausted",
                    "paused_auth",
                    "failed",
                    "cancelled",
                }:
                    break
                await asyncio.sleep(0.25)

            kmap_id = started.knowledge_map_id
            # 2) Understand
            und = self._understanding.understand_knowledge_map(
                project_id, knowledge_map_id=kmap_id
            )
            # 3) Plan
            plan = await self._planning.generate_plan(
                project_id,
                GenerateTestPlanRequest(
                    environment_id=req.environment_id,
                    knowledge_map_id=kmap_id,
                    requested_browsers=req.browser_matrix,
                    run_ai=False,
                ),
            )
            # 4) Generate test cases (stops cleanly at awaiting_case_approval!)
            gen = self._test_cases.generate_cases(
                project_id,
                GenerateTestCasesRequest(
                    test_plan_id=plan.id,
                    knowledge_map_id=kmap_id,
                ),
            )
            return PipelineResponse(
                project_id=project_id,
                mode=req.mode,
                status="awaiting_case_approval",
                knowledge_map_id=kmap_id,
                modules_count=und.modules_count,
                test_plan_id=plan.id,
                generated_cases_count=gen.created_count,
                summary=(
                    f"Mapped {und.modules_count} module(s), generated plan {plan.plan_code} "
                    f"and {gen.created_count} pending-review test case(s)."
                ),
            )

        # post_approval: execute approved -> detect bugs -> build regression -> generate report
        run = await self._execution.start_execution(
            project_id,
            StartExecutionRequest(
                environment_id=req.environment_id,
                browser_matrix=req.browser_matrix,
                run_type=req.run_type,
                run_async=False,
            ),
        )
        detected = await self._bugs.detect_bugs(
            project_id,
            DetectBugsRequest(execution_run_id=run.id, run_reproduction=True),
        )
        reg = self._regression.build_regression_suite(project_id, BuildRegressionRequest())
        report = await self._reports.generate_report(
            project_id,
            GenerateReportRequest(
                execution_run_id=run.id,
                include_pdf=req.include_pdf,
                include_xlsx=req.include_xlsx,
            ),
        )
        return PipelineResponse(
            project_id=project_id,
            mode=req.mode,
            status="completed",
            execution_run_id=run.id,
            bugs_created_count=detected.created_count,
            regression_suite_id=reg.suite.id,
            report_artifact_id=report.id,
            summary=(
                f"Executed {run.total_cases} case(s) ({run.passed_count} pass, "
                f"{run.failed_count} fail), created {detected.created_count} bug(s), "
                f"report {report.report_code} ({report.readiness_verdict})."
            ),
        )

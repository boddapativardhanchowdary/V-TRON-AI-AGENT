import type { components } from "./generated";

// ── Re-exported OpenAPI Schema Types (Phases 1–10) ──────────────────────────
export type HealthResponse = components["schemas"]["HealthResponse"];
export type AuthSessionResponse = components["schemas"]["AuthSessionResponse"];
export type DashboardSummaryResponse = components["schemas"]["DashboardSummaryResponse"];
export type ProjectSummaryResponse = components["schemas"]["ProjectSummaryResponse"];
export type ProjectDetailResponse = components["schemas"]["ProjectDetailResponse"];
export type CreateProjectRequest = components["schemas"]["CreateProjectRequest"];
export type UpdateProjectRequest = components["schemas"]["UpdateProjectRequest"];
export type CreateEnvironmentRequest = components["schemas"]["CreateEnvironmentRequest"];
export type EnvironmentResponse = components["schemas"]["EnvironmentResponse"];
export type CreateCredentialRequest = components["schemas"]["CreateCredentialRequest"];
export type CredentialMetadataResponse = components["schemas"]["CredentialMetadataResponse"];
export type AnalysisSnapshotResponse = components["schemas"]["AnalysisSnapshotResponse"];
export type DeleteProjectResponse = components["schemas"]["DeleteProjectResponse"];
export type ProjectCompareItem = components["schemas"]["ProjectCompareItem"];
export type ProjectCompareResponse = components["schemas"]["ProjectCompareResponse"];
export type AuditEventResponse = components["schemas"]["AuditEventResponse"];
export type AuditVerifyResponse = components["schemas"]["AuditVerifyResponse"];
export type AuditAnchorResponse = components["schemas"]["AuditAnchorResponse"];
export type BackupResponse = components["schemas"]["BackupResponse"];
export type KillSwitchResponse = components["schemas"]["KillSwitchResponse"];
export type EnvironmentType = components["schemas"]["EnvironmentType"];
export type ConnectionStatus = components["schemas"]["ConnectionStatus"];
export type BrowserEngine = components["schemas"]["BrowserEngine"];
export type StartExploreRequest = components["schemas"]["StartExploreRequest"];
export type StartExploreResponse = components["schemas"]["StartExploreResponse"];
export type CrawlSessionResponse = components["schemas"]["CrawlSessionResponse"];
export type CrawlStatus = components["schemas"]["CrawlStatus"];
export type KnowledgeMapSummaryResponse = components["schemas"]["KnowledgeMapSummaryResponse"];
export type KnowledgeMapDetailResponse = components["schemas"]["KnowledgeMapDetailResponse"];
export type PageNodeResponse = components["schemas"]["PageNodeResponse"];
export type InteractiveElementResponse = components["schemas"]["InteractiveElementResponse"];
export type WorkflowEdgeResponse = components["schemas"]["WorkflowEdgeResponse"];
export type ApiEndpointResponse = components["schemas"]["ApiEndpointResponse"];
export type UnderstandRequest = components["schemas"]["UnderstandRequest"];
export type UnderstandResponse = components["schemas"]["UnderstandResponse"];
export type ModuleResponse = components["schemas"]["ModuleResponse"];
export type WorkflowResponse = components["schemas"]["WorkflowResponse"];
export type RiskLevel = components["schemas"]["RiskLevel"];
export type TestingCapability = components["schemas"]["TestingCapability"];
export type CapabilityMatrixEntry = components["schemas"]["CapabilityMatrixEntry"];
export type BrowserMatrixEntry = components["schemas"]["BrowserMatrixEntry"];
export type ModulePriorityEntry = components["schemas"]["ModulePriorityEntry"];
export type GenerateTestPlanRequest = components["schemas"]["GenerateTestPlanRequest"];
export type TestPlanResponse = components["schemas"]["TestPlanResponse"];
export type TestPlanStatus = components["schemas"]["TestPlanStatus"];
export type GenerateTestCasesRequest = components["schemas"]["GenerateTestCasesRequest"];
export type GenerateTestCasesResponse = components["schemas"]["GenerateTestCasesResponse"];
export type TestCaseCreateRequest = components["schemas"]["TestCaseCreateRequest"];
export type TestCaseUpdateRequest = components["schemas"]["TestCaseUpdateRequest"];
export type TestCaseResponse = components["schemas"]["TestCaseResponse"];
export type TestCasePriority = components["schemas"]["TestCasePriority"];
export type TestStepSpec = components["schemas"]["TestStepSpec"];
export type AssertionSpec = components["schemas"]["AssertionSpec"];
export type ApprovalState = components["schemas"]["ApprovalState"];
export type ApprovalDecision = components["schemas"]["ApprovalDecision"];
export type ApproveTestCasesRequest = components["schemas"]["ApproveTestCasesRequest"];
export type ApproveTestCasesResponse = components["schemas"]["ApproveTestCasesResponse"];
export type ExecutionStatus = components["schemas"]["ExecutionStatus"];
export type ExecutionRunStatus = components["schemas"]["ExecutionRunStatus"];
export type ExecutionRunType = components["schemas"]["ExecutionRunType"];
export type ExecutionRunResponse = components["schemas"]["ExecutionRunResponse"];
export type ExecutionDetailResponse = components["schemas"]["ExecutionDetailResponse"];
export type ExecutionStepResponse = components["schemas"]["ExecutionStepResponse"];
export type FailureClass = components["schemas"]["FailureClass"];
export type StepStatus = components["schemas"]["StepStatus"];
export type StartExecutionRequest = components["schemas"]["StartExecutionRequest"];
export type ApprovalRequestResponse = components["schemas"]["ApprovalRequestResponse"];
export type ApprovalRequestStatus = components["schemas"]["ApprovalRequestStatus"];
export type ApprovalDecisionRequest = components["schemas"]["ApprovalDecisionRequest"];
export type ApprovalDecisionResponse = components["schemas"]["ApprovalDecisionResponse"];
export type DbEngine = components["schemas"]["DbEngine"];
export type DbConnectionResponse = components["schemas"]["DbConnectionResponse"];
export type CreateDbConnectionRequest = components["schemas"]["CreateDbConnectionRequest"];
export type VerifyDbConnectionResponse = components["schemas"]["VerifyDbConnectionResponse"];
export type DbSchemaResponse = components["schemas"]["DbSchemaResponse"];
export type DbQueryRequest = components["schemas"]["DbQueryRequest"];
export type DbQueryResponse = components["schemas"]["DbQueryResponse"];
export type BugSeverity = components["schemas"]["BugSeverity"];
export type BugStatus = components["schemas"]["BugStatus"];
export type BugReproStatus = components["schemas"]["BugReproStatus"];
export type BugReportResponse = components["schemas"]["BugReportResponse"];
export type BugDetailResponse = components["schemas"]["BugDetailResponse"];
export type BugStatusHistoryResponse = components["schemas"]["BugStatusHistoryResponse"];
export type DetectBugsRequest = components["schemas"]["DetectBugsRequest"];
export type DetectBugsResponse = components["schemas"]["DetectBugsResponse"];
export type BugStatusUpdateRequest = components["schemas"]["BugStatusUpdateRequest"];
export type BugRetestRequest = components["schemas"]["BugRetestRequest"];
export type BugRetestResponse = components["schemas"]["BugRetestResponse"];
export type DiffChangeType = components["schemas"]["DiffChangeType"];
export type DiffSeverity = components["schemas"]["DiffSeverity"];
export type DiffFindingResponse = components["schemas"]["DiffFindingResponse"];
export type RegressionSuiteType = components["schemas"]["RegressionSuiteType"];
export type RegressionSuiteResponse = components["schemas"]["RegressionSuiteResponse"];
export type BuildRegressionRequest = components["schemas"]["BuildRegressionRequest"];
export type BuildRegressionResponse = components["schemas"]["BuildRegressionResponse"];
export type RunRegressionRequest = components["schemas"]["RunRegressionRequest"];
export type RunRegressionResponse = components["schemas"]["RunRegressionResponse"];
export type GenerateReportRequest = components["schemas"]["GenerateReportRequest"];
export type ReportArtifactSummaryResponse = components["schemas"]["ReportArtifactSummaryResponse"];
export type ReportArtifactDetailResponse = components["schemas"]["ReportArtifactDetailResponse"];
export type TraceabilityEdgeResponse = components["schemas"]["TraceabilityEdgeResponse"];
export type TraceabilityGraphResponse = components["schemas"]["TraceabilityGraphResponse"];
export type RetentionPruneResponse = components["schemas"]["RetentionPruneResponse"];
export type WebhookProvider = components["schemas"]["WebhookProvider"];
export type WebhookDirection = components["schemas"]["WebhookDirection"];
export type WebhookConfigResponse = components["schemas"]["WebhookConfigResponse"];
export type CreateWebhookRequest = components["schemas"]["CreateWebhookRequest"];
export type PipelineRequest = components["schemas"]["PipelineRequest"];
export type PipelineResponse = components["schemas"]["PipelineResponse"];

export interface VtronApiErrorBody {
  error_code?: string;
  message?: string;
  retryable?: boolean;
  suggested_next_action?: string;
  detail?: string | { error_code?: string; message?: string; suggested_next_action?: string };
}

export class ApiError extends Error {
  readonly status: number;
  readonly errorCode: string;
  readonly suggestedNextAction?: string;

  constructor(status: number, errorCode: string, message: string, suggestedNextAction?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.errorCode = errorCode;
    this.suggestedNextAction = suggestedNextAction;
  }
}

// Held strictly in memory — never persisted to localStorage/sessionStorage
let inMemoryCsrfToken: string | null = null;

function readCsrfCookie(): string | null {
  const match = document.cookie.match(/(?:^|;\s*)vtron_csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

export function setCsrfToken(token: string | null): void {
  inMemoryCsrfToken = token;
}

export function getCsrfToken(): string | null {
  return inMemoryCsrfToken ?? readCsrfCookie();
}

const MUTATING = new Set(["POST", "PUT", "PATCH", "DELETE"]);

async function parseErrorResponse(response: Response): Promise<ApiError> {
  let body: VtronApiErrorBody = {};
  try {
    body = (await response.json()) as VtronApiErrorBody;
  } catch {
    // non-JSON fallback
  }
  const detailObj = typeof body.detail === "object" && body.detail !== null ? body.detail : null;
  const code = detailObj?.error_code ?? body.error_code ?? `HTTP_${response.status}`;
  const msg =
    detailObj?.message ??
    (typeof body.detail === "string" ? body.detail : undefined) ??
    body.message ??
    response.statusText;
  const hint = detailObj?.suggested_next_action ?? body.suggested_next_action;
  return new ApiError(response.status, code, msg || "Request failed.", hint);
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (init.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (MUTATING.has(method) && path !== "/api/auth/session") {
    const csrf = getCsrfToken();
    if (csrf) {
      headers.set("X-Vtron-CSRF", csrf);
    }
  }

  const response = await fetch(path, {
    ...init,
    method,
    headers,
    credentials: "include",
  });

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  return (await response.json()) as T;
}

async function downloadFile(path: string, fallbackFilename: string): Promise<string> {
  const response = await fetch(path, {
    method: "GET",
    credentials: "include",
  });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = disposition.match(/filename="?([^";]+)"?/i);
  const safeName = (match?.[1] ?? fallbackFilename).replace(/[^a-zA-Z0-9._-]/g, "_");

  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = safeName;
    link.rel = "noopener noreferrer";
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    URL.revokeObjectURL(objectUrl);
  }
  return safeName;
}

function buildQuery(params: Record<string, string | number | null | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && String(v) !== "") {
      sp.set(k, String(v));
    }
  }
  const qs = sp.toString();
  return qs ? `?${qs}` : "";
}

const enc = encodeURIComponent;

export const vtronApi = {
  // ── Auth ────────────────────────────────────────────────────────────────
  createSession: async (adminToken: string): Promise<AuthSessionResponse> => {
    const res = await request<AuthSessionResponse>("/api/auth/session", {
      method: "POST",
      body: JSON.stringify({ admin_token: adminToken }),
    });
    setCsrfToken(res.csrf_token);
    return res;
  },

  getSessionMe: async (): Promise<AuthSessionResponse> => {
    const res = await request<AuthSessionResponse>("/api/auth/me");
    setCsrfToken(res.csrf_token);
    return res;
  },

  deleteSession: async (): Promise<{ authenticated: boolean }> => {
    const res = await request<{ authenticated: boolean }>("/api/auth/session", {
      method: "DELETE",
    });
    setCsrfToken(null);
    return res;
  },

  // ── Dashboard & Projects ────────────────────────────────────────────────
  getDashboardSummary: (): Promise<DashboardSummaryResponse> =>
    request<DashboardSummaryResponse>("/api/dashboard/summary"),

  listProjects: (): Promise<ProjectSummaryResponse[]> =>
    request<ProjectSummaryResponse[]>("/api/projects"),

  compareProjects: (ids: string[]): Promise<ProjectCompareResponse> =>
    request<ProjectCompareResponse>(`/api/projects/compare?ids=${enc(ids.join(","))}`),

  createProject: (payload: CreateProjectRequest): Promise<ProjectDetailResponse> =>
    request<ProjectDetailResponse>("/api/projects", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getProject: (projectId: string): Promise<ProjectDetailResponse> =>
    request<ProjectDetailResponse>(`/api/projects/${enc(projectId)}`),

  updateProject: (
    projectId: string,
    payload: UpdateProjectRequest
  ): Promise<ProjectDetailResponse> =>
    request<ProjectDetailResponse>(`/api/projects/${enc(projectId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteProject: (projectId: string): Promise<DeleteProjectResponse> =>
    request<DeleteProjectResponse>(`/api/projects/${enc(projectId)}`, {
      method: "DELETE",
    }),

  addEnvironment: (
    projectId: string,
    payload: CreateEnvironmentRequest
  ): Promise<EnvironmentResponse> =>
    request<EnvironmentResponse>(`/api/projects/${enc(projectId)}/environments`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  probeProject: (
    projectId: string,
    opts: { environment_id?: string | null; run_browser_probe?: boolean; run_ai_analysis?: boolean }
  ): Promise<AnalysisSnapshotResponse> =>
    request<AnalysisSnapshotResponse>(`/api/projects/${enc(projectId)}/probe`, {
      method: "POST",
      body: JSON.stringify(opts),
    }),

  addCredential: (
    projectId: string,
    payload: CreateCredentialRequest
  ): Promise<CredentialMetadataResponse> =>
    request<CredentialMetadataResponse>(`/api/projects/${enc(projectId)}/credentials`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // ── System & Audit ──────────────────────────────────────────────────────
  listAuditEvents: (opts?: { project_id?: string | null; limit?: number }): Promise<AuditEventResponse[]> =>
    request<AuditEventResponse[]>(
      `/api/audit${buildQuery({ project_id: opts?.project_id, limit: opts?.limit })}`
    ),

  verifyAudit: (): Promise<AuditVerifyResponse> => request<AuditVerifyResponse>("/api/audit/verify"),

  exportAuditAnchor: (): Promise<AuditAnchorResponse> =>
    request<AuditAnchorResponse>("/api/audit/anchor"),

  createBackup: (): Promise<BackupResponse> =>
    request<BackupResponse>("/api/system/backup", { method: "POST" }),

  engageKillSwitch: (): Promise<KillSwitchResponse> =>
    request<KillSwitchResponse>("/api/system/kill-switch", { method: "POST" }),

  resetKillSwitch: (): Promise<KillSwitchResponse> =>
    request<KillSwitchResponse>("/api/system/kill-switch/reset", { method: "POST" }),

  // ── Exploration & Knowledge Maps ────────────────────────────────────────
  startExploration: (
    projectId: string,
    payload: StartExploreRequest = { run_ai_synthesis: false }
  ): Promise<StartExploreResponse> =>
    request<StartExploreResponse>(`/api/projects/${enc(projectId)}/explore`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listCrawlSessions: (projectId: string): Promise<CrawlSessionResponse[]> =>
    request<CrawlSessionResponse[]>(`/api/projects/${enc(projectId)}/crawl-sessions`),

  getCrawlSession: (projectId: string, sessionId: string): Promise<CrawlSessionResponse> =>
    request<CrawlSessionResponse>(
      `/api/projects/${enc(projectId)}/crawl-sessions/${enc(sessionId)}`
    ),

  pauseCrawlSession: (projectId: string, sessionId: string): Promise<CrawlSessionResponse> =>
    request<CrawlSessionResponse>(
      `/api/projects/${enc(projectId)}/crawl-sessions/${enc(sessionId)}/pause`,
      { method: "POST" }
    ),

  resumeCrawlSession: (
    projectId: string,
    sessionId: string,
    credentialHandle?: string | null
  ): Promise<CrawlSessionResponse> =>
    request<CrawlSessionResponse>(
      `/api/projects/${enc(projectId)}/crawl-sessions/${enc(sessionId)}/resume`,
      {
        method: "POST",
        body: JSON.stringify({ credential_handle: credentialHandle ?? null }),
      }
    ),

  cancelCrawlSession: (projectId: string, sessionId: string): Promise<CrawlSessionResponse> =>
    request<CrawlSessionResponse>(
      `/api/projects/${enc(projectId)}/crawl-sessions/${enc(sessionId)}/cancel`,
      { method: "POST" }
    ),

  listKnowledgeMaps: (projectId: string): Promise<KnowledgeMapSummaryResponse[]> =>
    request<KnowledgeMapSummaryResponse[]>(`/api/projects/${enc(projectId)}/knowledge-maps`),

  getKnowledgeMap: (
    projectId: string,
    mapId: string,
    offset = 0,
    limit = 25
  ): Promise<KnowledgeMapDetailResponse> =>
    request<KnowledgeMapDetailResponse>(
      `/api/projects/${enc(projectId)}/knowledge-maps/${enc(mapId)}${buildQuery({ offset, limit })}`
    ),

  // ── Understanding (Modules & Workflows) ─────────────────────────────────
  understandApplication: (
    projectId: string,
    payload: UnderstandRequest = {}
  ): Promise<UnderstandResponse> =>
    request<UnderstandResponse>(`/api/projects/${enc(projectId)}/understand`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listModules: (projectId: string, knowledgeMapId?: string | null): Promise<ModuleResponse[]> =>
    request<ModuleResponse[]>(
      `/api/projects/${enc(projectId)}/modules${buildQuery({ knowledge_map_id: knowledgeMapId })}`
    ),

  listWorkflows: (projectId: string, knowledgeMapId?: string | null): Promise<WorkflowResponse[]> =>
    request<WorkflowResponse[]>(
      `/api/projects/${enc(projectId)}/workflows${buildQuery({ knowledge_map_id: knowledgeMapId })}`
    ),

  // ── Test Plans ──────────────────────────────────────────────────────────
  generateTestPlan: (
    projectId: string,
    payload: GenerateTestPlanRequest
  ): Promise<TestPlanResponse> =>
    request<TestPlanResponse>(`/api/projects/${enc(projectId)}/test-plans/generate`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listTestPlans: (projectId: string): Promise<TestPlanResponse[]> =>
    request<TestPlanResponse[]>(`/api/projects/${enc(projectId)}/test-plans`),

  // ── Test Cases & Human Approval ─────────────────────────────────────────
  generateTestCases: (
    projectId: string,
    payload: GenerateTestCasesRequest
  ): Promise<GenerateTestCasesResponse> =>
    request<GenerateTestCasesResponse>(`/api/projects/${enc(projectId)}/test-cases/generate`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listTestCases: (
    projectId: string,
    filters?: {
      module_id?: string | null;
      approval_state?: string | null;
      execution_status?: string | null;
      priority?: string | null;
    }
  ): Promise<TestCaseResponse[]> =>
    request<TestCaseResponse[]>(
      `/api/projects/${enc(projectId)}/test-cases${buildQuery({
        module_id: filters?.module_id,
        approval_state: filters?.approval_state,
        execution_status: filters?.execution_status,
        priority: filters?.priority,
      })}`
    ),

  createTestCase: (
    projectId: string,
    payload: TestCaseCreateRequest
  ): Promise<TestCaseResponse> =>
    request<TestCaseResponse>(`/api/projects/${enc(projectId)}/test-cases`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateTestCase: (
    projectId: string,
    caseId: string,
    payload: TestCaseUpdateRequest
  ): Promise<TestCaseResponse> =>
    request<TestCaseResponse>(`/api/projects/${enc(projectId)}/test-cases/${enc(caseId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  approveTestCases: (
    projectId: string,
    payload: ApproveTestCasesRequest
  ): Promise<ApproveTestCasesResponse> =>
    request<ApproveTestCasesResponse>(`/api/projects/${enc(projectId)}/test-cases/approve`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // ── Executions & HITL Approvals ─────────────────────────────────────────
  listExecutions: (projectId: string): Promise<ExecutionRunResponse[]> =>
    request<ExecutionRunResponse[]>(`/api/projects/${enc(projectId)}/executions`),

  startExecution: (
    projectId: string,
    payload: StartExecutionRequest
  ): Promise<ExecutionDetailResponse> =>
    request<ExecutionDetailResponse>(`/api/projects/${enc(projectId)}/executions`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getExecution: (projectId: string, runId: string): Promise<ExecutionDetailResponse> =>
    request<ExecutionDetailResponse>(`/api/projects/${enc(projectId)}/executions/${enc(runId)}`),

  pauseExecution: (projectId: string, runId: string): Promise<ExecutionRunResponse> =>
    request<ExecutionRunResponse>(
      `/api/projects/${enc(projectId)}/executions/${enc(runId)}/pause`,
      { method: "POST" }
    ),

  resumeExecution: (projectId: string, runId: string): Promise<ExecutionRunResponse> =>
    request<ExecutionRunResponse>(
      `/api/projects/${enc(projectId)}/executions/${enc(runId)}/resume`,
      { method: "POST" }
    ),

  cancelExecution: (projectId: string, runId: string): Promise<ExecutionRunResponse> =>
    request<ExecutionRunResponse>(
      `/api/projects/${enc(projectId)}/executions/${enc(runId)}/cancel`,
      { method: "POST" }
    ),

  listApprovals: (projectId: string, status?: string | null): Promise<ApprovalRequestResponse[]> =>
    request<ApprovalRequestResponse[]>(
      `/api/projects/${enc(projectId)}/approvals${buildQuery({ status })}`
    ),

  decideApproval: (
    projectId: string,
    reqId: string,
    payload: ApprovalDecisionRequest
  ): Promise<ApprovalDecisionResponse> =>
    request<ApprovalDecisionResponse>(
      `/api/projects/${enc(projectId)}/approvals/${enc(reqId)}/decide`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  // ── Read-Only DB Connections ────────────────────────────────────────────
  listDbConnections: (projectId: string): Promise<DbConnectionResponse[]> =>
    request<DbConnectionResponse[]>(`/api/projects/${enc(projectId)}/db-connections`),

  createDbConnection: (
    projectId: string,
    payload: CreateDbConnectionRequest
  ): Promise<DbConnectionResponse> =>
    request<DbConnectionResponse>(`/api/projects/${enc(projectId)}/db-connections`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteDbConnection: (projectId: string, connId: string): Promise<Record<string, boolean>> =>
    request<Record<string, boolean>>(
      `/api/projects/${enc(projectId)}/db-connections/${enc(connId)}`,
      { method: "DELETE" }
    ),

  verifyDbConnection: (projectId: string, connId: string): Promise<VerifyDbConnectionResponse> =>
    request<VerifyDbConnectionResponse>(
      `/api/projects/${enc(projectId)}/db-connections/${enc(connId)}/verify`,
      { method: "POST" }
    ),

  introspectDbSchema: (projectId: string, connId: string): Promise<DbSchemaResponse> =>
    request<DbSchemaResponse>(
      `/api/projects/${enc(projectId)}/db-connections/${enc(connId)}/schema`
    ),

  queryDbReadonly: (
    projectId: string,
    connId: string,
    payload: DbQueryRequest
  ): Promise<DbQueryResponse> =>
    request<DbQueryResponse>(
      `/api/projects/${enc(projectId)}/db-connections/${enc(connId)}/query`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  // ── Bugs & Retest ───────────────────────────────────────────────────────
  detectBugs: (projectId: string, payload: DetectBugsRequest): Promise<DetectBugsResponse> =>
    request<DetectBugsResponse>(`/api/projects/${enc(projectId)}/bugs/detect`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listBugs: (
    projectId: string,
    filters?: { bug_status?: string | null; severity?: string | null; module_id?: string | null }
  ): Promise<BugReportResponse[]> =>
    request<BugReportResponse[]>(
      `/api/projects/${enc(projectId)}/bugs${buildQuery({
        bug_status: filters?.bug_status,
        severity: filters?.severity,
        module_id: filters?.module_id,
      })}`
    ),

  getBugDetail: (projectId: string, bugId: string): Promise<BugDetailResponse> =>
    request<BugDetailResponse>(`/api/projects/${enc(projectId)}/bugs/${enc(bugId)}`),

  updateBugStatus: (
    projectId: string,
    bugId: string,
    payload: BugStatusUpdateRequest
  ): Promise<BugDetailResponse> =>
    request<BugDetailResponse>(`/api/projects/${enc(projectId)}/bugs/${enc(bugId)}/status`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  retestBug: (
    projectId: string,
    bugId: string,
    payload: BugRetestRequest = {}
  ): Promise<BugRetestResponse> =>
    request<BugRetestResponse>(`/api/projects/${enc(projectId)}/bugs/${enc(bugId)}/retest`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // ── Diffs & Regressions ─────────────────────────────────────────────────
  getSnapshotDiffs: (
    projectId: string,
    baseMapId: string,
    targetMapId: string
  ): Promise<DiffFindingResponse[]> =>
    request<DiffFindingResponse[]>(
      `/api/projects/${enc(projectId)}/diffs${buildQuery({
        base: baseMapId,
        target: targetMapId,
      })}`
    ),

  listRegressions: (projectId: string): Promise<RegressionSuiteResponse[]> =>
    request<RegressionSuiteResponse[]>(`/api/projects/${enc(projectId)}/regressions`),

  buildRegressionSuite: (
    projectId: string,
    payload: BuildRegressionRequest
  ): Promise<BuildRegressionResponse> =>
    request<BuildRegressionResponse>(`/api/projects/${enc(projectId)}/regressions/build`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  runRegressionSuite: (
    projectId: string,
    suiteId: string,
    payload: RunRegressionRequest = {}
  ): Promise<RunRegressionResponse> =>
    request<RunRegressionResponse>(
      `/api/projects/${enc(projectId)}/regressions/${enc(suiteId)}/run`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  // ── Reports & Exports ───────────────────────────────────────────────────
  generateReport: (
    projectId: string,
    payload: GenerateReportRequest
  ): Promise<ReportArtifactDetailResponse> =>
    request<ReportArtifactDetailResponse>(`/api/projects/${enc(projectId)}/reports/generate`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listReports: (projectId: string): Promise<ReportArtifactSummaryResponse[]> =>
    request<ReportArtifactSummaryResponse[]>(`/api/projects/${enc(projectId)}/reports`),

  getReport: (projectId: string, reportId: string): Promise<ReportArtifactDetailResponse> =>
    request<ReportArtifactDetailResponse>(
      `/api/projects/${enc(projectId)}/reports/${enc(reportId)}`
    ),

  downloadReportPdf: (projectId: string, reportId: string, reportCode: string): Promise<string> =>
    downloadFile(
      `/api/projects/${enc(projectId)}/reports/${enc(reportId)}/export/pdf`,
      `${reportCode}.pdf`
    ),

  downloadReportXlsx: (projectId: string, reportId: string, reportCode: string): Promise<string> =>
    downloadFile(
      `/api/projects/${enc(projectId)}/reports/${enc(reportId)}/export/xlsx`,
      `${reportCode}.xlsx`
    ),

  // ── Traceability, Retention, Webhooks & Pipeline ────────────────────────
  getTraceability: (projectId: string): Promise<TraceabilityGraphResponse> =>
    request<TraceabilityGraphResponse>(`/api/projects/${enc(projectId)}/traceability`),

  pruneRetention: (projectId: string): Promise<RetentionPruneResponse> =>
    request<RetentionPruneResponse>(`/api/projects/${enc(projectId)}/retention/prune`, {
      method: "POST",
    }),

  listWebhooks: (projectId: string): Promise<WebhookConfigResponse[]> =>
    request<WebhookConfigResponse[]>(`/api/projects/${enc(projectId)}/webhooks`),

  createWebhook: (
    projectId: string,
    payload: CreateWebhookRequest
  ): Promise<WebhookConfigResponse> =>
    request<WebhookConfigResponse>(`/api/projects/${enc(projectId)}/webhooks`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteWebhook: (projectId: string, webhookId: string): Promise<Record<string, boolean>> =>
    request<Record<string, boolean>>(
      `/api/projects/${enc(projectId)}/webhooks/${enc(webhookId)}`,
      { method: "DELETE" }
    ),

  runPipeline: (projectId: string, payload: PipelineRequest): Promise<PipelineResponse> =>
    request<PipelineResponse>(`/api/projects/${enc(projectId)}/pipeline`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};

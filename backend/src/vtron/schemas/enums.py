"""Domain enumerations aligned with docs/functional-modules.md."""

from __future__ import annotations

from enum import StrEnum


class EnvironmentType(StrEnum):
    LOCAL = "local"
    DEV = "dev"
    QA = "qa"
    STAGING = "staging"
    PROD = "prod"


class BrowserEngine(StrEnum):
    CHROMIUM = "chromium"
    FIREFOX = "firefox"
    WEBKIT = "webkit"


class ProjectStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class ConnectionStatus(StrEnum):
    UNKNOWN = "unknown"
    CONNECTED = "connected"
    AUTH_REQUIRED = "auth_required"
    FAILED = "failed"


class FailureClass(StrEnum):
    ACTUAL_DEFECT = "actual_defect"
    EXPECTED_BEHAVIOR = "expected_behavior"
    ENVIRONMENT_FAILURE = "environment_failure"
    NETWORK_FAILURE = "network_failure"
    AUTH_FAILURE = "auth_failure"
    INCONCLUSIVE = "inconclusive"


class TestingCapability(StrEnum):
    FUNCTIONAL = "functional"
    UI = "ui"
    POSITIVE = "positive"
    NEGATIVE = "negative"
    BOUNDARY_VALUE = "boundary_value"
    API = "api"
    DATABASE = "database"
    INTEGRATION = "integration"
    EXPLORATORY = "exploratory"
    REGRESSION = "regression"
    CROSS_BROWSER = "cross_browser"
    USABILITY = "usability"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class AuditDecision(StrEnum):
    ALLOW = "allow"
    DENY = "deny"
    APPROVED = "approved"
    BLOCKED = "blocked"
    INFO = "info"
    WARN = "warn"


class ArtifactType(StrEnum):
    SCREENSHOT = "screenshot"
    CONSOLE_LOG = "console_log"
    NETWORK_LOG = "network_log"
    DOM_SNIPPET = "dom_snippet"
    DB_RESULT = "db_result"
    TRACE_ZIP = "trace_zip"
    VIDEO = "video"
    DIFF_IMAGE = "diff_image"


class CrawlStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    PAUSED_AUTH = "paused_auth"
    COMPLETED = "completed"
    BUDGET_EXHAUSTED = "budget_exhausted"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AuthMode(StrEnum):
    ANONYMOUS = "anonymous"
    CREDENTIAL_REF = "credential_ref"
    MANUAL_PAUSED = "manual_paused"


class PageType(StrEnum):
    HOME = "home"
    LOGIN = "login"
    REGISTER = "register"
    LIST = "list"
    DETAIL = "detail"
    FORM = "form"
    DASHBOARD = "dashboard"
    SETTINGS = "settings"
    ERROR = "error"
    OTHER = "other"


class ElementKind(StrEnum):
    LINK = "link"
    BUTTON = "button"
    INPUT = "input"
    TEXTAREA = "textarea"
    SELECT = "select"
    CHECKBOX = "checkbox"
    RADIO = "radio"
    TABLE = "table"
    LIST = "list"
    NAV_MENU = "nav_menu"
    FORM = "form"


class SafetyFlag(StrEnum):
    SAFE = "safe"
    SUBMIT = "submit"
    AUTH = "auth"
    DESTRUCTIVE_SUSPECT = "destructive_suspect"
    PAYMENT_SUSPECT = "payment_suspect"


class WorkflowActionType(StrEnum):
    LINK_NAV = "link_nav"
    FORM_SUBMIT = "form_submit"
    REDIRECT = "redirect"
    MENU_CLICK = "menu_click"
    API_TRANSITION = "api_transition"


class ApiSafetyClass(StrEnum):
    READ_ONLY = "read-only"
    REVERSIBLE_WRITE = "reversible-write"
    IRREVERSIBLE_EXTERNAL = "irreversible/external"


class SseEventType(StrEnum):
    RUN_STATUS = "run.status"
    AGENT_STAGE = "agent.stage"
    STEP_STARTED = "step.started"
    STEP_COMPLETED = "step.completed"
    SCREENSHOT_CAPTURED = "screenshot.captured"
    LOG_ENTRY = "log.entry"
    METRICS_UPDATED = "metrics.updated"
    BUG_DETECTED = "bug.detected"
    APPROVAL_REQUESTED = "approval.requested"
    BUDGET_WARNING = "budget.warning"
    DIFF_DETECTED = "diff.detected"
    REPORT_READY = "report.ready"
    SYSTEM_KILL_SWITCH = "system.kill_switch"


class RiskLevel(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class DbEngine(StrEnum):
    POSTGRES = "postgres"
    MYSQL = "mysql"
    SQLITE = "sqlite"


class DiffChangeType(StrEnum):
    PAGE_ADDED = "page_added"
    PAGE_REMOVED = "page_removed"
    ELEMENT_ADDED = "element_added"
    ELEMENT_REMOVED = "element_removed"
    FORM_CHANGED = "form_changed"
    WORKFLOW_CHANGED = "workflow_changed"
    API_CHANGED = "api_changed"
    UI_LAYOUT_SHIFT = "ui_layout_shift"


class DiffSeverity(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class TestPlanStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    SUPERSEDED = "superseded"


class TestCasePriority(StrEnum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"


class ExecutionStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"
    NOT_EXECUTED = "NOT EXECUTED"


class ApprovalState(StrEnum):
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    NEEDS_REVISION = "needs_revision"


class ApprovalDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"
    NEEDS_REVISION = "needs_revision"


class TestCaseSource(StrEnum):
    AI_GENERATED = "ai_generated"
    HUMAN_CREATED = "human_created"
    AI_EDITED_BY_HUMAN = "ai_edited_by_human"


class ExecutionRunType(StrEnum):
    FULL = "full"
    SELECTED = "selected"
    REGRESSION = "regression"
    BUG_REPRO = "bug_repro"
    BUG_RETEST = "bug_retest"


class ExecutionRunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    PAUSED_APPROVAL = "paused_approval"
    COMPLETED = "completed"
    BUDGET_EXHAUSTED = "budget_exhausted"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class StepStatus(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    BLOCKED = "blocked"
    SKIPPED = "skipped"
    RETRIED = "retried"


class ApprovalRequestType(StrEnum):
    CREDENTIALS_NEEDED = "credentials_needed"
    DESTRUCTIVE_ACTION = "destructive_action"
    PROD_ACTION = "prod_action"
    MUTATING_API = "mutating_api"


class ApprovalRequestStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    CONSUMED = "consumed"
    REVOKED = "revoked"
    EXPIRED = "expired"


class BugSeverity(StrEnum):
    CRITICAL = "Critical"
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class BugReproStatus(StrEnum):
    REPRODUCED_CONSISTENT = "reproduced_consistent"
    REPRODUCED_INTERMITTENT = "reproduced_intermittent"
    NOT_REPRODUCED = "not_reproduced"
    PENDING_REPRO = "pending_repro"


class BugStatus(StrEnum):
    SUSPECTED = "suspected"
    CONFIRMED = "confirmed"
    TRIAGED = "triaged"
    IN_PROGRESS = "in_progress"
    FIXED_PENDING_RETEST = "fixed_pending_retest"
    VERIFIED_FIXED = "verified_fixed"
    REOPENED = "reopened"
    WONT_FIX = "wont_fix"
    DUPLICATE = "duplicate"
    REJECTED_NOT_A_BUG = "rejected_not_a_bug"


class RegressionSuiteType(StrEnum):
    CORE_SMOKE = "core_smoke"
    CHANGE_IMPACT = "change_impact"
    BUG_RETEST = "bug_retest"
    CUSTOM = "custom"


class RegressionInclusionReason(StrEnum):
    CORE = "core"
    DIFF_IMPACT = "diff_impact"
    BUG_RETEST = "bug_retest"
    MANUAL = "manual"


class TraceEntityType(StrEnum):
    REQUIREMENT = "requirement"
    MODULE = "module"
    WORKFLOW = "workflow"
    PAGE = "page"
    DIFF_FINDING = "diff_finding"
    TEST_PLAN = "test_plan"
    TEST_CASE = "test_case"
    EXECUTION_RUN = "execution_run"
    EVIDENCE = "evidence"
    BUG = "bug"
    REGRESSION_SUITE = "regression_suite"


class TraceRelation(StrEnum):
    COVERS = "covers"
    VALIDATES = "validates"
    TRIGGERS = "triggers"
    PROVES = "proves"
    REGRESSES = "regresses"
    RETESTS = "retests"
    SUPERSEDES = "supersedes"


class WebhookProvider(StrEnum):
    GITHUB = "github"
    GITLAB = "gitlab"
    AZURE_DEVOPS = "azure_devops"
    GENERIC = "generic"


class WebhookDirection(StrEnum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"

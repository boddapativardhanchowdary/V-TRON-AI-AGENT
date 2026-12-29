"""Phase 7: Bug Detection Agent — 6-class taxonomy, dedup fingerprint, & strict invariants."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence

from vtron.errors import ErrorCode, VtronError
from vtron.schemas.enums import (
    BugReproStatus,
    BugSeverity,
    BugStatus,
    FailureClass,
    TestCasePriority,
)

_NORM_RE = re.compile(r"[^a-z0-9\s]+")
_WS_RE = re.compile(r"\s+")

DEFECT_ELIGIBLE_CLASSES: frozenset[FailureClass] = frozenset(
    {FailureClass.ACTUAL_DEFECT, FailureClass.INCONCLUSIVE}
)


def compute_bug_dedup_fingerprint(
    *,
    module_code: str,
    title: str,
    linked_test_case_id: str | None,
    failure_class: FailureClass,
) -> str:
    norm_title = _WS_RE.sub(" ", _NORM_RE.sub(" ", title.lower())).strip()
    canonical = json.dumps(
        [module_code.strip().upper(), norm_title, linked_test_case_id or "", failure_class.value],
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def is_eligible_for_bug(failure_class: FailureClass | None) -> bool:
    return failure_class in DEFECT_ELIGIBLE_CLASSES


def score_severity_and_priority(
    *,
    failure_class: FailureClass,
    error_message: str,
    module_risk_level: str,
) -> tuple[BugSeverity, TestCasePriority]:
    msg_l = error_message.lower()
    if any(k in msg_l for k in ("500", "crash", "data loss", "security", "auth bypass")):
        return BugSeverity.CRITICAL, TestCasePriority.P1
    if module_risk_level == "critical" and failure_class == FailureClass.ACTUAL_DEFECT:
        return BugSeverity.CRITICAL, TestCasePriority.P1
    if module_risk_level == "high" and failure_class == FailureClass.ACTUAL_DEFECT:
        return BugSeverity.HIGH, TestCasePriority.P1
    if failure_class == FailureClass.ACTUAL_DEFECT:
        return BugSeverity.MEDIUM, TestCasePriority.P2
    return BugSeverity.LOW, TestCasePriority.P3


def evaluate_repro_outcome(replay_statuses: Sequence[str]) -> tuple[BugReproStatus, BugStatus]:
    """Derive reproducibility_status & agent bug_status from fresh-context replay outcomes.

    Invariant: `confirmed` requires ALL replays failing (`reproduced_consistent`).
    Mixed pass/fail (`reproduced_intermittent`) MUST stay `suspected`!
    """
    if not replay_statuses:
        return BugReproStatus.PENDING_REPRO, BugStatus.SUSPECTED
    fail_count = sum(1 for s in replay_statuses if s == "FAIL")
    pass_count = sum(1 for s in replay_statuses if s == "PASS")
    total = len(replay_statuses)
    if fail_count == total and total >= 1:
        return BugReproStatus.REPRODUCED_CONSISTENT, BugStatus.CONFIRMED
    if fail_count > 0 and pass_count > 0:
        return BugReproStatus.REPRODUCED_INTERMITTENT, BugStatus.SUSPECTED
    if pass_count == total:
        return BugReproStatus.NOT_REPRODUCED, BugStatus.SUSPECTED
    return BugReproStatus.PENDING_REPRO, BugStatus.SUSPECTED


def enforce_bug_creation_invariants(
    *,
    evidence_artifact_ids: Sequence[str],
    valid_project_artifact_ids: set[str],
    failure_class: FailureClass,
    bug_status: BugStatus,
    reproducibility_status: BugReproStatus,
    repro_run_id: str | None,
    by_agent: bool,
) -> None:
    """Enforce EVIDENCE_REQUIRED_FOR_BUG and REPRO_REQUIRED_FOR_CONFIRMED hard invariants."""
    valid_attached = [aid for aid in evidence_artifact_ids if aid in valid_project_artifact_ids]
    if not valid_attached:
        raise VtronError(
            ErrorCode.EVIDENCE_REQUIRED_FOR_BUG,
            "Cannot file bug report without at least 1 valid project-scoped evidence artifact.",
            "Capture and attach a screenshot or log evidence artifact in the same project first.",
            retryable=False,
        )
    if failure_class not in DEFECT_ELIGIBLE_CLASSES:
        raise VtronError(
            ErrorCode.SCHEMA_VALIDATION_FAILED,
            f"Failure class {failure_class.value!r} cannot create a bug report.",
            "Only 'actual_defect' or 'inconclusive' failures may open bug reports.",
            retryable=False,
        )
    if by_agent and bug_status == BugStatus.CONFIRMED:
        if (
            not repro_run_id
            or reproducibility_status != BugReproStatus.REPRODUCED_CONSISTENT
        ):
            raise VtronError(
                ErrorCode.REPRO_REQUIRED_FOR_CONFIRMED,
                "Agent-filed 'confirmed' bug requires non-null repro_run_id with "
                "reproducibility_status='reproduced_consistent'.",
                "Keep intermittent or unreproduced issues as 'suspected' until reproduced.",
                retryable=False,
            )

import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  Check,
  Edit3,
  FileCheck2,
  Plus,
  Sparkles,
  X,
} from "lucide-react";
import {
  ApiError,
  vtronApi,
  type ApprovalDecision,
  type ModuleResponse,
  type TestCasePriority,
  type TestCaseResponse,
  type TestingCapability,
  type TestStepSpec,
} from "../api/client";
import {
  ApprovalBadge,
  CodeChip,
  ExecutionStatusBadge,
  PriorityBadge,
} from "./Badges";

interface TestCasesPanelProps {
  projectId: string;
}

const CAPABILITY_OPTIONS: TestingCapability[] = [
  "functional",
  "ui",
  "positive",
  "negative",
  "boundary_value",
  "api",
  "database",
  "integration",
  "exploratory",
  "regression",
  "cross_browser",
  "usability",
];

function validateHumanReviewer(name: string): string | null {
  const trimmed = name.trim();
  if (!trimmed) return "Human reviewer identifier is required.";
  if (trimmed.toLowerCase().startsWith("agent:")) {
    return "Reviewer must be a human operator — values starting with 'agent:' are forbidden.";
  }
  return null;
}

export function TestCasesPanel({ projectId }: TestCasesPanelProps) {
  const [cases, setCases] = useState<TestCaseResponse[]>([]);
  const [modules, setModules] = useState<ModuleResponse[]>([]);
  const [loading, setLoading] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [runAi, setRunAi] = useState(false);
  const [maxPerModule, setMaxPerModule] = useState(12);

  // Filters
  const [moduleFilter, setModuleFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [approvalFilter, setApprovalFilter] = useState("");
  const [priorityFilter, setPriorityFilter] = useState("");
  const [capabilityFilter, setCapabilityFilter] = useState("");

  // Selection & Human Approval Controls
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [reviewer, setReviewer] = useState("operator");
  const [approvalComment, setApprovalComment] = useState("");
  const [approving, setApproving] = useState(false);

  // Expand / Edit / Create states
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [editing, setEditing] = useState<TestCaseResponse | null>(null);
  const [showCreate, setShowCreate] = useState(false);

  // Create form fields
  const [newModuleId, setNewModuleId] = useState("");
  const [newTitle, setNewTitle] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newPre, setNewPre] = useState("");
  const [newExpected, setNewExpected] = useState("");
  const [newPriority, setNewPriority] = useState<TestCasePriority>("P2");
  const [newUrlHint, setNewUrlHint] = useState("/");
  const [newCaps, setNewCaps] = useState<TestingCapability[]>(["functional"]);
  const [newDataJson, setNewDataJson] = useState("{}");

  // Edit modal fields
  const [editTitle, setEditTitle] = useState("");
  const [editDesc, setEditDesc] = useState("");
  const [editPre, setEditPre] = useState("");
  const [editExpected, setEditExpected] = useState("");
  const [editPriority, setEditPriority] = useState<TestCasePriority>("P2");
  const [editDataJson, setEditDataJson] = useState("{}");
  const [saving, setSaving] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadCases = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await vtronApi.listTestCases(projectId, {
        module_id: moduleFilter || null,
        execution_status: statusFilter || null,
        approval_state: approvalFilter || null,
        priority: priorityFilter || null,
      });
      setCases(list);
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Failed to load test cases."
      );
    } finally {
      setLoading(false);
    }
  }, [projectId, moduleFilter, statusFilter, approvalFilter, priorityFilter]);

  useEffect(() => {
    void loadCases();
  }, [loadCases]);

  useEffect(() => {
    vtronApi
      .listModules(projectId)
      .then((list) => {
        setModules(list);
        if (list.length > 0 && !newModuleId) {
          setNewModuleId(list[0].id);
        }
      })
      .catch(() => {
        // non-blocking
      });
  }, [projectId, newModuleId]);

  const filteredCases = capabilityFilter
    ? cases.filter((c) => c.capability_tags.includes(capabilityFilter))
    : cases;

  async function handleGenerate() {
    setGenerating(true);
    setError(null);
    setNotice(null);
    try {
      const res = await vtronApi.generateTestCases(projectId, {
        max_cases_per_module: maxPerModule,
        run_ai: runAi,
      });
      setNotice(
        `Created ${res.created_count} case(s) · dedup skipped ${res.deduplicated_skipped_count} · duplicate candidates ${res.duplicate_candidates_count}.`
      );
      await loadCases();
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Case generation failed."
      );
    } finally {
      setGenerating(false);
    }
  }

  async function submitDecision(ids: string[], decision: ApprovalDecision) {
    if (ids.length === 0) return;
    const revErr = validateHumanReviewer(reviewer);
    if (revErr) {
      setError(revErr);
      return;
    }
    setApproving(true);
    setError(null);
    setNotice(null);
    try {
      const res = await vtronApi.approveTestCases(projectId, {
        test_case_ids: ids,
        decision,
        reviewer: reviewer.trim(),
        comment: approvalComment.trim() || null,
      });
      setNotice(`Updated ${res.updated_count} test case(s) to ${decision} by ${reviewer.trim()}.`);
      setSelectedIds([]);
      setApprovalComment("");
      await loadCases();
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Approval update failed."
      );
    } finally {
      setApproving(false);
    }
  }

  function openEdit(tc: TestCaseResponse) {
    setEditing(tc);
    setEditTitle(tc.scenario_title);
    setEditDesc(tc.description);
    setEditPre(tc.preconditions);
    setEditExpected(tc.expected_result);
    setEditPriority(tc.priority);
    setEditDataJson(JSON.stringify(tc.test_data ?? {}, null, 2));
    setError(null);
  }

  async function handleSaveEdit(e: FormEvent) {
    e.preventDefault();
    if (!editing) return;
    const revErr = validateHumanReviewer(reviewer);
    if (revErr) {
      setError(revErr);
      return;
    }
    let parsedData: Record<string, unknown>;
    try {
      parsedData = JSON.parse(editDataJson) as Record<string, unknown>;
    } catch {
      setError("Test Data must be valid JSON.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await vtronApi.updateTestCase(projectId, editing.id, {
        scenario_title: editTitle.trim(),
        description: editDesc.trim(),
        preconditions: editPre.trim(),
        expected_result: editExpected.trim(),
        priority: editPriority,
        test_data: parsedData,
        editor: reviewer.trim(),
      });
      setEditing(null);
      setNotice(`Updated ${editing.tc_code}. Re-approval is required if version changed.`);
      await loadCases();
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Update failed."
      );
    } finally {
      setSaving(false);
    }
  }

  async function handleCreateCase(e: FormEvent) {
    e.preventDefault();
    if (!newModuleId || !newTitle.trim() || !newExpected.trim()) {
      setError("Module, Scenario Title, and Expected Result are required.");
      return;
    }
    let parsedData: Record<string, unknown>;
    try {
      parsedData = JSON.parse(newDataJson) as Record<string, unknown>;
    } catch {
      setError("Test Data must be valid JSON.");
      return;
    }
    const steps: TestStepSpec[] = [
      { step_no: 1, action: "navigate", target_hint: newUrlHint.trim() || "/" },
      {
        step_no: 2,
        action: "assert",
        target_hint: "body",
        assertion_spec: { type: "visible", expected: "true", selector: "body" },
      },
    ];
    setSaving(true);
    setError(null);
    try {
      const created = await vtronApi.createTestCase(projectId, {
        module_id: newModuleId,
        scenario_title: newTitle.trim(),
        description: newDesc.trim() || newTitle.trim(),
        preconditions: newPre.trim(),
        steps,
        test_data: parsedData,
        expected_result: newExpected.trim(),
        capability_tags: newCaps,
        priority: newPriority,
        is_regression_core: false,
      });
      setShowCreate(false);
      setNewTitle("");
      setNewDesc("");
      setNewPre("");
      setNewExpected("");
      setNewDataJson("{}");
      setNotice(`Created manual test case ${created.tc_code}.`);
      await loadCases();
    } catch (err) {
      setError(
        err instanceof ApiError ? `${err.errorCode}: ${err.message}` : "Failed to create case."
      );
    } finally {
      setSaving(false);
    }
  }

  function toggleSelection(id: string) {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  }

  function toggleAllVisible() {
    if (selectedIds.length === filteredCases.length && filteredCases.length > 0) {
      setSelectedIds([]);
    } else {
      setSelectedIds(filteredCases.map((c) => c.id));
    }
  }

  return (
    <div className="space-y-5">
      {/* Top Action Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/75 px-4 py-3">
        <div className="flex items-center gap-2 text-sm">
          <FileCheck2 className="h-4 w-4 text-cyan-400" />
          <span className="font-semibold text-slate-100">
            Test Cases ({filteredCases.length})
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-400">
            Max/mod
            <input
              type="number"
              min={1}
              max={50}
              value={maxPerModule}
              onChange={(e) => setMaxPerModule(Number(e.target.value) || 12)}
              className="w-14 rounded border border-slate-700 bg-slate-950 px-2 py-1 font-mono text-xs text-slate-100"
            />
          </label>
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={runAi}
              onChange={(e) => setRunAi(e.target.checked)}
            />
            run_ai
          </label>
          <button
            type="button"
            disabled={generating}
            onClick={() => void handleGenerate()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-60"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {generating ? "Generating..." : "Generate Cases"}
          </button>
          <button
            type="button"
            onClick={() => setShowCreate((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
          >
            <Plus className="h-3.5 w-3.5" />
            Manual Case
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-2.5 rounded-xl border border-slate-800/80 bg-slate-900/50 px-4 py-3 text-xs">
        <select
          aria-label="Filter by module"
          value={moduleFilter}
          onChange={(e) => setModuleFilter(e.target.value)}
          className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-200"
        >
          <option value="">All Modules</option>
          {modules.map((m) => (
            <option key={m.id} value={m.id}>
              {m.module_code} — {m.name}
            </option>
          ))}
        </select>
        <select
          aria-label="Filter by execution status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-200"
        >
          <option value="">All Statuses</option>
          <option value="PASS">PASS</option>
          <option value="FAIL">FAIL</option>
          <option value="BLOCKED">BLOCKED</option>
          <option value="NOT EXECUTED">NOT EXECUTED</option>
        </select>
        <select
          aria-label="Filter by approval state"
          value={approvalFilter}
          onChange={(e) => setApprovalFilter(e.target.value)}
          className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-200"
        >
          <option value="">All Approvals</option>
          <option value="pending_review">pending_review</option>
          <option value="approved">approved</option>
          <option value="needs_revision">needs_revision</option>
          <option value="rejected">rejected</option>
        </select>
        <select
          aria-label="Filter by priority"
          value={priorityFilter}
          onChange={(e) => setPriorityFilter(e.target.value)}
          className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-200"
        >
          <option value="">All Priorities</option>
          <option value="P1">P1</option>
          <option value="P2">P2</option>
          <option value="P3">P3</option>
          <option value="P4">P4</option>
        </select>
        <select
          aria-label="Filter by capability"
          value={capabilityFilter}
          onChange={(e) => setCapabilityFilter(e.target.value)}
          className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-200"
        >
          <option value="">All Capabilities</option>
          {CAPABILITY_OPTIONS.map((cap) => (
            <option key={cap} value={cap}>
              {cap}
            </option>
          ))}
        </select>
      </div>

      {/* Human Reviewer & Bulk Approval Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-indigo-800/60 bg-indigo-950/25 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2.5 text-xs">
          <label className="text-indigo-200 font-medium" htmlFor="tc-human-reviewer">
            Human Reviewer
          </label>
          <input
            id="tc-human-reviewer"
            aria-label="Human reviewer"
            value={reviewer}
            onChange={(e) => setReviewer(e.target.value)}
            placeholder="operator"
            className="w-36 rounded border border-indigo-700/70 bg-slate-950 px-2.5 py-1 font-mono text-xs text-slate-100"
          />
          <input
            aria-label="Approval comment"
            value={approvalComment}
            onChange={(e) => setApprovalComment(e.target.value)}
            placeholder="Optional review comment..."
            className="w-48 rounded border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-100"
          />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-slate-400">{selectedIds.length} selected</span>
          <button
            type="button"
            disabled={selectedIds.length === 0 || approving}
            onClick={() => void submitDecision(selectedIds, "approved")}
            className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-40"
          >
            <Check className="h-3.5 w-3.5" />
            Approve Selected
          </button>
          <button
            type="button"
            disabled={selectedIds.length === 0 || approving}
            onClick={() => void submitDecision(selectedIds, "needs_revision")}
            className="rounded-lg border border-indigo-600 bg-indigo-950/70 px-3 py-1.5 text-xs font-semibold text-indigo-200 hover:bg-indigo-900/70 disabled:opacity-40"
          >
            Needs Revision
          </button>
          <button
            type="button"
            disabled={selectedIds.length === 0 || approving}
            onClick={() => void submitDecision(selectedIds, "rejected")}
            className="rounded-lg border border-rose-700 bg-rose-950/70 px-3 py-1.5 text-xs font-semibold text-rose-200 hover:bg-rose-900/70 disabled:opacity-40"
          >
            Reject
          </button>
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-700/70 bg-rose-950/60 px-4 py-2.5 text-sm text-rose-200">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-lg border border-emerald-700/60 bg-emerald-950/50 px-4 py-2.5 text-sm text-emerald-200">
          {notice}
        </div>
      )}

      {/* Manual Test Case Form */}
      {showCreate && (
        <form
          onSubmit={(e) => void handleCreateCase(e)}
          className="rounded-2xl border border-slate-700 bg-slate-900/90 p-5 space-y-3"
        >
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-100">Create Manual Test Case</h3>
            <button type="button" onClick={() => setShowCreate(false)} className="text-slate-400 hover:text-slate-200">
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <select
              aria-label="New case module"
              value={newModuleId}
              onChange={(e) => setNewModuleId(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
            >
              {modules.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.module_code} — {m.name}
                </option>
              ))}
            </select>
            <select
              aria-label="New case priority"
              value={newPriority}
              onChange={(e) => setNewPriority(e.target.value as TestCasePriority)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
            >
              <option value="P1">P1</option>
              <option value="P2">P2</option>
              <option value="P3">P3</option>
              <option value="P4">P4</option>
            </select>
            <input
              value={newUrlHint}
              onChange={(e) => setNewUrlHint(e.target.value)}
              placeholder="Target path (e.g. /login)"
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-slate-100"
            />
          </div>
          <input
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            placeholder="Scenario title *"
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
          />
          <textarea
            rows={2}
            value={newDesc}
            onChange={(e) => setNewDesc(e.target.value)}
            placeholder="Description"
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
          />
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              value={newPre}
              onChange={(e) => setNewPre(e.target.value)}
              placeholder="Preconditions"
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
            />
            <input
              value={newExpected}
              onChange={(e) => setNewExpected(e.target.value)}
              placeholder="Expected result *"
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
            />
          </div>
          <div className="flex flex-wrap gap-2">
            {CAPABILITY_OPTIONS.map((cap) => (
              <label key={cap} className="inline-flex items-center gap-1 rounded border border-slate-800 bg-slate-950 px-2 py-1 text-[11px] text-slate-300">
                <input
                  type="checkbox"
                  checked={newCaps.includes(cap)}
                  onChange={() =>
                    setNewCaps((prev) =>
                      prev.includes(cap) ? prev.filter((x) => x !== cap) : [...prev, cap]
                    )
                  }
                />
                {cap}
              </label>
            ))}
          </div>
          <textarea
            rows={2}
            value={newDataJson}
            onChange={(e) => setNewDataJson(e.target.value)}
            placeholder='Test data JSON (e.g. {"email": "qa@example.com"})'
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-slate-100"
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowCreate(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-cyan-500 px-4 py-1.5 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
            >
              {saving ? "Saving..." : "Create Case"}
            </button>
          </div>
        </form>
      )}

      {/* Test Cases Table */}
      <section className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/75">
        {loading && <div className="px-5 py-3 text-xs text-slate-400">Loading test cases...</div>}
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-950/60 text-[11px] uppercase tracking-wider text-slate-400">
              <tr>
                <th className="px-3 py-2.5">
                  <input
                    type="checkbox"
                    aria-label="Select all visible test cases"
                    checked={
                      filteredCases.length > 0 && selectedIds.length === filteredCases.length
                    }
                    onChange={toggleAllVisible}
                  />
                </th>
                <th className="px-3 py-2.5">TC ID</th>
                <th className="px-3 py-2.5">Scenario / Module</th>
                <th className="px-3 py-2.5">Priority</th>
                <th className="px-3 py-2.5">Approval</th>
                <th className="px-3 py-2.5">Execution</th>
                <th className="px-4 py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {filteredCases.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-6 py-10 text-center text-slate-500">
                    No test cases match the current filters.
                  </td>
                </tr>
              ) : (
                filteredCases.map((tc) => {
                  const isExpanded = expandedId === tc.id;
                  return (
                    <tr key={tc.id} className="align-top hover:bg-slate-800/30">
                      <td className="px-3 py-3">
                        <input
                          type="checkbox"
                          aria-label={`Select ${tc.tc_code}`}
                          checked={selectedIds.includes(tc.id)}
                          onChange={() => toggleSelection(tc.id)}
                        />
                      </td>
                      <td className="px-3 py-3 whitespace-nowrap">
                        <div className="flex flex-col gap-1">
                          <CodeChip code={tc.tc_code} />
                          <span className="font-mono text-[10px] text-slate-500">
                            v{tc.version}
                          </span>
                        </div>
                      </td>
                      <td className="px-3 py-3 max-w-xl">
                        <button
                          type="button"
                          onClick={() => setExpandedId(isExpanded ? null : tc.id)}
                          className="text-left font-medium text-slate-100 hover:text-cyan-300"
                        >
                          {tc.scenario_title}
                        </button>
                        <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-400">
                          <span>{tc.module_name}</span>
                          <span>·</span>
                          <span className="text-slate-500">{tc.project_name}</span>
                          {tc.duplicate_candidate && (
                            <span className="rounded border border-amber-600/70 bg-amber-950/70 px-1.5 py-0.5 font-mono text-[10px] text-amber-200">
                              duplicate_candidate
                            </span>
                          )}
                          {tc.is_stale_approval && (
                            <span
                              data-testid={`stale-badge-${tc.tc_code}`}
                              className="inline-flex items-center gap-1 rounded border border-orange-500/80 bg-orange-950/80 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-orange-200"
                            >
                              <AlertTriangle className="h-3 w-3" />
                              STALE_TEST_APPROVAL
                            </span>
                          )}
                        </div>
                        <div className="mt-1 flex flex-wrap gap-1">
                          {tc.capability_tags.map((tag) => (
                            <span
                              key={`${tc.id}-${tag}`}
                              className="rounded border border-slate-700/80 bg-slate-950 px-1.5 py-0.5 font-mono text-[10px] text-slate-400"
                            >
                              {tag}
                            </span>
                          ))}
                        </div>

                        {/* All 12 required Test Case fields on expand */}
                        {isExpanded && (
                          <div className="mt-3 rounded-xl border border-slate-800 bg-slate-950/80 p-3.5 text-xs space-y-2.5">
                            <dl className="grid gap-2 sm:grid-cols-2">
                              <div>
                                <dt className="text-[10px] uppercase text-slate-500">1. TC ID</dt>
                                <dd className="font-mono text-cyan-300">{tc.tc_code}</dd>
                              </div>
                              <div>
                                <dt className="text-[10px] uppercase text-slate-500">2. Project</dt>
                                <dd className="text-slate-200">{tc.project_name}</dd>
                              </div>
                              <div>
                                <dt className="text-[10px] uppercase text-slate-500">3. Module</dt>
                                <dd className="text-slate-200">{tc.module_name}</dd>
                              </div>
                              <div>
                                <dt className="text-[10px] uppercase text-slate-500">4. Scenario Title</dt>
                                <dd className="text-slate-200">{tc.scenario_title}</dd>
                              </div>
                              <div className="sm:col-span-2">
                                <dt className="text-[10px] uppercase text-slate-500">5. Description</dt>
                                <dd className="text-slate-300">{tc.description}</dd>
                              </div>
                              <div className="sm:col-span-2">
                                <dt className="text-[10px] uppercase text-slate-500">6. Preconditions</dt>
                                <dd className="text-slate-300">{tc.preconditions || "None"}</dd>
                              </div>
                              <div className="sm:col-span-2">
                                <dt className="text-[10px] uppercase text-slate-500">7. Test Steps</dt>
                                <dd>
                                  <ol className="list-decimal space-y-0.5 pl-4 font-mono text-[11px] text-slate-300">
                                    {tc.steps.map((s) => (
                                      <li key={`${tc.id}-s-${s.step_no}`}>
                                        {s.action} → {s.target_hint}
                                        {s.input_data_ref ? ` [data:${s.input_data_ref}]` : ""}
                                        {s.assertion_spec ? ` assert(${s.assertion_spec.type}=${s.assertion_spec.expected})` : ""}
                                      </li>
                                    ))}
                                  </ol>
                                </dd>
                              </div>
                              <div className="sm:col-span-2">
                                <dt className="text-[10px] uppercase text-slate-500">8. Test Data</dt>
                                <dd>
                                  <pre className="overflow-x-auto rounded bg-slate-900 p-2 font-mono text-[11px] text-slate-300">
                                    {JSON.stringify(tc.test_data, null, 2)}
                                  </pre>
                                </dd>
                              </div>
                              <div>
                                <dt className="text-[10px] uppercase text-slate-500">9. Expected Result</dt>
                                <dd className="text-emerald-200">{tc.expected_result}</dd>
                              </div>
                              <div>
                                <dt className="text-[10px] uppercase text-slate-500">10. Actual Result</dt>
                                <dd className="text-slate-300">{tc.actual_result ?? "—"}</dd>
                              </div>
                              <div>
                                <dt className="text-[10px] uppercase text-slate-500">11. Status</dt>
                                <dd className="mt-0.5">
                                  <ExecutionStatusBadge status={tc.execution_status} />
                                </dd>
                              </div>
                              <div>
                                <dt className="text-[10px] uppercase text-slate-500">12. Evidence</dt>
                                <dd className="text-slate-300 font-mono text-[11px]">
                                  {tc.evidence.length > 0 ? tc.evidence.join(", ") : "None yet"}
                                </dd>
                              </div>
                            </dl>
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-3">
                        <PriorityBadge priority={tc.priority} />
                      </td>
                      <td className="px-3 py-3">
                        <ApprovalBadge state={tc.approval_state} />
                      </td>
                      <td className="px-3 py-3">
                        <ExecutionStatusBadge status={tc.execution_status} />
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap space-x-1.5">
                        <button
                          type="button"
                          onClick={() => openEdit(tc)}
                          aria-label={`Edit ${tc.tc_code}`}
                          className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                        >
                          <Edit3 className="h-3 w-3" />
                          Edit
                        </button>
                        <button
                          type="button"
                          disabled={approving}
                          onClick={() => void submitDecision([tc.id], "approved")}
                          aria-label={`Approve ${tc.tc_code}`}
                          className="inline-flex items-center gap-1 rounded border border-emerald-700/70 bg-emerald-950/60 px-2 py-1 text-[11px] text-emerald-200 hover:bg-emerald-900/70 disabled:opacity-40"
                        >
                          <Check className="h-3 w-3" />
                          Approve
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* Inline Edit Modal */}
      {editing && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`Edit ${editing.tc_code}`}
          className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm"
        >
          <form
            onSubmit={(e) => void handleSaveEdit(e)}
            className="w-full max-w-2xl rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-2xl space-y-4"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <CodeChip code={editing.tc_code} />
                <h3 className="text-base font-semibold text-slate-100">Edit Test Case</h3>
              </div>
              <button
                type="button"
                onClick={() => setEditing(null)}
                className="text-slate-400 hover:text-slate-200"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <p className="text-xs text-amber-200/90">
              Editing increments the test case version and marks any previous approval as{" "}
              <code className="font-mono">STALE_TEST_APPROVAL</code> until re-approved by a human reviewer.
            </p>
            <div>
              <label className="mb-1 block text-xs text-slate-400">Scenario Title</label>
              <input
                value={editTitle}
                onChange={(e) => setEditTitle(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">Description</label>
              <textarea
                rows={2}
                value={editDesc}
                onChange={(e) => setEditDesc(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              />
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs text-slate-400">Preconditions</label>
                <input
                  value={editPre}
                  onChange={(e) => setEditPre(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-400">Priority</label>
                <select
                  value={editPriority}
                  onChange={(e) => setEditPriority(e.target.value as TestCasePriority)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
                >
                  <option value="P1">P1</option>
                  <option value="P2">P2</option>
                  <option value="P3">P3</option>
                  <option value="P4">P4</option>
                </select>
              </div>
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">Expected Result</label>
              <input
                value={editExpected}
                onChange={(e) => setEditExpected(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">Test Data (JSON)</label>
              <textarea
                rows={3}
                value={editDataJson}
                onChange={(e) => setEditDataJson(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-slate-100"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setEditing(null)}
                className="rounded-lg border border-slate-700 px-3.5 py-1.5 text-xs text-slate-300"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving}
                className="rounded-lg bg-cyan-500 px-4 py-1.5 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
              >
                {saving ? "Saving..." : "Save Changes"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { vtronApi, type TestCaseResponse } from "../api/client";
import { TestCasesPanel } from "./TestCasesPanel";

const CASE: TestCaseResponse = {
  id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  project_id: "11111111-1111-4111-8111-111111111111",
  project_name: "Demo App",
  module_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
  module_name: "Authentication",
  test_plan_id: null,
  workflow_id: null,
  tc_code: "TC-001",
  scenario_title: "Valid login redirects to dashboard",
  description: "Verify valid login works",
  preconditions: "User exists",
  steps: [{ step_no: 1, action: "navigate", target_hint: "/login" }],
  test_data: { username: "qa_user" },
  expected_result: "Dashboard visible",
  actual_result: null,
  execution_status: "NOT EXECUTED",
  evidence: [],
  capability_tags: ["functional", "positive"],
  priority: "P1",
  approval_state: "approved",
  approved_version: 1,
  is_stale_approval: true,
  dedup_hash: "abc",
  duplicate_candidate: true,
  is_regression_core: true,
  source: "ai_generated",
  version: 2,
  created_at: "2026-12-29T10:00:00Z",
  updated_at: "2026-12-29T11:00:00Z",
};

describe("TestCasesPanel governance", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("shows stale and duplicate badges, blocks agent: reviewer, and allows human approval", async () => {
    vi.spyOn(vtronApi, "listTestCases").mockResolvedValue([CASE]);
    vi.spyOn(vtronApi, "listModules").mockResolvedValue([]);
    const approveSpy = vi.spyOn(vtronApi, "approveTestCases").mockResolvedValue({
      updated_count: 1,
      approvals: [],
    });

    const user = userEvent.setup();
    render(<TestCasesPanel projectId={CASE.project_id} />);

    await waitFor(() => {
      expect(screen.getByTestId("stale-badge-TC-001")).toBeInTheDocument();
      expect(screen.getByText("duplicate_candidate")).toBeInTheDocument();
    });

    const reviewerInput = screen.getByLabelText("Human reviewer");
    await user.clear(reviewerInput);
    await user.type(reviewerInput, "agent:planner");
    await user.click(screen.getByRole("button", { name: "Approve TC-001" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/agent:/i);
    expect(approveSpy).not.toHaveBeenCalled();

    await user.clear(reviewerInput);
    await user.type(reviewerInput, "operator");
    await user.click(screen.getByRole("button", { name: "Approve TC-001" }));

    await waitFor(() => {
      expect(approveSpy).toHaveBeenCalledWith(CASE.project_id, {
        test_case_ids: [CASE.id],
        decision: "approved",
        reviewer: "operator",
        comment: null,
      });
    });
  });
});

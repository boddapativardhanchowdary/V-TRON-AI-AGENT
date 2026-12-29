import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { vtronApi, type BugDetailResponse, type BugReportResponse } from "../api/client";
import { BugsPanel } from "./BugsPanel";

const BASE = {
  project_id: "11111111-1111-4111-8111-111111111111",
  project_name: "Demo App",
  module_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
  module_name: "Checkout",
  description: "Button throws 500",
  preconditions: "Cart non-empty",
  steps_to_reproduce: ["Open cart", "Click Pay"],
  expected_result: "Order created",
  actual_result: "HTTP 500",
  severity: "Critical" as const,
  priority: "P1" as const,
  environment_snapshot: { env: "qa" },
  browser_info: { browser: "chromium" },
  screenshot_artifact_ids: [],
  execution_log_artifact_id: null,
  execution_logs_excerpt: "500 Internal Server Error",
  failure_class: "actual_defect" as const,
  source_run_id: "rrrrrrrr-rrrr-4rrr-8rrr-rrrrrrrrrrrr",
  repro_run_id: null,
  retest_run_id: null,
  linked_test_case_id: null,
  dedup_fingerprint: "fp",
  created_at: "2026-12-29T10:00:00Z",
  updated_at: "2026-12-29T10:00:00Z",
};

const CONFIRMED_BUG: BugReportResponse = {
  ...BASE,
  id: "bug-1",
  bug_code: "BUG-0001",
  title: "Confirmed checkout crash",
  reproducibility_status: "reproduced_consistent",
  bug_status: "confirmed",
};

const SUSPECTED_BUG: BugReportResponse = {
  ...BASE,
  id: "bug-2",
  bug_code: "BUG-0002",
  title: "Suspected intermittent timeout",
  reproducibility_status: "pending_repro",
  bug_status: "suspected",
};

describe("BugsPanel triage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("separates confirmed vs suspected tabs and warns when confirming without consistent repro", async () => {
    vi.spyOn(vtronApi, "listBugs").mockResolvedValue([CONFIRMED_BUG, SUSPECTED_BUG]);
    vi.spyOn(vtronApi, "listExecutions").mockResolvedValue([]);
    vi.spyOn(vtronApi, "getBugDetail").mockResolvedValue({
      ...SUSPECTED_BUG,
      status_history: [],
    } satisfies BugDetailResponse);

    const user = userEvent.setup();
    render(<BugsPanel projectId={BASE.project_id} />);

    // Default tab is Confirmed Defects
    await waitFor(() => {
      expect(screen.getByText("Confirmed checkout crash")).toBeInTheDocument();
      expect(screen.queryByText("Suspected intermittent timeout")).not.toBeInTheDocument();
    });

    // Switch to Suspected Issues
    await user.click(screen.getByRole("tab", { name: /Suspected Issues/i }));
    expect(screen.getByText("Suspected intermittent timeout")).toBeInTheDocument();
    expect(screen.queryByText("Confirmed checkout crash")).not.toBeInTheDocument();

    // Open 17-field drawer and select confirmed -> displays warning
    await user.click(screen.getByText("Suspected intermittent timeout"));
    await waitFor(() => {
      expect(screen.getByRole("dialog", { name: "Bug BUG-0002" })).toBeInTheDocument();
    });

    await user.selectOptions(screen.getByLabelText("New bug status"), "confirmed");
    expect(screen.getByRole("alert")).toHaveTextContent(/not reproduced_consistent/i);
  });
});

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { vtronApi, type ProjectSummaryResponse } from "../api/client";
import { CompareProjectsPage } from "./CompareProjectsPage";

const PROJECTS: ProjectSummaryResponse[] = [
  {
    id: "p1",
    slug: "alpha",
    name: "Alpha App",
    description: null,
    status: "active",
    default_browser: "chromium",
    max_run_cost_usd: 2,
    primary_env_type: "qa",
    primary_base_url: "http://127.0.0.1:3001",
    connection_status: "connected",
    last_checked_at: null,
    credentials_count: 0,
    injection_suspect: false,
    created_at: "2026-12-29T10:00:00Z",
    updated_at: "2026-12-29T10:00:00Z",
  },
  {
    id: "p2",
    slug: "beta",
    name: "Beta App",
    description: null,
    status: "active",
    default_browser: "chromium",
    max_run_cost_usd: 2,
    primary_env_type: "staging",
    primary_base_url: "http://127.0.0.1:3002",
    connection_status: "connected",
    last_checked_at: null,
    credentials_count: 1,
    injection_suspect: false,
    created_at: "2026-12-29T10:00:00Z",
    updated_at: "2026-12-29T10:00:00Z",
  },
];

describe("CompareProjectsPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("compares selected projects side by side", async () => {
    const compareSpy = vi.spyOn(vtronApi, "compareProjects").mockResolvedValue({
      projects: [
        {
          project_id: "p1",
          project_name: "Alpha App",
          env_type: "qa",
          total_cases: 10,
          passed_cases: 9,
          failed_cases: 1,
          blocked_cases: 0,
          pass_rate_pct: 90,
          total_bugs: 1,
          confirmed_bugs: 1,
          critical_bugs: 0,
          module_coverage_pct: 85,
          flaky_cases_count: 0,
          llm_cost_usd: 0.05,
        },
        {
          project_id: "p2",
          project_name: "Beta App",
          env_type: "staging",
          total_cases: 12,
          passed_cases: 8,
          failed_cases: 3,
          blocked_cases: 1,
          pass_rate_pct: 66.7,
          total_bugs: 3,
          confirmed_bugs: 2,
          critical_bugs: 1,
          module_coverage_pct: 70,
          flaky_cases_count: 1,
          llm_cost_usd: 0.12,
        },
      ],
    });

    const user = userEvent.setup();
    render(<CompareProjectsPage projects={PROJECTS} onOpenProject={vi.fn()} />);

    await user.click(screen.getByRole("button", { name: /Compare Selected \(2\)/i }));

    await waitFor(() => {
      expect(compareSpy).toHaveBeenCalledWith(["p1", "p2"]);
      expect(screen.getByText("90.0%")).toBeInTheDocument();
      expect(screen.getAllByText("66.7%").length).toBeGreaterThanOrEqual(2);
    });
  });
});

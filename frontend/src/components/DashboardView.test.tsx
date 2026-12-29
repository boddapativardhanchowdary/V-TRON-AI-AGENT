import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { DashboardSummaryResponse } from "../api/client";
import { DashboardView } from "./DashboardView";

const SUMMARY: DashboardSummaryResponse = {
  total_projects: 5,
  active_projects: 4,
  connected_projects: 3,
  auth_required_projects: 1,
  failed_projects: 1,
  prod_environments: 1,
  injection_flagged_projects: 1,
  audit_events_count: 142,
  audit_chain_valid: true,
  llm_mode: "gemini_live",
  llm_cost_today_usd: 0.1234,
  daily_cost_cap_usd: 5.0,
  completed_sessions: 9,
  active_runs: 2,
  total_test_cases: 40,
  passed_test_cases: 28,
  failed_test_cases: 6,
  blocked_test_cases: 2,
  total_bugs: 7,
  critical_bugs: 2,
  testing_coverage_pct: 90.0,
  daily_llm_spend_usd: 0.25,
  daily_llm_cap_usd: 5.0,
  pending_approvals_count: 3,
  projects: [
    {
      id: "11111111-1111-4111-8111-111111111111",
      slug: "acme",
      name: "Acme Portal",
      description: "Main customer app",
      status: "active",
      default_browser: "chromium",
      max_run_cost_usd: 2.0,
      primary_env_type: "prod",
      primary_base_url: "https://acme.example.com",
      connection_status: "connected",
      last_checked_at: null,
      credentials_count: 1,
      injection_suspect: false,
      created_at: "2026-12-29T10:00:00Z",
      updated_at: "2026-12-29T10:00:00Z",
    },
  ],
};

describe("DashboardView 14 KPIs", () => {
  it("renders all 14 live KPI metrics and quick actions", async () => {
    const user = userEvent.setup();
    const onCompare = vi.fn();
    const onCreate = vi.fn();
    const onSelect = vi.fn();

    render(
      <DashboardView
        summary={SUMMARY}
        onRefresh={vi.fn()}
        onCreateProject={onCreate}
        onCompareProjects={onCompare}
        onSelectProject={onSelect}
      />
    );

    expect(screen.getByTestId("kpi-total-projects")).toHaveTextContent("5");
    expect(screen.getByTestId("kpi-active-projects")).toHaveTextContent("4");
    expect(screen.getByTestId("kpi-completed-sessions")).toHaveTextContent("9");
    expect(screen.getByTestId("kpi-active-runs")).toHaveTextContent("2");
    expect(screen.getByTestId("kpi-total-cases")).toHaveTextContent("40");
    expect(screen.getByTestId("kpi-passed-cases")).toHaveTextContent("28");
    expect(screen.getByTestId("kpi-failed-cases")).toHaveTextContent("6");
    expect(screen.getByTestId("kpi-blocked-cases")).toHaveTextContent("2");
    expect(screen.getByTestId("kpi-total-bugs")).toHaveTextContent("7");
    expect(screen.getByTestId("kpi-critical-bugs")).toHaveTextContent("2");
    expect(screen.getByTestId("kpi-testing-coverage")).toHaveTextContent("90.0%");
    expect(screen.getByTestId("kpi-llm-spend")).toHaveTextContent("$0.2500");
    expect(screen.getByTestId("kpi-pending-approvals")).toHaveTextContent("3");
    expect(screen.getByTestId("kpi-audit-events")).toHaveTextContent("142");

    await user.click(screen.getByRole("button", { name: "Compare" }));
    expect(onCompare).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "New Project" }));
    expect(onCreate).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Open" }));
    expect(onSelect).toHaveBeenCalledWith(SUMMARY.projects[0]);
  });
});

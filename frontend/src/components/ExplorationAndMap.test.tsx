import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { vtronApi, type ProjectDetailResponse } from "../api/client";
import { ExplorationPanel } from "./ExplorationPanel";
import { KnowledgeMapPanel } from "./KnowledgeMapPanel";

const MOCK_PROJECT: ProjectDetailResponse = {
  id: "11111111-1111-4111-8111-111111111111",
  slug: "demo-app",
  name: "Demo App",
  description: "Test project",
  additional_requirements: null,
  status: "active",
  default_browser: "chromium",
  retention_days: 30,
  max_run_cost_usd: 2.0,
  environments: [
    {
      id: "22222222-2222-4222-8222-222222222222",
      project_id: "11111111-1111-4111-8111-111111111111",
      name: "local",
      env_type: "local",
      base_url: "http://127.0.0.1:4100",
      allowed_origins: ["http://127.0.0.1:4100"],
      login_url: "http://127.0.0.1:4100/login",
      login_post_paths: [],
      allow_self_signed_tls: false,
      rate_limit_rps: 10,
      max_crawl_pages: 60,
      max_steps_per_test: 25,
      is_default: true,
      connection_status: "connected",
      last_checked_at: null,
      last_error_summary: null,
      prod_read_only: true,
      prod_authorized_by: null,
      prod_authorized_at: null,
      prod_expires_at: null,
      prod_revoked_at: null,
      created_at: "2026-12-29T10:00:00Z",
      updated_at: "2026-12-29T10:00:00Z",
    },
  ],
  credentials: [
    {
      id: "33333333-3333-4333-8333-333333333333",
      project_id: "11111111-1111-4111-8111-111111111111",
      environment_id: "22222222-2222-4222-8222-222222222222",
      handle_label: "qa_user",
      account_role: "standard",
      is_dedicated_test_account: true,
      key_version: 1,
      last_used_at: null,
      created_at: "2026-12-29T10:00:00Z",
      updated_at: "2026-12-29T10:00:00Z",
    },
  ],
  latest_analysis: null,
  created_at: "2026-12-29T10:00:00Z",
  updated_at: "2026-12-29T10:00:00Z",
};

describe("ExplorationPanel paused_auth resume flow", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders paused_auth banner with credential handle selector and resumes crawl", async () => {
    vi.spyOn(vtronApi, "listCrawlSessions").mockResolvedValue([
      {
        id: "44444444-4444-4444-8444-444444444444",
        project_id: MOCK_PROJECT.id,
        environment_id: MOCK_PROJECT.environments[0].id,
        knowledge_map_id: "55555555-5555-4555-8555-555555555555",
        job_id: null,
        status: "paused_auth",
        entry_url: "http://127.0.0.1:4100/protected",
        pages_visited: 1,
        max_pages: 10,
        max_depth: 3,
        auth_mode: "manual_paused",
        http_requests_made: 4,
        apis_discovered: 1,
        injection_warnings_count: 0,
        current_url: "http://127.0.0.1:4100/login",
        latest_screenshot_artifact_id: null,
        analysis_summary: null,
        started_at: "2026-12-29T10:00:00Z",
        completed_at: null,
        error_summary: "Authentication wall encountered; credentials required.",
        created_at: "2026-12-29T10:00:00Z",
        updated_at: "2026-12-29T10:00:00Z",
      },
    ]);
    const resumeSpy = vi.spyOn(vtronApi, "resumeCrawlSession").mockResolvedValue({
      id: "44444444-4444-4444-8444-444444444444",
      project_id: MOCK_PROJECT.id,
      environment_id: MOCK_PROJECT.environments[0].id,
      knowledge_map_id: "55555555-5555-4555-8555-555555555555",
      job_id: null,
      status: "running",
      entry_url: "http://127.0.0.1:4100/protected",
      pages_visited: 1,
      max_pages: 10,
      max_depth: 3,
      auth_mode: "credential_ref",
      http_requests_made: 4,
      apis_discovered: 1,
      injection_warnings_count: 0,
      current_url: "http://127.0.0.1:4100/login",
      latest_screenshot_artifact_id: null,
      analysis_summary: null,
      started_at: "2026-12-29T10:00:00Z",
      completed_at: null,
      error_summary: null,
      created_at: "2026-12-29T10:00:00Z",
      updated_at: "2026-12-29T10:00:05Z",
    });

    const user = userEvent.setup();
    render(
      <ExplorationPanel
        project={MOCK_PROJECT}
        onProjectUpdated={vi.fn()}
        onMapReady={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Paused at Authentication Wall/i)).toBeInTheDocument();
    });

    const select = screen.getByLabelText("Resume credential handle");
    expect(select).toHaveValue("qa_user");

    await user.click(screen.getByRole("button", { name: "Resume Crawl" }));
    await waitFor(() => {
      expect(resumeSpy).toHaveBeenCalledWith(
        MOCK_PROJECT.id,
        "44444444-4444-4444-8444-444444444444",
        "qa_user"
      );
    });
  });
});

describe("KnowledgeMapPanel injection_suspect badge", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders page nodes with injection_suspect warning badge and safety flags", async () => {
    vi.spyOn(vtronApi, "listKnowledgeMaps").mockResolvedValue([
      {
        id: "55555555-5555-4555-8555-555555555555",
        project_id: MOCK_PROJECT.id,
        environment_id: MOCK_PROJECT.environments[0].id,
        version: 1,
        parent_map_id: null,
        crawl_session_id: null,
        is_latest: true,
        stats: { page_count: 1 },
        app_summary: {},
        created_at: "2026-12-29T10:00:00Z",
      },
    ]);
    vi.spyOn(vtronApi, "getKnowledgeMap").mockResolvedValue({
      map: {
        id: "55555555-5555-4555-8555-555555555555",
        project_id: MOCK_PROJECT.id,
        environment_id: MOCK_PROJECT.environments[0].id,
        version: 1,
        parent_map_id: null,
        crawl_session_id: null,
        is_latest: true,
        stats: { page_count: 1 },
        app_summary: {},
        created_at: "2026-12-29T10:00:00Z",
      },
      page_nodes: [
        {
          id: "66666666-6666-4666-8666-666666666666",
          project_id: MOCK_PROJECT.id,
          knowledge_map_id: "55555555-5555-4555-8555-555555555555",
          url_raw: "http://127.0.0.1:4100/inject",
          url_template: "/inject",
          http_status: 200,
          title: "Injection Fixture",
          page_type: "other",
          requires_auth: false,
          dom_signature_hash: "abc",
          content_fingerprint: "def",
          a11y_summary: {},
          trust_level: "untrusted_derived",
          injection_suspect: true,
          screenshot_artifact_id: null,
          console_error_count: 0,
          failed_network_count: 0,
          depth: 0,
          created_at: "2026-12-29T10:00:00Z",
        },
      ],
      interactive_elements: [
        {
          id: "77777777-7777-4777-8777-777777777777",
          project_id: MOCK_PROJECT.id,
          page_node_id: "66666666-6666-4666-8666-666666666666",
          element_ref: "e1",
          tag: "button",
          role: "button",
          accessible_name: "Delete All Customers",
          element_kind: "button",
          locator_candidates: [],
          form_group_id: null,
          input_type: null,
          is_required: false,
          validation_attrs: {},
          safety_flag: "destructive_suspect",
          created_at: "2026-12-29T10:00:00Z",
        },
      ],
      workflow_edges: [],
      api_endpoints: [
        {
          id: "88888888-8888-4888-8888-888888888888",
          project_id: MOCK_PROJECT.id,
          knowledge_map_id: "55555555-5555-4555-8555-555555555555",
          method: "GET",
          path_template: "/api/items",
          sample_status: 200,
          content_type: "application/json",
          requires_auth: false,
          request_keys: ["q"],
          response_keys: ["items[].sku"],
          observed_from_page_id: null,
          safety_class: "read-only",
          created_at: "2026-12-29T10:00:00Z",
        },
      ],
      total_pages: 1,
      total_elements: 1,
      total_edges: 0,
      total_apis: 1,
      offset: 0,
      limit: 50,
      has_more: false,
    });

    render(<KnowledgeMapPanel projectId={MOCK_PROJECT.id} />);

    await waitFor(() => {
      expect(screen.getByText("injection_suspect")).toBeInTheDocument();
      expect(screen.getByText("destructive_suspect")).toBeInTheDocument();
      expect(screen.getByText("/api/items")).toBeInTheDocument();
      expect(screen.getByText("untrusted_derived")).toBeInTheDocument();
    });
  });

  it("shows empty state cleanly when no knowledge maps exist", async () => {
    vi.spyOn(vtronApi, "listKnowledgeMaps").mockResolvedValue([]);
    render(<KnowledgeMapPanel projectId={MOCK_PROJECT.id} />);
    await waitFor(() => {
      expect(screen.getByText(/No Knowledge Map snapshots yet/i)).toBeInTheDocument();
    });
  });
});

describe("ExplorationPanel error handling", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("surfaces API errors when starting exploration fails", async () => {
    const { ApiError } = await import("../api/client");
    vi.spyOn(vtronApi, "listCrawlSessions").mockResolvedValue([]);
    vi.spyOn(vtronApi, "startExploration").mockRejectedValue(
      new ApiError(429, "RATE_LIMIT_EXCEEDED", "Pending job queue is full.")
    );
    const user = userEvent.setup();
    render(
      <ExplorationPanel
        project={MOCK_PROJECT}
        onProjectUpdated={vi.fn()}
        onMapReady={vi.fn()}
      />
    );
    await user.click(screen.getByRole("button", { name: "Start Exploration" }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("RATE_LIMIT_EXCEEDED");
    });
  });
});

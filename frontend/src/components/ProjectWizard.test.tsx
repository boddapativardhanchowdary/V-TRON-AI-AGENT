import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ProjectWizard } from "./ProjectWizard";

describe("ProjectWizard", () => {
  it("shows allow_self_signed_tls only for local/dev and gates prod with typed auth panel", async () => {
    const user = userEvent.setup();
    render(<ProjectWizard onCancel={vi.fn()} onCreated={vi.fn()} />);

    // Local env: self-signed TLS toggle is visible
    expect(screen.getByLabelText(/Allow self-signed TLS certificate/i)).toBeInTheDocument();
    expect(screen.queryByTestId("prod-auth-panel")).not.toBeInTheDocument();

    // Switch to dev: still visible
    const envSelect = screen.getByLabelText(/Environment/i);
    await user.selectOptions(envSelect, "dev");
    expect(screen.getByLabelText(/Allow self-signed TLS certificate/i)).toBeInTheDocument();

    // Switch to qa: self-signed TLS disappears
    await user.selectOptions(envSelect, "qa");
    expect(screen.queryByLabelText(/Allow self-signed TLS certificate/i)).not.toBeInTheDocument();
    expect(screen.queryByTestId("prod-auth-panel")).not.toBeInTheDocument();

    // Switch to prod: mandatory typed auth panel appears, self-signed TLS hidden
    await user.selectOptions(envSelect, "prod");
    expect(screen.getByTestId("prod-auth-panel")).toBeInTheDocument();
    expect(screen.queryByLabelText(/Allow self-signed TLS certificate/i)).not.toBeInTheDocument();

    // Submitting prod without authorization statement fails client validation
    await user.type(screen.getByLabelText(/Project Name/i), "Prod App");
    await user.type(screen.getByLabelText(/Application URL/i), "https://app.example.com");
    await user.click(screen.getByRole("button", { name: /Register Project/i }));
    expect(
      await screen.findByText(/Production environments require Authorized By/i)
    ).toBeInTheDocument();
  });

  it("validates required Project Name and Application URL fields", async () => {
    const user = userEvent.setup();
    render(<ProjectWizard onCancel={vi.fn()} onCreated={vi.fn()} />);

    await user.click(screen.getByRole("button", { name: /Register Project/i }));
    expect(
      await screen.findByText(/Project Name and Application URL are required/i)
    ).toBeInTheDocument();
  });

  it("submits explicit UTC Z timestamp for prod authorization expiry", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          id: "00000000-0000-4000-8000-000000000001",
          slug: "prod-app",
          name: "Prod App",
          description: null,
          additional_requirements: null,
          status: "active",
          default_browser: "chromium",
          retention_days: 30,
          max_run_cost_usd: 2.0,
          environments: [],
          credentials: [],
          latest_analysis: null,
          created_at: "2026-12-29T00:00:00.000Z",
          updated_at: "2026-12-29T00:00:00.000Z",
        }),
        { status: 201, headers: { "Content-Type": "application/json" } }
      )
    );
    vi.stubGlobal("fetch", fetchMock);
    const onCreated = vi.fn();

    render(<ProjectWizard onCancel={vi.fn()} onCreated={onCreated} />);
    await user.selectOptions(screen.getByLabelText(/Environment/i), "prod");
    await user.type(screen.getByLabelText(/Project Name/i), "Prod App");
    await user.type(screen.getByLabelText(/Application URL/i), "https://app.example.com");
    await user.type(screen.getByLabelText(/Authorized By/i), "Lead SDET");
    await user.type(
      screen.getByLabelText(/Typed Authorization Statement/i),
      "Authorized read-only production intake check."
    );
    await user.click(screen.getByRole("button", { name: /Register Project/i }));

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const body = JSON.parse(String((fetchMock.mock.calls[0]?.[1] as RequestInit).body));
    expect(body.prod_authorization.expires_at).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:00\.000Z$/);
    expect(body.allow_self_signed_tls).toBe(false);
    vi.unstubAllGlobals();
  });

  it("defaults AI intake analysis off in mock_replay mode and runs browser-only probe", async () => {
    const user = userEvent.setup();
    const project = {
      id: "00000000-0000-4000-8000-000000000002",
      slug: "demo-local",
      name: "Demo Local",
      description: null,
      additional_requirements: null,
      status: "active",
      default_browser: "chromium",
      retention_days: 30,
      max_run_cost_usd: 2.0,
      environments: [],
      credentials: [],
      latest_analysis: null,
      created_at: "2026-12-29T00:00:00.000Z",
      updated_at: "2026-12-29T00:00:00.000Z",
    };
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify(project), {
          status: 201,
          headers: { "Content-Type": "application/json" },
        })
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ connection_status: "connected" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify(project), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      );
    vi.stubGlobal("fetch", fetchMock);
    const onCreated = vi.fn();

    render(<ProjectWizard llmMode="mock_replay" onCancel={vi.fn()} onCreated={onCreated} />);
    expect(screen.getByText(/mock_replay/i)).toBeInTheDocument();
    await user.type(screen.getByLabelText(/Project Name/i), "Demo Local");
    await user.type(screen.getByLabelText(/Application URL/i), "http://127.0.0.1:8081");
    await user.click(screen.getByRole("button", { name: /Register Project/i }));

    expect(fetchMock).toHaveBeenCalledTimes(3);
    const createBody = JSON.parse(String((fetchMock.mock.calls[0]?.[1] as RequestInit).body));
    const probeBody = JSON.parse(String((fetchMock.mock.calls[1]?.[1] as RequestInit).body));
    expect(createBody.auto_probe).toBe(false);
    expect(String(fetchMock.mock.calls[1]?.[0])).toContain("/probe");
    expect(probeBody.run_browser_probe).toBe(true);
    expect(probeBody.run_ai_analysis).toBe(false);
    expect(onCreated).toHaveBeenCalledTimes(1);
    vi.unstubAllGlobals();
  });
});

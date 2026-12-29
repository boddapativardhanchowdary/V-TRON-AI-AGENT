import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { vtronApi } from "../api/client";
import { SettingsAuditPage } from "./SettingsAuditPage";

describe("SettingsAuditPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("verifies hash chain, exports anchor JSON, and creates SQLite backup", async () => {
    vi.spyOn(vtronApi, "listAuditEvents").mockResolvedValue([
      {
        seq: 1,
        id: "ev-1",
        project_id: null,
        actor: "operator",
        event_type: "session.created",
        target_ref: null,
        decision: "allow",
        metadata_redacted_json: "{}",
        created_at: "2026-12-29T10:00:00Z",
        prev_hash: "0000",
        event_hash: "abcd1234",
      },
    ]);
    vi.spyOn(vtronApi, "verifyAudit").mockResolvedValue({
      valid: true,
      total_events: 1,
      checked_events: 1,
      first_bad_seq: null,
      reason: null,
      tip_hash: "abcd1234",
    });
    vi.spyOn(vtronApi, "exportAuditAnchor").mockResolvedValue({
      tip_seq: 1,
      tip_hash: "abcd1234",
      total_events: 1,
      exported_at: "2026-12-29T12:00:00Z",
    });
    vi.spyOn(vtronApi, "createBackup").mockResolvedValue({
      filename: "vtron-backup-2026.db",
      byte_size: 4096,
      sha256_hash: "deadbeef",
      created_at: "2026-12-29T12:01:00Z",
    });

    const user = userEvent.setup();
    render(
      <SettingsAuditPage
        projects={[]}
        killSwitchEngaged={false}
        onKillSwitchChanged={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText("session.created")).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: "Verify Hash Chain" }));
    expect(await screen.findByTestId("audit-verify-result")).toHaveTextContent(
      "Audit Chain Verified Valid"
    );

    await user.click(screen.getByRole("button", { name: "Export Anchor" }));
    expect(await screen.findByTestId("audit-anchor-json")).toHaveTextContent("abcd1234");

    await user.click(screen.getByRole("button", { name: "Create Online Backup" }));
    expect(await screen.findByText("vtron-backup-2026.db")).toBeInTheDocument();
  });
});

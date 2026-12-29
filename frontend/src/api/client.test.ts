import { afterEach, describe, expect, it, vi } from "vitest";
import { getCsrfToken, setCsrfToken, vtronApi } from "./client";

describe("vtronApi CSRF reload flow", () => {
  afterEach(() => {
    setCsrfToken(null);
    vi.restoreAllMocks();
  });

  it("restores CSRF token from /api/auth/me and attaches X-Vtron-CSRF on mutations", async () => {
    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/auth/me") {
        return new Response(
          JSON.stringify({ authenticated: true, csrf_token: "csrf-reload-123" }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      return new Response(
        JSON.stringify({
          engaged: true,
          cancelled_jobs: 0,
          terminated_browsers: 0,
          timestamp: "2026-12-29T00:00:00.000Z",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    await vtronApi.getSessionMe();
    expect(getCsrfToken()).toBe("csrf-reload-123");

    await vtronApi.engageKillSwitch();
    const callInit = fetchMock.mock.calls[1]?.[1] as RequestInit;
    const headers = callInit.headers as Headers;
    expect(headers.get("X-Vtron-CSRF")).toBe("csrf-reload-123");
    expect(callInit.credentials).toBe("include");
  });
});

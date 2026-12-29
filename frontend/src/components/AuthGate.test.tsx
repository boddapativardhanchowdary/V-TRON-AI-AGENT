import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AuthGate } from "./AuthGate";

describe("AuthGate", () => {
  it("validates non-empty admin token before submitting", async () => {
    const user = userEvent.setup();
    render(<AuthGate onAuthenticated={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: /Sign In/i }));
    expect(await screen.findByText(/Enter your VTRON_ADMIN_TOKEN value/i)).toBeInTheDocument();
  });
});

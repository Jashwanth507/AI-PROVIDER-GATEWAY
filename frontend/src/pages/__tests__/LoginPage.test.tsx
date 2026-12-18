import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "@/api/errors";
import { LoginPage } from "@/pages/LoginPage";

import { makeAuth, renderAt } from "./auth-test-utils";

const readiness = {
  state: "ready" as string,
  ensureReady: vi.fn(),
  retry: vi.fn(),
};
vi.mock("@/hooks/use-backend-readiness", () => ({
  useBackendReadiness: () => readiness,
}));
vi.mock("@/theme/theme-context", () => ({
  useTheme: () => ({ resolved: "dark", setTheme: vi.fn() }),
}));

beforeEach(() => {
  readiness.state = "ready";
  readiness.ensureReady.mockReset().mockResolvedValue("ready");
});

async function submit() {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Email"), "ada@example.com");
  await user.type(screen.getByLabelText("Password"), "whatever1");
  await user.click(screen.getByRole("button", { name: /sign in|waiting/i }));
}

describe("LoginPage", () => {
  it("waits for readiness, then signs in", async () => {
    const auth = makeAuth();
    renderAt("/login", <LoginPage />, auth);
    await submit();
    await waitFor(() => expect(auth.login).toHaveBeenCalledWith("ada@example.com", "whatever1"));
    expect(readiness.ensureReady).toHaveBeenCalled();
  });

  it("does not call login when the backend is unreachable", async () => {
    readiness.ensureReady.mockResolvedValue("timeout");
    const auth = makeAuth();
    renderAt("/login", <LoginPage />, auth);
    await submit();
    expect(await screen.findByTestId("login-error")).toHaveTextContent(/not reachable/i);
    expect(auth.login).not.toHaveBeenCalled();
  });

  it("explains invalid credentials instead of 'session expired'", async () => {
    const auth = makeAuth({ login: vi.fn().mockRejectedValue(new ApiError("bad", { status: 401 })) });
    renderAt("/login", <LoginPage />, auth);
    await submit();
    expect(await screen.findByTestId("login-error")).toHaveTextContent("Incorrect email or password.");
  });

  it("distinguishes a timeout from a network failure", async () => {
    const auth = makeAuth({
      login: vi.fn().mockRejectedValue(new ApiError("t", { status: 0, code: "timeout" })),
    });
    renderAt("/login", <LoginPage />, auth);
    await submit();
    expect(await screen.findByTestId("login-error")).toHaveTextContent(/took too long/i);
  });

  it("shows the waking state banner", () => {
    readiness.state = "waking";
    renderAt("/login", <LoginPage />, makeAuth());
    expect(screen.getByTestId("connection-status")).toHaveTextContent(/waking up the server/i);
  });

  it("offers a retry when the connection timed out", async () => {
    readiness.state = "timeout";
    renderAt("/login", <LoginPage />, makeAuth());
    await userEvent.setup().click(screen.getByRole("button", { name: /retry/i }));
    expect(readiness.retry).toHaveBeenCalled();
  });

  it("has no mojibake in visible copy", () => {
    const { container } = renderAt("/login", <LoginPage />, makeAuth());
    expect(container.textContent).not.toContain("??");
    expect(screen.getByLabelText("Password").getAttribute("placeholder")).not.toContain("?");
  });
});

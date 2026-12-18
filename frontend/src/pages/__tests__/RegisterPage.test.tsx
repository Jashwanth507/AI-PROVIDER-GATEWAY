import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "@/api/errors";
import { RegisterPage } from "@/pages/RegisterPage";

import { deferred, makeAuth, renderAt } from "./auth-test-utils";

const apiRequest = vi.fn();
vi.mock("@/api/client", () => ({
  apiRequest: (...args: unknown[]) => apiRequest(...args),
}));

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

const PASSWORD = "Sup3rSecretPw";

async function fillForm() {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Name"), "Ada");
  await user.type(screen.getByLabelText("Email"), "ada@example.com");
  await user.type(screen.getByLabelText("Password"), PASSWORD);
  await user.type(screen.getByLabelText("Confirm password"), PASSWORD);
  return user;
}

const submitButton = () => screen.getByRole("button", { name: /create account|creating|waiting/i });
const registerCalls = () => apiRequest.mock.calls.filter(([path]) => path === "/auth/register");

beforeEach(() => {
  apiRequest.mockReset();
  readiness.state = "ready";
  readiness.ensureReady.mockReset().mockResolvedValue("ready");
  readiness.retry.mockReset();
});

describe("RegisterPage", () => {
  it("waits for the backend, registers once with a timeout, then signs in", async () => {
    const auth = makeAuth();
    apiRequest.mockResolvedValue({ id: "u1" });
    renderAt("/register", <RegisterPage />, auth);
    const user = await fillForm();

    await user.click(submitButton());

    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/onboarding"));
    expect(readiness.ensureReady).toHaveBeenCalledTimes(1);
    expect(registerCalls()).toHaveLength(1);
    const [, options] = registerCalls()[0] as [string, { body: Record<string, string>; timeoutMs: number }];
    expect(options.timeoutMs).toBeGreaterThan(0);
    expect(options.body).toMatchObject({ name: "Ada", email: "ada@example.com", password: PASSWORD });
    expect(auth.login).toHaveBeenCalledWith("ada@example.com", PASSWORD);
  });

  it("sends only one POST on a rapid double submit", async () => {
    const pending = deferred<unknown>();
    apiRequest.mockReturnValue(pending.promise);
    renderAt("/register", <RegisterPage />, makeAuth());
    await fillForm();

    const form = submitButton().closest("form")!;
    fireEvent.submit(form);
    fireEvent.submit(form);
    fireEvent.submit(form);

    await waitFor(() => expect(registerCalls()).toHaveLength(1));
    expect(submitButton()).toBeDisabled();
    pending.resolve({ id: "u1" });
    await waitFor(() => expect(screen.getByTestId("location")).toBeInTheDocument());
    expect(registerCalls()).toHaveLength(1);
  });

  it("does not POST when the backend never becomes ready, and keeps the form data", async () => {
    readiness.ensureReady.mockResolvedValue("timeout");
    renderAt("/register", <RegisterPage />, makeAuth());
    const user = await fillForm();

    await user.click(submitButton());

    expect(await screen.findByTestId("register-error")).toHaveTextContent(/not created/i);
    expect(registerCalls()).toHaveLength(0);
    expect(screen.getByLabelText("Email")).toHaveValue("ada@example.com");
    expect(screen.getByLabelText("Password")).toHaveValue(PASSWORD);
    expect(submitButton()).toBeEnabled();
  });

  it("never resubmits after an ambiguous network failure", async () => {
    apiRequest.mockRejectedValue(new ApiError("Network error", { status: 0, code: "network_error" }));
    const auth = makeAuth();
    renderAt("/register", <RegisterPage />, auth);
    const user = await fillForm();

    await user.click(submitButton());

    expect(await screen.findByTestId("register-ambiguous")).toHaveTextContent(
      /could not confirm whether your account was created/i,
    );
    expect(submitButton()).toBeDisabled();
    fireEvent.submit(submitButton().closest("form")!);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(registerCalls()).toHaveLength(1);
    expect(auth.login).not.toHaveBeenCalled();
    expect(screen.getByRole("link", { name: /go to sign in/i })).toHaveAttribute("href", "/login");
  });

  it("treats a timeout as ambiguous too", async () => {
    apiRequest.mockRejectedValue(new ApiError("timeout", { status: 0, code: "timeout" }));
    renderAt("/register", <RegisterPage />, makeAuth());
    const user = await fillForm();
    await user.click(submitButton());
    expect(await screen.findByTestId("register-ambiguous")).toBeInTheDocument();
    expect(registerCalls()).toHaveLength(1);
  });

  it("check-account signs in when the account was in fact created", async () => {
    apiRequest.mockRejectedValue(new ApiError("timeout", { status: 0, code: "timeout" }));
    const auth = makeAuth();
    renderAt("/register", <RegisterPage />, auth);
    const user = await fillForm();
    await user.click(submitButton());
    await screen.findByTestId("register-ambiguous");

    await user.click(screen.getByRole("button", { name: /check if my account exists/i }));

    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/onboarding"));
    expect(auth.login).toHaveBeenCalledWith("ada@example.com", PASSWORD);
    expect(registerCalls()).toHaveLength(1);
  });

  it("check-account re-enables submit when no account exists (401)", async () => {
    apiRequest.mockRejectedValue(new ApiError("timeout", { status: 0, code: "timeout" }));
    const auth = makeAuth({
      login: vi.fn().mockRejectedValue(new ApiError("Invalid credentials", { status: 401 })),
    });
    renderAt("/register", <RegisterPage />, auth);
    const user = await fillForm();
    await user.click(submitButton());
    await screen.findByTestId("register-ambiguous");

    await user.click(screen.getByRole("button", { name: /check if my account exists/i }));

    await waitFor(() => expect(screen.queryByTestId("register-ambiguous")).not.toBeInTheDocument());
    expect(submitButton()).toBeEnabled();
    expect(registerCalls()).toHaveLength(1);
  });

  it("shows a duplicate email on the email field", async () => {
    apiRequest.mockRejectedValue(
      new ApiError("An account with this email already exists", { status: 409 }),
    );
    renderAt("/register", <RegisterPage />, makeAuth());
    const user = await fillForm();
    await user.click(submitButton());
    expect(await screen.findByText(/already exists\. sign in instead/i)).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveAttribute("aria-invalid", "true");
  });

  it("maps a server validation error to the named field", async () => {
    apiRequest.mockRejectedValue(
      new ApiError("Password must contain a digit", { status: 422, param: "password" }),
    );
    renderAt("/register", <RegisterPage />, makeAuth());
    const user = await fillForm();
    await user.click(submitButton());
    expect(await screen.findByText("Password must contain a digit")).toBeInTheDocument();
  });

  it("shows rate limiting as a form error", async () => {
    apiRequest.mockRejectedValue(new ApiError("slow down", { status: 429, retryAfterSeconds: 12 }));
    renderAt("/register", <RegisterPage />, makeAuth());
    const user = await fillForm();
    await user.click(submitButton());
    expect(await screen.findByTestId("register-error")).toHaveTextContent(/retry in 12s/i);
  });

  it("sends the user to sign in if the account was created but auto sign-in failed", async () => {
    apiRequest.mockResolvedValue({ id: "u1" });
    const auth = makeAuth({ login: vi.fn().mockRejectedValue(new ApiError("x", { status: 0 })) });
    renderAt("/register", <RegisterPage />, auth);
    const user = await fillForm();
    await user.click(submitButton());
    const location = await screen.findByTestId("location");
    expect(location).toHaveTextContent("/login");
    expect(location.dataset.state).toContain("Account created");
  });

  it("accepts an 8-character password, matching the backend minimum", async () => {
    apiRequest.mockResolvedValue({ id: "u1" });
    renderAt("/register", <RegisterPage />, makeAuth());
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Name"), "Ada");
    await user.type(screen.getByLabelText("Email"), "ada@example.com");
    await user.type(screen.getByLabelText("Password"), "abcdefg1");
    await user.type(screen.getByLabelText("Confirm password"), "abcdefg1");
    await user.click(submitButton());
    await waitFor(() => expect(registerCalls()).toHaveLength(1));
  });
});

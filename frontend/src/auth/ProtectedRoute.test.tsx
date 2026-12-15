import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { ProtectedRoute } from "@/auth/ProtectedRoute";
import { AuthContext, type AuthContextValue } from "@/auth/auth-context";

function renderGuard(context: AuthContextValue, role?: "super_admin" | "developer") {
  return render(
    <MemoryRouter initialEntries={["/private"]}>
      <AuthContext.Provider value={context}>
        <Routes>
          <Route path="/login" element={<div>login page</div>} />
          <Route
            path="/private"
            element={
              <ProtectedRoute role={role}>
                <div>secret content</div>
              </ProtectedRoute>
            }
          />
        </Routes>
      </AuthContext.Provider>
    </MemoryRouter>,
  );
}

const base: AuthContextValue = {
  status: "authenticated",
  user: {
    id: "u1",
    email: "dev@example.com",
    fullName: "Dev",
    role: "developer",
    tenantId: "t1",
    tenantName: "Demo",
  },
  isAdmin: false,
  area: "user",
  login: vi.fn(),
  loginWithGoogle: vi.fn(),
  logout: vi.fn(),
  refreshUser: vi.fn(),
};

describe("ProtectedRoute", () => {
  it("shows a loader while the session is being restored", () => {
    renderGuard({ ...base, status: "loading", user: null });
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
  });

  it("redirects anonymous visitors to /login", () => {
    renderGuard({ ...base, status: "anonymous", user: null });
    expect(screen.getByText("login page")).toBeInTheDocument();
    expect(screen.queryByText("secret content")).not.toBeInTheDocument();
  });

  it("renders the protected content for an authenticated user", () => {
    renderGuard(base);
    expect(screen.getByText("secret content")).toBeInTheDocument();
  });

  it("blocks a developer from an admin-only route", () => {
    renderGuard(base, "super_admin");
    expect(screen.getByText("Super admin access required")).toBeInTheDocument();
    expect(screen.queryByText("secret content")).not.toBeInTheDocument();
  });

  it("allows a super admin into an admin-only route", () => {
    const admin: AuthContextValue = {
      ...base,
      isAdmin: true,
      user: { ...base.user!, role: "super_admin" },
    };
    renderGuard(admin, "super_admin");
    expect(screen.getByText("secret content")).toBeInTheDocument();
  });
});


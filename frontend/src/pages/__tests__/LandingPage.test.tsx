import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { LandingPage } from "@/pages/LandingPage";

import { makeAuth } from "./auth-test-utils";
import { AuthContext } from "@/auth/auth-context";

const models = {
  data: {
    data: [
      { id: "m1", model_name: "alpha-1", display_name: "Alpha 1", provider_is_mock: false, supports_streaming: true },
      { id: "m2", model_name: "beta-2", display_name: "Beta 2", provider_is_mock: false, supports_streaming: false },
    ],
  },
  isPending: false,
  isError: false,
};
const pricing = {
  data: [
    {
      model_id: "m1",
      model_name: "alpha-1",
      display_name: "Alpha 1",
      provider_name: "Provider A",
      provider_is_mock: false,
      currency: "INR",
      input_price_per_million: "50.000000",
      output_price_per_million: "150.500000",
    },
  ],
  isPending: false,
  isError: false,
};
vi.mock("@/hooks/use-public-catalogue", () => ({
  usePublicModels: () => models,
  usePublicPricing: () => pricing,
}));
vi.mock("@/theme/theme-context", () => ({
  useTheme: () => ({ resolved: "dark", setTheme: vi.fn() }),
}));

function renderLanding() {
  return render(
    <MemoryRouter>
      <AuthContext.Provider value={makeAuth()}>
        <LandingPage />
      </AuthContext.Provider>
    </MemoryRouter>,
  );
}

describe("LandingPage", () => {
  it("shows live model and provider counts from the catalogue", () => {
    renderLanding();
    expect(screen.getByRole("heading", { level: 1, name: "One API for every AI model" })).toBeInTheDocument();
    const stats = screen.getByText("API formats").closest("dl")!;
    expect(within(stats).getByText("2")).toBeInTheDocument();
    expect(within(stats).getByText("1")).toBeInTheDocument();
  });

  it("renders live prices with trailing zeros trimmed", () => {
    renderLanding();
    const table = screen.getByRole("table");
    expect(within(table).getByText("₹50")).toBeInTheDocument();
    expect(within(table).getByText("₹150.5")).toBeInTheDocument();
  });

  it("has sign-up in the header and no testimonials or customer claims", () => {
    const { container } = renderLanding();
    expect(within(screen.getByRole("banner")).getByRole("link", { name: "Sign up" })).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/testimonial|trusted by|customers love/i);
  });
});

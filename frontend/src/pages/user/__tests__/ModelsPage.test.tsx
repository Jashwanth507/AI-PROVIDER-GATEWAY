import { render, screen, within } from "@testing-library/react";

import { ModelsPage } from "@/pages/user/ModelsPage";

const rows = [
  { id: "1", display_name: "Unpriced Model", model_name: "unpriced", public_model_id: "unpriced", provider_name: "p", capabilities: [], input_price: null, output_price: null },
  { id: "2", display_name: "Priced Model", model_name: "priced", public_model_id: "priced", provider_name: "p", capabilities: ["chat"], input_price: "50", output_price: "75", context_window: 128000 },
];

vi.mock("@/hooks/use-models", () => ({
  useModels: () => ({ isPending: false, isError: false, data: { data: rows }, refetch: vi.fn() }),
}));

describe("ModelsPage", () => {
  it("lists callable models first and labels unpriced ones", () => {
    render(<ModelsPage />);
    const titles = screen.getAllByText(/Model$/).map((node) => node.textContent);
    expect(titles).toEqual(["Priced Model", "Unpriced Model"]);
    const unpricedCard = screen.getByText("Unpriced Model").closest("div.rounded-lg, [class*='card']") as HTMLElement;
    expect(within(unpricedCard ?? document.body).getByText("not available yet")).toBeInTheDocument();
    expect(screen.getAllByText("not available yet")).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Copy model id priced" })).toBeInTheDocument();
  });
});

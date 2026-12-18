import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ModelCombobox } from "@/components/ModelCombobox";
import type { ModelOut } from "@/hooks/use-models";

function model(id: string, name: string): ModelOut {
  return { id, model_name: name, display_name: name, provider_is_mock: false } as unknown as ModelOut;
}

const models = [model("m1", "grok-4.5"), model("m2", "gemini-pro")];
const priced = { m2: { inputPerMillion: "50", outputPerMillion: "50", currency: "INR" } };

describe("ModelCombobox", () => {
  it("defaults to the first model that has a price", () => {
    render(<ModelCombobox models={models} prices={priced} value="" onChange={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Model" })).toHaveTextContent("gemini-pro");
  });

  it("marks a model without a price as not available and blocks selecting it", async () => {
    const onChange = vi.fn();
    render(<ModelCombobox models={models} prices={priced} value="" onChange={onChange} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Model" }));
    const grok = screen.getByRole("option", { name: /grok-4\.5/ });
    expect(grok).toBeDisabled();
    expect(grok).toHaveTextContent("not available yet");
    await user.click(grok);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("does not disable anything before pricing has loaded", async () => {
    render(<ModelCombobox models={models} prices={{}} value="" onChange={vi.fn()} />);
    await userEvent.setup().click(screen.getByRole("button", { name: "Model" }));
    expect(screen.getByRole("option", { name: /grok-4\.5/ })).toBeEnabled();
  });
});

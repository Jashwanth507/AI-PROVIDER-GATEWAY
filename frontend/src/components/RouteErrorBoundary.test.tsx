import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { SafeOutlet } from "@/components/RouteErrorBoundary";

function Broken(): never {
  throw new Error("boom");
}

describe("SafeOutlet", () => {
  it("contains a page crash and keeps the layout visible", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <MemoryRouter initialEntries={["/x"]}>
        <Routes>
          <Route
            element={
              <div>
                <nav>Sidebar</nav>
                <SafeOutlet />
              </div>
            }
          >
            <Route path="/x" element={<Broken />} />
          </Route>
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByText("Sidebar")).toBeInTheDocument();
    expect(screen.getByTestId("page-error")).toHaveTextContent("This page could not be displayed");
    expect(screen.queryByText("boom")).not.toBeInTheDocument();
    spy.mockRestore();
  });
});

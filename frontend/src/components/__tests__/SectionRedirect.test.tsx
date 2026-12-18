import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { SectionRedirect } from "@/components/SectionRedirect";

function Where() {
  const location = useLocation();
  return <p>{`${location.pathname}${location.hash}`}</p>;
}

describe("SectionRedirect", () => {
  it("sends /pricing to the landing page pricing section", () => {
    render(
      <MemoryRouter initialEntries={["/pricing"]}>
        <Routes>
          <Route path="/pricing" element={<SectionRedirect section="pricing" />} />
          <Route path="/" element={<Where />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByText("/#pricing")).toBeInTheDocument();
  });
});

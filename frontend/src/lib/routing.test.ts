import { moveItem, previewProviderId } from "@/lib/routing";

describe("moveItem", () => {
  it("swaps an item with its neighbour", () => {
    expect(moveItem(["a", "b", "c"], 2, -1)).toEqual(["a", "c", "b"]);
    expect(moveItem(["a", "b", "c"], 0, 1)).toEqual(["b", "a", "c"]);
  });

  it("keeps the order at the boundaries", () => {
    const items = ["a", "b"];
    expect(moveItem(items, 0, -1)).toBe(items);
    expect(moveItem(items, 1, 1)).toBe(items);
  });

  it("ignores out-of-range indexes", () => {
    const items = ["a"];
    expect(moveItem(items, 5, -1)).toBe(items);
  });
});

describe("previewProviderId", () => {
  const providers = [
    { provider_id: "p1", preview_eligible: false },
    { provider_id: "p2", preview_eligible: true },
    { provider_id: "p3", preview_eligible: true },
  ];

  it("picks the first eligible provider in the configured order", () => {
    expect(previewProviderId(providers, ["p1", "p3", "p2"])).toBe("p3");
    expect(previewProviderId(providers, ["p2", "p3"])).toBe("p2");
  });

  it("returns null when nothing is eligible", () => {
    expect(previewProviderId(providers, [])).toBeNull();
    expect(previewProviderId([{ provider_id: "p1", preview_eligible: false }], ["p1"])).toBeNull();
  });
});

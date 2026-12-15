import { changedFields, formatAuditValue } from "@/lib/audit";

describe("changedFields", () => {
  it("lists only changed keys, sorted", () => {
    const changes = changedFields(
      { status: "active", amount: "10", same: 1 },
      { status: "suspended", amount: "10", same: 1 },
    );
    expect(changes).toEqual([{ field: "status", before: "active", after: "suspended" }]);
  });

  it("handles added and removed keys", () => {
    const changes = changedFields({ removed: "x" }, { added: "y" });
    expect(changes.map((change) => change.field)).toEqual(["added", "removed"]);
    expect(changes[0].before).toBeUndefined();
    expect(changes[1].after).toBeUndefined();
  });

  it("compares nested objects structurally", () => {
    expect(changedFields({ nested: { a: 1 } }, { nested: { a: 1 } })).toEqual([]);
    expect(changedFields({ nested: { a: 1 } }, { nested: { a: 2 } })).toHaveLength(1);
  });

  it("treats null as an empty object", () => {
    expect(changedFields(null, null)).toEqual([]);
    expect(changedFields(null, { a: 1 })).toEqual([{ field: "a", before: undefined, after: 1 }]);
  });
});

describe("formatAuditValue", () => {
  it("renders primitives and objects", () => {
    expect(formatAuditValue(undefined)).toBe("—");
    expect(formatAuditValue(null)).toBe("null");
    expect(formatAuditValue("text")).toBe("text");
    expect(formatAuditValue({ a: 1 })).toBe('{"a":1}');
  });
});

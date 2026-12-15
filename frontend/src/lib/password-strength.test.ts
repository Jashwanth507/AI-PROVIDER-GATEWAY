import { passwordStrength } from "@/lib/password-strength";

describe("passwordStrength", () => {
  it("is zero for an empty password", () => {
    expect(passwordStrength("").score).toBe(0);
    expect(passwordStrength("").label).toBe("Enter a password");
  });

  it("caps very short passwords at weak", () => {
    expect(passwordStrength("Ab1!").score).toBeLessThanOrEqual(1);
  });

  it("rates a typical seeded password as good or better", () => {
    expect(passwordStrength("DevPassword123!").score).toBeGreaterThanOrEqual(3);
  });

  it("rates a long mixed password as strong", () => {
    const result = passwordStrength("Correct-Horse-Battery-42!");
    expect(result.score).toBe(4);
    expect(result.label).toBe("Strong");
  });

  it("rewards length and variety monotonically", () => {
    expect(passwordStrength("abcdefghij").score).toBeLessThan(passwordStrength("abcdefghij1").score);
  });
});

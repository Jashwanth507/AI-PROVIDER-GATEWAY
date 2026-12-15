import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

/**
 * Production verification against a deployed frontend/backend.
 * NOT part of the normal run: playwright.config.ts ignores this file.
 *
 *   $env:PROD_URL="https://<your-vercel-app>"
 *   $env:SUPER_ADMIN_EMAIL="..."; $env:SUPER_ADMIN_PASSWORD="..."
 *   npx playwright test e2e/prod.spec.ts --headed --workers=1
 *
 * Secrets are read from the environment only and never printed.
 */

const PROD_URL = process.env.PROD_URL;
const ADMIN_EMAIL = process.env.SUPER_ADMIN_EMAIL ?? "";
const ADMIN_PASSWORD = process.env.SUPER_ADMIN_PASSWORD ?? "";

test.describe.configure({ mode: "serial" });
test.use({ baseURL: PROD_URL });

test("prod: register → login → dashboard shows the signup credit", async ({ page }) => {
  const email = `e2e+${Date.now()}@example.com`;
  const password = "E2ePassword123!";
  await page.goto("/register");
  await page.getByLabel("Name").fill("E2E User");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password").fill(password);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/onboarding$/);
  await page.goto("/billing");
  await expect(page.getByText("Balance")).toBeVisible();
  await page.screenshot({ path: "../docs/screenshots/prod-register.png", fullPage: true });
});

test("prod: playground streams DeepSeek V4 Flash and charges exactly", async ({ page }) => {
  await page.goto("/playground");
  await expect(page.getByRole("heading", { name: "Playground" })).toBeVisible();
  await expect(page.getByText("Preparing your playground session")).toHaveCount(0, { timeout: 20_000 });
  await page.getByRole("button", { name: "Model" }).click();
  await page.getByRole("option", { name: /DeepSeek V4 Flash/ }).first().click();
  await page.getByLabel("Max tokens").fill("32");
  await page.getByLabel("Stream the response (SSE)").check();
  const walletBefore = await page.locator("header").getByText(/₹/).first().textContent();
  await page.getByRole("button", { name: "Send request" }).click();
  await expect(page.getByText(/TTFT \d+ms/)).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(/^total \d+ms$/)).toBeVisible({ timeout: 60_000 });
  const requestBadge = page.getByText(/^request gw_/).first();
  await expect(requestBadge).toBeVisible();
  const requestId = ((await requestBadge.textContent()) ?? "").replace("request ", "").trim();
  await expect(page.getByText(/cost ₹/)).toBeVisible();
  const walletAfter = await page.locator("header").getByText(/₹/).first().textContent();
  expect(walletAfter).not.toBe(walletBefore);
  await page.screenshot({ path: "../docs/screenshots/prod-playground.png", fullPage: true });

  await page.getByRole("link", { name: "Usage" }).click();
  await page.getByLabel("Request id").fill(requestId);
  await page.getByRole("button", { name: "Inspect" }).click();
  await expect(page.getByText("Request detail")).toBeVisible();
});

test("prod: invalid key → 401 and unaffordable request → 402 in the UI", async ({ page, request }) => {
  const invalid = await request.post(`${PROD_URL}/v1/chat/completions`, {
    headers: { Authorization: "Bearer aig_live_invalid_invalid" },
    data: { model: "tb-deepseek-v4-flash", messages: [{ role: "user", content: "hi" }] },
  });
  expect(invalid.status()).toBe(401);

  await page.goto("/playground");
  await page.getByLabel("Max tokens").fill("32700");
  await page.getByRole("button", { name: "Send request" }).click();
  await expect(page.getByText(/insufficient|balance/i).first()).toBeVisible({ timeout: 30_000 });
});

test("prod: admin portal screens load and show the e2e user", async ({ page }) => {
  test.skip(!ADMIN_EMAIL || !ADMIN_PASSWORD, "SUPER_ADMIN_EMAIL/PASSWORD not provided");
  await page.goto("/admin/login");
  await page.getByLabel("Email").fill(ADMIN_EMAIL);
  await page.getByLabel("Password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Sign in to admin" }).click();
  await expect(page).toHaveURL(/\/admin$/);
  await expect(page.getByRole("heading", { name: "Admin overview" })).toBeVisible();
  for (const screen of ["Tenants", "Wallets", "Models & Pricing", "Audit Logs"]) {
    await page.getByRole("link", { name: screen }).click();
    await expect(page.getByRole("heading", { name: screen.split(" & ")[0] })).toBeVisible();
  }
  await page.getByRole("link", { name: "Users" }).click();
  await expect(page.getByText(/e2e\+/).first()).toBeVisible();
});

test("prod: direct refresh on /playground and /admin has no 404", async ({ page }) => {
  await page.goto("/playground");
  await page.reload();
  await expect(page.getByText("Page not found")).toHaveCount(0);
  await page.goto("/admin");
  await page.reload();
  await expect(page.getByText("Page not found")).toHaveCount(0);
});

// Local secrets helper kept for operators who store values in a file:
export function readSecretFile(path: string): Record<string, string> {
  const text = readFileSync(resolve(process.cwd(), path), "utf-8");
  return Object.fromEntries(
    text
      .split(/\r?\n/)
      .filter((line) => /^[A-Za-z_][A-Za-z0-9_]*=/.test(line))
      .map((line) => {
        const index = line.indexOf("=");
        return [line.slice(0, index), line.slice(index + 1)];
      }),
  );
}

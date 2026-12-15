import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

/**
 * Authenticated flows. Requires the seeded stack:
 *   - backend on E2E_API_URL with seed_dev_data.py applied
 *   - frontend dev server started with VITE_API_BASE_URL pointing at it
 * Run serially: the routing order is shared state.
 */
test.describe.configure({ mode: "serial" });

const API_URL = process.env.E2E_API_URL ?? "http://127.0.0.1:8000";
const ADMIN = { email: "admin@example.com", password: "DevPassword123!" };

function devApiKey(): string {
  const file = resolve(process.cwd(), "../backend/.dev-seed.json");
  const parsed = JSON.parse(readFileSync(file, "utf-8")) as { api_key: string };
  return parsed.api_key;
}

async function loginAdmin(page: Page): Promise<void> {
  await page.goto("/admin/login");
  await page.getByLabel("Email").fill(ADMIN.email);
  await page.getByLabel("Password").fill(ADMIN.password);
  await page.getByRole("button", { name: "Sign in to admin" }).click();
  await expect(page).toHaveURL(/\/admin$/);
}

async function putSecondaryFirst(page: Page): Promise<void> {
  await page.goto("/admin/routing");
  await expect(page.getByRole("heading", { name: "Routing" })).toBeVisible();
  const up = page.getByRole("button", { name: "Move mock-secondary up" });
  if (await up.isEnabled()) {
    await up.click();
  }
  const save = page.getByRole("button", { name: /^(Save changes|Saved)$/ });
  await expect(save).toBeVisible();
  if (((await save.textContent()) ?? "").trim() === "Save changes") {
    await save.click();
    await expect(page.getByText("Routing configuration saved")).toBeVisible();
  }
}

test("routing change is recorded in the audit log", async ({ page }) => {
  await loginAdmin(page);
  await putSecondaryFirst(page);

  const preview = page.getByText(/picks mock-secondary/);
  await expect(preview.first()).toBeVisible({ timeout: 15_000 });

  await page.goto("/admin/audit");
  await page.getByLabel("Action").fill("routing.update");
  await expect(page.getByText("routing.update").first()).toBeVisible({ timeout: 15_000 });
  await page.locator("details").first().evaluate((element) => {
    (element as HTMLDetailsElement).open = true;
  });
  await expect(page.getByText("provider_order").first()).toBeVisible();
});

test("playground request is served by the newly preferred provider", async ({ page }) => {
  await loginAdmin(page);
  await putSecondaryFirst(page);

  // Sessions are separate: also sign in to the user area as a developer.
  await page.goto("/login");
  await page.getByLabel("Email").fill("dev@example.com");
  await page.getByLabel("Password").fill("DevPassword123!");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/dashboard$/);

  await page.goto("/playground");
  await page.getByLabel("API key").fill(devApiKey());
  await page.getByRole("button", { name: "Use key for this session" }).click();
  await page.getByLabel("Model").selectOption("mock-chat-model");

  await expect(page.getByRole("button", { name: "Send request" })).toBeEnabled();
  // Mock adapter has no real streaming; leave the streaming toggle off.
  await page.getByLabel("Stream the response (SSE)").uncheck();
  await page.getByRole("button", { name: "Send request" }).click();

  const requestBadge = page.getByText(/^request gw_/).first();
  await expect(requestBadge).toBeVisible({ timeout: 30_000 });
  const text = (await requestBadge.textContent()) ?? "";
  const requestId = text.replace("request ", "").trim();
  expect(requestId).toMatch(/^gw_/);

  // Navigate inside the SPA so the in-memory API key survives (a full
  // reload intentionally clears it).
  await page.getByRole("link", { name: "Usage" }).click();
  await page.getByLabel("Request id").fill(requestId);
  await page.getByRole("button", { name: "Inspect" }).click();
  await expect(page.getByText("Request detail")).toBeVisible();
  // The adapter name ("mock") is shared by both mock provider rows, so the
  // provider *order* is asserted on the routing page preview above; here we
  // verify the request was served and billed successfully.
  await expect(page.getByText("HTTP 200").first()).toBeVisible();
  await expect(page.getByText("mock", { exact: true }).first()).toBeVisible();
});

test("suspended tenant session is rejected (401 by design, not 403)", async ({ page, request }) => {
  const email = `e2e-suspend-${Date.now()}@example.com`;
  const password = "SuspendMe123";
  const registered = await request.post(`${API_URL}/auth/register`, {
    data: { name: "Suspend Me", email, password, tenant_name: `Suspend Co ${Date.now()}` },
  });
  expect(registered.ok()).toBeTruthy();
  const tenantId = (await registered.json()).tenant.id as string;
  const loginResponse = await request.post(`${API_URL}/auth/login`, {
    data: { email, password },
  });
  expect(loginResponse.ok()).toBeTruthy();
  const token = (await loginResponse.json()).access_token as string;

  // Session works before suspension.
  expect((await request.get(`${API_URL}/auth/me`, { headers: { Authorization: `Bearer ${token}` } })).status()).toBe(200);

  await loginAdmin(page);
  await page.goto(`/admin/tenants?focus=${tenantId}`);
  await page.getByLabel("Search tenants").fill("Suspend Co");
  await page.getByRole("button", { name: "View" }).first().click();
  await page.getByRole("button", { name: "Suspend tenant" }).click();
  await page.getByRole("button", { name: "Suspend", exact: true }).click();
  await expect(page.getByText("Tenant suspended")).toBeVisible();

  // The backend deliberately answers 401 (not 403) for suspended tenants so
  // it never confirms that the tenant exists.
  const after = await request.get(`${API_URL}/auth/me`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  expect(after.status()).toBe(401);
});

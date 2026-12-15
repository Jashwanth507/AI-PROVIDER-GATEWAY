import { expect, test } from "@playwright/test";

import {
  API_URL,
  apiLogin,
  authHeader,
  connectApiKey,
  login,
  noProblems,
  PASSWORDS,
  seedKeys,
  shot,
  USERS,
  watchNetwork,
} from "./helpers";

function micros(value: string): bigint {
  const negative = value.startsWith("-");
  const [whole, fraction = ""] = value.replace("-", "").split(".");
  const scaled = BigInt(whole) * 1_000_000n + BigInt((fraction + "000000").slice(0, 6));
  return negative ? -scaled : scaled;
}

test.use({ permissions: ["clipboard-read", "clipboard-write"] });

/** Full user journey against the seeded stack, one page at a time. */
test("user journey: dashboard → keys → models → playground → billing → usage", async ({ page, request }) => {
  test.setTimeout(240_000);
  const keys = seedKeys();
  const problems = watchNetwork(page, { allow: [/\/v1\/wallet\/topups/] });

  // --- login + dashboard (wallet reads use the JWT) ---
  await login(page, USERS.dev, PASSWORDS.dev);
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
  await expect(page.getByText("Wallet balance")).toBeVisible();
  await expect(page.getByText("Daily spend (last 7 days)")).toBeVisible();
  await shot(page, "01-user-dashboard");

  // --- API keys: create (shown once), copy, revoke ---
  await page.getByRole("link", { name: "API Keys" }).click();
  await expect(page.getByRole("heading", { name: "API Keys" })).toBeVisible();
  const keyName = `e2e-key-${Date.now()}`;
  await page.getByRole("button", { name: "Create key" }).first().click();
  const createDialog = page.getByRole("dialog");
  await createDialog.getByLabel("Name").fill(keyName);
  await createDialog.getByRole("button", { name: "Create key" }).click();
  const onceDialog = page.getByRole("dialog");
  const newKey = await onceDialog.getByLabel("New API key").inputValue();
  expect(newKey.startsWith("aig_live_")).toBeTruthy();
  await onceDialog.getByRole("button", { name: "Copy API key" }).click();
  await expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(newKey);
  await onceDialog.getByRole("button", { name: "Done" }).click();
  await shot(page, "02-api-keys");

  const row = page.getByRole("row", { name: new RegExp(keyName) });
  await row.getByRole("button", { name: "Revoke" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Revoke key" }).click();
  await expect(page.getByText("API key revoked")).toBeVisible();

  // --- models (first /v1-backed page: connect the key here) ---
  await page.getByRole("link", { name: "Models" }).click();
  await connectApiKey(page, keys.api_key);
  await expect(page.getByRole("heading", { name: "Models" })).toBeVisible();
  await expect(page.getByText("mock-chat-model").first()).toBeVisible();
  await page.getByLabel("Capability").selectOption("streaming");
  await expect(page.getByText("mock-chat-model").first()).toBeVisible();
  await page.getByLabel("Capability").selectOption("");
  await shot(page, "03-models");

  // --- playground: non-stream + stream for all three APIs ---
  await page.getByRole("link", { name: "Playground" }).click();
  await expect(page.getByRole("heading", { name: "Playground" })).toBeVisible();
  const output = page.getByTestId("playground-output");
  const streamingToggle = page.getByLabel("Stream the response (SSE)");
  await page.getByLabel("Model").selectOption("mock-chat-model");

  for (const apiLabel of ["Chat Completions", "Responses", "Anthropic Messages"]) {
    await page.getByLabel("API").selectOption({ label: apiLabel });

    if (await streamingToggle.isChecked()) await streamingToggle.uncheck();
    await page.getByRole("button", { name: "Send request" }).click();
    await expect(output).toContainText("[MOCK", { timeout: 30_000 });
    await expect(page.getByText(/^request gw_/).first()).toBeVisible();

    await streamingToggle.check();
    await page.getByRole("button", { name: "Send request" }).click();
    await expect(page.getByText(/TTFT \d+ms/)).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText(/^total \d+ms$/)).toBeVisible({ timeout: 30_000 });
    await expect(output).toContainText("[MOCK", { timeout: 30_000 });
  }

  // --- stop generation ---
  await page.getByRole("button", { name: "Send request" }).click();
  await expect(page.getByText(/TTFT \d+ms/)).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "Stop" }).click();
  await expect(page.getByText(/Generation stopped by you/)).toBeVisible({ timeout: 30_000 });
  await shot(page, "04-playground");

  // capture a request id for the usage lookup (from the last completed run)
  const walletBefore = await request.get(`${API_URL}/v1/wallet`, {
    headers: { Authorization: `Bearer ${keys.api_key}` },
  });
  const balanceBefore = ((await walletBefore.json()) as { balance: string }).balance;
  await page.getByRole("button", { name: "Send request" }).click();
  await expect(page.getByText(/^total \d+ms$/)).toBeVisible({ timeout: 30_000 });
  const badgeText = (await page.getByText(/^request gw_/).first().textContent()) ?? "";
  const latestRequestId = badgeText.replace("request ", "").trim();
  expect(latestRequestId).toMatch(/^gw_/);
  await expect(page.getByText(/cost ₹/)).toBeVisible();

  // Cross-check: the wallet drops by exactly the recorded charge.
  const detailResponse = await request.get(`${API_URL}/v1/requests/${latestRequestId}`, {
    headers: { Authorization: `Bearer ${keys.api_key}` },
  });
  expect(detailResponse.status()).toBe(200);
  const detail = (await detailResponse.json()) as { usage: { total_cost: string } | null };
  expect(detail.usage).not.toBeNull();
  const walletAfter = await request.get(`${API_URL}/v1/wallet`, {
    headers: { Authorization: `Bearer ${keys.api_key}` },
  });
  const balanceAfter = ((await walletAfter.json()) as { balance: string }).balance;
  expect(micros(balanceBefore) - micros(balanceAfter)).toBe(micros(detail.usage!.total_cost));

  // And the admin sees the request in platform analytics.
  const adminToken = await apiLogin(request, USERS.admin, PASSWORDS.admin);
  const adminOverview = await request.get(`${API_URL}/admin/analytics/overview`, {
    headers: authHeader(adminToken),
  });
  expect(adminOverview.ok()).toBeTruthy();
  expect(((await adminOverview.json()) as { total_requests: number }).total_requests).toBeGreaterThan(0);

  // --- billing: wallet, ledger, top-up not configured ---
  await page.getByRole("link", { name: "Billing" }).click();
  await expect(page.getByRole("heading", { name: "Billing" })).toBeVisible();
  await expect(page.getByText("Wallet ledger")).toBeVisible();
  await page.getByRole("button", { name: /Pay with Razorpay/ }).click();
  await expect(page.getByText("Payments not configured").first()).toBeVisible({ timeout: 20_000 });
  await shot(page, "05-billing");

  // --- usage + request detail ---
  await page.getByRole("link", { name: "Usage" }).click();
  await expect(page.getByRole("heading", { name: "Usage" })).toBeVisible();
  await page.getByLabel("Request id").fill(latestRequestId);
  await page.getByRole("button", { name: "Inspect" }).click();
  await expect(page.getByText("Request detail")).toBeVisible();
  await expect(page.getByText("HTTP 200").first()).toBeVisible({ timeout: 15_000 });
  await shot(page, "06-request-detail");

  noProblems(problems);
});

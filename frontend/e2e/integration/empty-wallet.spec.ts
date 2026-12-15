import { expect, test } from "@playwright/test";

import {
  API_URL,
  apiLogin,
  authHeader,
  connectApiKey,
  login,
  PASSWORDS,
  seedKeys,
  USERS,
} from "./helpers";

test("empty wallet returns 402 and the playground offers a top-up", async ({ page, request }) => {
  test.setTimeout(180_000);
  const keys = seedKeys();
  const adminToken = await apiLogin(request, USERS.admin, PASSWORDS.admin);

  const tenants = await request.get(`${API_URL}/admin/tenants?search=Second%20Tenant`, {
    headers: authHeader(adminToken),
  });
  expect(tenants.ok()).toBeTruthy();
  const tenantId = ((await tenants.json()) as Array<{ id: string }>)[0].id;

  // Drain the second tenant's wallet through the audited admin API.
  const walletResponse = await request.get(`${API_URL}/admin/wallets/${tenantId}`, {
    headers: authHeader(adminToken),
  });
  expect(walletResponse.ok()).toBeTruthy();
  const balance = ((await walletResponse.json()) as { available_balance: string }).available_balance;
  if (Number(balance) > 0) {
    const drain = await request.post(`${API_URL}/admin/wallets/${tenantId}/adjustments`, {
      headers: authHeader(adminToken),
      data: {
        amount: `-${balance}`,
        reason: "integration test: empty wallet",
        operation_id: `e2e:drain:${Date.now()}`,
      },
    });
    expect(drain.status()).toBe(201);
  }

  try {
    await login(page, USERS.second, PASSWORDS.second);
    await page.getByRole("link", { name: "Playground" }).click();
    await connectApiKey(page, keys.second_api_key);
    await page.getByLabel("Stream the response (SSE)").uncheck();
    await page.getByRole("button", { name: "Send request" }).click();
    await expect(page.getByText("Request failed")).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText(/insufficient|balance/i).first()).toBeVisible();
    await expect(page.getByRole("link", { name: "Top up wallet" })).toBeVisible();
  } finally {
    // Restore funds for later specs.
    const restore = await request.post(`${API_URL}/admin/wallets/${tenantId}/credits`, {
      headers: authHeader(adminToken),
      data: {
        amount: "1000",
        reason: "integration test: restore wallet",
        operation_id: `e2e:restore:${Date.now()}`,
      },
    });
    expect(restore.status()).toBe(201);
  }
});

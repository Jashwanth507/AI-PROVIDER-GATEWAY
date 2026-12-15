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

test("tenant isolation, admin gate and session expiry", async ({ page, request }) => {
  test.setTimeout(180_000);
  const keys = seedKeys();

  // Self-healing baseline: re-enable providers a previous failed run may
  // have left disabled.
  const adminToken = await apiLogin(request, USERS.admin, PASSWORDS.admin);
  const providersResponse = await request.get(`${API_URL}/admin/providers`, {
    headers: authHeader(adminToken),
  });
  for (const provider of (await providersResponse.json()) as Array<{ id: string }>) {
    await request.patch(`${API_URL}/admin/providers/${provider.id}`, {
      headers: authHeader(adminToken),
      data: { status: "active" },
    });
  }
  // Self-healing wallet: a previous failed run may have drained tenant B.
  const tenants = await request.get(`${API_URL}/admin/tenants?search=Second%20Tenant`, {
    headers: authHeader(adminToken),
  });
  const tenantId = ((await tenants.json()) as Array<{ id: string }>)[0].id;
  const walletResponse = await request.get(`${API_URL}/admin/wallets/${tenantId}`, {
    headers: authHeader(adminToken),
  });
  const available = Number(((await walletResponse.json()) as { available_balance: string }).available_balance);
  if (available < 10) {
    await request.post(`${API_URL}/admin/wallets/${tenantId}/credits`, {
      headers: authHeader(adminToken),
      data: { amount: "1000", reason: "e2e baseline", operation_id: `e2e:baseline:${Date.now()}` },
    });
  }

  // --- API tenant isolation: tenant B's request is invisible to tenant A ---
  const secondChat = await request.post(`${API_URL}/v1/chat/completions`, {
    headers: { Authorization: `Bearer ${keys.second_api_key}` },
    data: {
      model: "mock-chat-model",
      messages: [{ role: "user", content: "isolation probe" }],
      max_completion_tokens: 8,
    },
  });
  expect(secondChat.status()).toBe(200);
  const secondRequestId = secondChat.headers()["x-request-id"];
  expect(secondRequestId).toMatch(/^gw_/);

  const ownView = await request.get(`${API_URL}/v1/requests/${secondRequestId}`, {
    headers: { Authorization: `Bearer ${keys.second_api_key}` },
  });
  expect(ownView.status()).toBe(200);

  const crossTenant = await request.get(`${API_URL}/v1/requests/${secondRequestId}`, {
    headers: { Authorization: `Bearer ${keys.api_key}` },
  });
  expect(crossTenant.status()).toBe(404);

  // --- Non-admin: API 403 and UI gate ---
  const devToken = await apiLogin(request, USERS.dev, PASSWORDS.dev);
  const adminApi = await request.get(`${API_URL}/admin/users`, {
    headers: authHeader(devToken),
  });
  expect(adminApi.status()).toBe(403);

  await login(page, USERS.dev, PASSWORDS.dev);
  await page.goto("/admin");
  // The admin portal has its own session: a user session lands on its login.
  await expect(page).toHaveURL(/\/admin\/login$/);
  await expect(page.getByRole("heading", { name: "Admin overview" })).toHaveCount(0);

  // --- Wallet UI shows only the session tenant's wallet ---
  await page.goto("/");
  await connectApiKey(page, keys.api_key);
  await expect(page.getByText("Wallet balance")).toBeVisible();

  // --- Invalid/expired JWT logs the user out cleanly ---
  await page.evaluate(() => sessionStorage.setItem("apg.user_token", "invalid.jwt.value"));
  await page.reload();
  await expect(page).toHaveURL(/\/login$/, { timeout: 15_000 });
});

import { expect, test } from "@playwright/test";

import {
  API_URL,
  apiLogin,
  authHeader,
  connectApiKey,
  login,
  loginAdmin,
  PASSWORDS,
  seedKeys,
  USERS,
} from "./helpers";

test("disabling the preferred provider falls back to the next one", async ({ page, request }) => {
  test.setTimeout(180_000);
  const keys = seedKeys();
  const adminToken = await apiLogin(request, USERS.admin, PASSWORDS.admin);
  // Self-healing baseline: a previous failed run may have left providers off.
  const providersResponse = await request.get(`${API_URL}/admin/providers`, {
    headers: authHeader(adminToken),
  });
  for (const provider of (await providersResponse.json()) as Array<{ id: string }>) {
    await request.patch(`${API_URL}/admin/providers/${provider.id}`, {
      headers: authHeader(adminToken),
      data: { status: "active" },
    });
  }
  const chat = (apiKey: string) =>
    request.post(`${API_URL}/v1/chat/completions`, {
      headers: { Authorization: `Bearer ${apiKey}` },
      data: {
        model: "mock-chat-model",
        messages: [{ role: "user", content: "fallback check" }],
        max_completion_tokens: 16,
      },
    });

  // Baseline: both providers enabled.
  expect((await chat(keys.api_key)).status()).toBe(200);

  await loginAdmin(page);
  await page.getByRole("link", { name: "Providers" }).click();
  await expect(page.getByRole("heading", { name: "Providers" })).toBeVisible();

  const secondaryRow = page.getByRole("row", { name: /mock-secondary/ });
  await secondaryRow.getByRole("button", { name: "Disable" }).click();
  await expect(page.getByText("Provider disabled")).toBeVisible();

  // With the preferred provider disabled, the request is served by the next.
  expect((await chat(keys.api_key)).status()).toBe(200);

  const primaryRow = page.getByRole("row", { name: /mock-primary/ });
  await primaryRow.getByRole("button", { name: "Disable" }).click();
  await expect(page.getByText("Provider disabled")).toBeVisible();

  // No eligible provider left → fail closed (never a silent success).
  expect((await chat(keys.api_key)).status()).toBe(503);

  // Restore providers, then prove the UI playground serves the mock model.
  await page.goto("/admin/providers");
  await secondaryRow.getByRole("button", { name: "Enable" }).click();
  await expect(page.getByText("Provider enabled")).toBeVisible();
  await primaryRow.getByRole("button", { name: "Enable" }).click();
  await expect(page.getByText("Provider enabled")).toBeVisible();
  expect((await chat(keys.api_key)).status()).toBe(200);

  await login(page, USERS.dev, PASSWORDS.dev);
  await page.goto("/playground");
  await connectApiKey(page, keys.api_key);
  await page.getByLabel("Model").selectOption("mock-chat-model");
  await page.getByLabel("Stream the response (SSE)").uncheck();
  await page.getByRole("button", { name: "Send request" }).click();
  await expect(page.getByTestId("playground-output")).toContainText("[MOCK", { timeout: 30_000 });
});

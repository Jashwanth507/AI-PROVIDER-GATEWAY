import { expect, test } from "@playwright/test";

import { login, noProblems, PASSWORDS, shot, USERS, watchNetwork } from "./helpers";

/** Full super-admin journey: every admin page against the seeded stack. */
test("admin journey: overview ??? tenants ??? users ??? providers ??? models ??? routing ??? wallets ??? payments ??? reconciliation ??? analytics ??? operations ??? audit", async ({ page }) => {
  test.setTimeout(300_000);
  const problems = watchNetwork(page);

  await login(page, USERS.admin, PASSWORDS.admin);
  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "Admin overview" })).toBeVisible();
  await expect(page.getByText("Provider health (circuit breakers)")).toBeVisible();
  await shot(page, "07-admin-overview");

  // Tenants: detail drawer only (never suspend the demo tenant here).
  await page.getByRole("link", { name: "Tenants" }).click();
  await expect(page.getByRole("heading", { name: "Tenants" })).toBeVisible();
  await page.getByRole("button", { name: "View" }).first().click();
  await expect(page.getByRole("dialog").getByText("Wallet")).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Close", exact: true }).first().click();
  await shot(page, "08-admin-tenants");

  // Users
  await page.getByRole("link", { name: "Users" }).click();
  await expect(page.getByRole("heading", { name: "Users" })).toBeVisible();
  await expect(page.getByText("admin@example.com").first()).toBeVisible();

  // Providers: disable then re-enable (audited).
  await page.getByRole("link", { name: "Providers" }).click();
  await expect(page.getByRole("heading", { name: "Providers" })).toBeVisible();
  const secondaryRow = page.getByRole("row", { name: /mock-secondary/ });
  await secondaryRow.getByRole("button", { name: "Disable" }).click();
  await expect(page.getByText("Provider disabled")).toBeVisible();
  await secondaryRow.getByRole("button", { name: "Enable" }).click();
  await expect(page.getByText("Provider enabled")).toBeVisible();

  // Models & pricing: activate a new price version.
  await page.getByRole("link", { name: "Models & Pricing" }).click();
  await expect(page.getByRole("heading", { name: "Models & Pricing" })).toBeVisible();
  await page.getByRole("button", { name: "Price" }).first().click();
  const priceDialog = page.getByRole("dialog");
  await priceDialog.getByLabel("Input / 1M (INR)").fill("6");
  await priceDialog.getByLabel("Output / 1M (INR)").fill("18");
  await priceDialog.getByRole("button", { name: "Activate price" }).click();
  await expect(page.getByText("Price version activated")).toBeVisible();

  // Routing: preview badge is computed from the persisted order.
  await page.getByRole("link", { name: "Routing" }).click();
  await expect(page.getByRole("heading", { name: "Routing" })).toBeVisible();
  await expect(page.getByText(/picks mock-/).first()).toBeVisible();
  await shot(page, "09-admin-routing");

  // Wallets: audited manual adjustment with reason + confirmation.
  await page.getByRole("link", { name: "Wallets" }).click();
  await expect(page.getByRole("heading", { name: "Wallets" })).toBeVisible();
  await page.getByRole("row").nth(1).click();
  const walletDialog = page.getByRole("dialog");
  await walletDialog.getByRole("button", { name: "Adjustment" }).click();
  await walletDialog.getByLabel("Amount (INR)").fill("1");
  await walletDialog.getByLabel("Operation id").fill(`e2e:adjust:${Date.now()}`);
  await walletDialog.getByLabel("Reason").fill("integration test adjustment");
  await walletDialog.getByRole("checkbox").check();
  await walletDialog.getByRole("button", { name: "Apply adjustment" }).click();
  await expect(page.getByText("Wallet adjusted")).toBeVisible();
  await walletDialog.getByRole("button", { name: "Close", exact: true }).first().click();

  // Payments
  await page.getByRole("link", { name: "Payments" }).click();
  await expect(page.getByRole("heading", { name: "Payments" })).toBeVisible();
  await expect(page.getByText("Payment orders")).toBeVisible();

  // Reconciliation (empty state is a valid state).
  await page.getByRole("link", { name: "Reconciliation" }).click();
  await expect(page.getByRole("heading", { name: "Reconciliation" })).toBeVisible();
  await expect(page.getByText("Queue", { exact: true })).toBeVisible();

  // Analytics
  await page.getByRole("link", { name: "Analytics" }).click();
  await expect(page.getByRole("heading", { name: "Analytics" })).toBeVisible();
  await expect(page.getByText("Tokens by model / provider")).toBeVisible();
  await shot(page, "10-admin-analytics");

  // Operations + alerts
  await page.getByRole("link", { name: "Operations" }).click();
  await expect(page.getByRole("heading", { name: "Operations" })).toBeVisible();
  await page.getByRole("button", { name: "Send test alert" }).click();
  await expect(page.locator("pre")).toBeVisible({ timeout: 20_000 });
  await shot(page, "11-admin-operations");

  // Audit logs: the journey's own actions are recorded.
  await page.getByRole("link", { name: "Audit Logs" }).click();
  await expect(page.getByRole("heading", { name: "Audit Logs" })).toBeVisible();
  await expect(page.getByText("provider.update").first()).toBeVisible();
  await expect(page.getByText("wallet.adjustment").first()).toBeVisible();
  await expect(page.getByText("pricing.configure").first()).toBeVisible();
  await shot(page, "12-admin-audit");

  noProblems(problems);
});


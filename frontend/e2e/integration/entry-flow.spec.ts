import { expect, test } from "@playwright/test";

import { login, loginAdmin, PASSWORDS, shot, USERS } from "./helpers";

test.describe.configure({ mode: "serial" });

const suffix = Date.now();
const newEmail = `entry-${suffix}@example.com`;
const newPassword = "EntryPass123!";

test("fresh visit to / shows the public landing page (never auto-logs-in)", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "One API for every AI model" })).toBeVisible();
  await expect(page.getByRole("banner").getByRole("link", { name: "Sign up" })).toBeVisible();
  await expect(page.getByRole("banner").getByRole("link", { name: "Login" })).toBeVisible();
  // No demo/admin hints or credentials on the public page.
  await expect(page.getByText(/admin@example\.com|DevPassword123|Demo credentials/i)).toHaveCount(0);
  await shot(page, "13-landing");
});

test("register ??? login ??? user dashboard without admin links", async ({ page }) => {
  await page.goto("/register");
  await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
  await page.getByLabel("Name").fill("Entry User");
  await page.getByLabel("Email").fill(newEmail);
  await page.getByLabel("Password", { exact: true }).fill(newPassword);
  await page.getByLabel("Confirm password").fill(newPassword);
  await expect(page.getByText(/Strength:/)).toBeVisible();
  await shot(page, "14-register");

  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/onboarding$/);
  await expect(page.getByText("Three steps to your first request.")).toBeVisible();
  await shot(page, "14-onboarding");

  await page.goto("/dashboard");
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();

  // No admin surface anywhere in the user UI.
  for (const adminLink of ["Users", "Tenants", "Audit Logs", "Routing"]) {
    await expect(page.getByRole("link", { name: adminLink })).toHaveCount(0);
  }
  await page.getByRole("button", { name: "Account menu" }).click();
  await expect(page.getByRole("menuitem", { name: /admin/i })).toHaveCount(0);

  // A brand-new user cannot enter the admin portal.
  await page.goto("/admin");
  await expect(page).toHaveURL(/\/admin\/login$/);
  await page.getByLabel("Email").fill(newEmail);
  await page.getByLabel("Password").fill(newPassword);
  await page.getByRole("button", { name: "Sign in to admin" }).click();
  await expect(page.getByText("Not authorized")).toBeVisible();
});

test("login ??? logout clears the session", async ({ page }) => {
  await login(page, USERS.dev, PASSWORDS.dev);
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login$/);
});

test("normal user typing /admin is sent to the admin login and denied", async ({ page }) => {
  await login(page, USERS.dev, PASSWORDS.dev);
  await page.goto("/admin");
  await expect(page).toHaveURL(/\/admin\/login$/);
  await page.getByLabel("Email").fill(USERS.dev);
  await page.getByLabel("Password").fill(PASSWORDS.dev);
  await page.getByRole("button", { name: "Sign in to admin" }).click();
  await expect(page.getByText("Not authorized")).toBeVisible();
  await expect(page).not.toHaveURL(/\/admin$/);
});

test("admin signs in at /admin/login and reaches the admin panel", async ({ page }) => {
  await loginAdmin(page);
  await expect(page.getByRole("heading", { name: "Admin overview" })).toBeVisible();
  await shot(page, "15-admin-portal");
});

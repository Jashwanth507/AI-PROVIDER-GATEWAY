import { expect, test } from "@playwright/test";

// These specs run against the Vite dev server only (no backend needed).
// Full authenticated flows require the seeded stack (see README "E2E").

test("unauthenticated visitor is redirected to the login page", async ({ page }) => {
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});

test("login form validates input before calling the API", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill("not-an-email");
  await page.getByLabel("Password").fill("");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Enter a valid email address")).toBeVisible();
  await expect(page.getByText("Password is required")).toBeVisible();
});

test("theme toggle switches between dark and light mode", async ({ page }) => {
  await page.goto("/login");
  const toggle = page.getByRole("button", { name: /Switch to (light|dark) mode/ });
  await expect(toggle).toBeVisible();
  const before = await page.evaluate(() => document.documentElement.classList.contains("dark"));
  await toggle.click();
  const after = await page.evaluate(() => document.documentElement.classList.contains("dark"));
  expect(after).not.toBe(before);
});

test("unknown route renders the 404 page", async ({ page }) => {
  await page.goto("/does-not-exist");
  await expect(page.getByText("Page not found")).toBeVisible();
  await expect(page.getByRole("link", { name: "Go home" })).toBeVisible();
});

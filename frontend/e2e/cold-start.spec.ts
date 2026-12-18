import { expect, test, type Page } from "@playwright/test";

// Runs against the Vite dev server only: the API is stubbed with page.route,
// so no backend is needed and no account is ever created.

const CORS = {
  "access-control-allow-origin": "http://localhost:5173",
  "access-control-allow-credentials": "true",
  "content-type": "application/json",
};

async function stubHealth(page: Page, asleepForMs: number): Promise<void> {
  const wakesAt = Date.now() + asleepForMs;
  await page.route("**/health/live", async (route) => {
    if (Date.now() < wakesAt) {
      // What a sleeping Render instance looks like to the browser: no CORS.
      await route.abort("failed");
      return;
    }
    await route.fulfill({ status: 200, headers: CORS, body: JSON.stringify({ status: "ok" }) });
  });
}

test("login shows the waking state during a cold start, then becomes ready", async ({ page }) => {
  await stubHealth(page, 8_000);
  await page.goto("/login");
  await expect(page.getByTestId("connection-status")).toHaveAttribute("data-state", /connecting|waking/);
  await expect(page.getByText("Waking up the server…")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("Server ready")).toBeVisible({ timeout: 30_000 });
});

test("registration never re-sends the POST after a dropped connection", async ({ page }) => {
  await stubHealth(page, 0);
  let registerPosts = 0;
  await page.route("**/auth/register", async (route) => {
    if (route.request().method() === "OPTIONS") {
      await route.fulfill({
        status: 204,
        headers: {
          ...CORS,
          "access-control-allow-methods": "POST",
          "access-control-allow-headers": "content-type, x-request-id",
        },
      });
      return;
    }
    registerPosts += 1;
    await route.abort("connectionreset");
  });

  await page.goto("/register");
  await expect(page.getByText("Server ready")).toBeVisible({ timeout: 15_000 });
  await page.getByLabel("Name").fill("Cold Start");
  await page.getByLabel("Email").fill("cold-start@example.com");
  await page.getByLabel("Password", { exact: true }).fill("abcdefg12");
  await page.getByLabel("Confirm password").fill("abcdefg12");
  await page.getByRole("button", { name: "Create account" }).click();

  await expect(page.getByTestId("register-ambiguous")).toBeVisible();
  await expect(page.getByRole("button", { name: "Create account" })).toBeDisabled();
  await expect(page.getByLabel("Email")).toHaveValue("cold-start@example.com");
  expect(registerPosts).toBe(1);
});

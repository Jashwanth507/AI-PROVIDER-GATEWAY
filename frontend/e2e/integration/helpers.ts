import { expect, type APIRequestContext, type Page } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

/** Shared helpers for the seeded-stack integration specs. */

export const API_URL = process.env.E2E_API_URL ?? "http://127.0.0.1:8000";

export const USERS = {
  admin: "admin@example.com",
  dev: "dev@example.com",
  second: "second@example.com",
} as const;

export const PASSWORDS = {
  admin: "DevPassword123!",
  dev: "DevPassword123!",
  second: "DevPassword123!",
} as const;

export interface SeedKeys {
  api_key: string;
  second_api_key: string;
}

export function seedKeys(): SeedKeys {
  const file = resolve(process.cwd(), "../backend/.dev-seed.json");
  return JSON.parse(readFileSync(file, "utf-8")) as SeedKeys;
}

export async function login(page: Page, email: string, password: string): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/dashboard$/, { timeout: 15_000 });
}

/** Signs in through the hidden admin portal (/admin/login). */
export async function loginAdmin(page: Page): Promise<void> {
  await page.goto("/admin/login");
  await page.getByLabel("Email").fill(USERS.admin);
  await page.getByLabel("Password").fill(PASSWORDS.admin);
  await page.getByRole("button", { name: "Sign in to admin" }).click();
  await expect(page).toHaveURL(/\/admin$/, { timeout: 15_000 });
}

/** Fills the in-memory API-key gate when a /v1-backed screen shows it. */
export async function connectApiKey(page: Page, key: string): Promise<void> {
  const input = page.getByLabel("API key");
  try {
    await input.waitFor({ state: "visible", timeout: 5_000 });
  } catch {
    return; // no gate on this screen
  }
  await input.fill(key);
  await page.getByRole("button", { name: "Use key for this session" }).click();
}

/**
 * Collects console CORS errors and unexpected 4xx/5xx API responses.
 * Pass `allow` regexes for statuses a test intentionally triggers.
 */
export function watchNetwork(page: Page, options: { allow?: RegExp[] } = {}): string[] {
  const problems: string[] = [];
  const allowed = options.allow ?? [];
  page.on("console", (message) => {
    if (message.type() !== "error") return;
    const text = message.text();
    // Resource failures are checked precisely (with URL) by the response
    // listener below; the console copy has no URL to match against.
    if (/^Failed to load resource/.test(text)) return;
    if (/CORS|Access-Control/i.test(text) && !allowed.some((rx) => rx.test(text))) {
      problems.push(`console: ${text}`);
    }
  });
  page.on("response", (response) => {
    const url = response.url();
    if (!url.startsWith(API_URL)) return;
    const status = response.status();
    if (status >= 400 && !allowed.some((rx) => rx.test(url))) {
      problems.push(`${status} ${url}`);
    }
  });
  return problems;
}

export async function apiLogin(
  request: APIRequestContext,
  email: string,
  password: string,
): Promise<string> {
  const response = await request.post(`${API_URL}/auth/login`, { data: { email, password } });
  expect(response.ok()).toBeTruthy();
  return ((await response.json()) as { access_token: string }).access_token;
}

export function authHeader(token: string): Record<string, string> {
  return { Authorization: `Bearer ${token}` };
}

export async function shot(page: Page, name: string): Promise<void> {
  mkdirSync(resolve(process.cwd(), "../docs/screenshots"), { recursive: true });
  await page.screenshot({ path: `../docs/screenshots/${name}.png`, fullPage: true });
}

export function noProblems(problems: string[]): void {
  expect(problems, problems.join("\n")).toEqual([]);
}

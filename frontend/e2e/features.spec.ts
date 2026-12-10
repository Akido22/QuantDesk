import { expect, test } from "@playwright/test";

const EMAIL = process.env.QUANTDESK_ADMIN_EMAIL ?? "admin@quantdesk.local";
const PASSWORD = process.env.QUANTDESK_ADMIN_PASSWORD ?? "admin-dev-password";

async function login(page: import("@playwright/test").Page): Promise<void> {
  await page.goto("/login");
  await page.locator('input[name="email"]').fill(EMAIL);
  await page.locator('input[name="password"]').fill(PASSWORD);
  await page.getByRole("button", { name: /Войти|Sign in/ }).click();
  await expect(page).toHaveURL(/\/$/);
}

test("портфельный бэктест с двумя аллокациями", async ({ page }) => {
  await login(page);
  await page.goto("/backtests");
  await expect(page.getByRole("heading", { name: "Бэктесты" })).toBeVisible();

  await page.getByLabel("Режим").selectOption("portfolio");
  await expect(page.getByText("Итого: 100%")).toBeVisible();

  await page.getByRole("button", { name: "Запустить бэктест" }).click();
  await expect(page).toHaveURL(/\/backtests\/\d+/, { timeout: 120_000 });
  await expect(page.getByRole("heading", { name: /Бэктест #\d+/ })).toBeVisible();
  await expect(page.getByText(/portfolio/i).first()).toBeVisible();
});

test("ML-обучение и реестр моделей", async ({ page }) => {
  await login(page);
  await page.goto("/ml");
  await expect(page.getByRole("heading", { name: "ML-обучение" })).toBeVisible();

  await page.getByRole("button", { name: "Обучить модель" }).click();
  await expect(page.getByRole("status")).toContainText("Модель обучена", {
    timeout: 120_000,
  });
  await expect(page.getByText("обучена").first()).toBeVisible();
  await expect(page.locator("table tbody tr").first()).toBeVisible();
});

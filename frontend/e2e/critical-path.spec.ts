import { expect, test } from "@playwright/test";

const EMAIL = process.env.QUANTDESK_ADMIN_EMAIL ?? "admin@quantdesk.local";
const PASSWORD = process.env.QUANTDESK_ADMIN_PASSWORD ?? "admin-dev-password";

test("логин → график → скринер → бэктест → отчёт", async ({ page }) => {
  await page.goto("/login");

  await page.locator('input[name="email"]').fill(EMAIL);
  await page.locator('input[name="password"]').fill(PASSWORD);
  await page.getByRole("button", { name: /Войти|Sign in/ }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

  // График инструмента: данные и canvas lightweight-charts.
  await page.getByRole("link", { name: "Данные", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Данные" })).toBeVisible();
  const chartLink = page.getByRole("link", { name: "График" }).first();
  if (await chartLink.count()) {
    await chartLink.click();
    await expect(page).toHaveURL(/\/charts\/\d+/);
    await expect(page.locator("canvas").first()).toBeVisible({ timeout: 30_000 });
  }

  // Скринер.
  await page.goto("/signals");
  await expect(page.getByRole("heading", { name: "Сигналы" })).toBeVisible();
  await page.getByRole("button", { name: /Запустить скринер/ }).click();
  await expect(page.getByText(/Просканировано|Сканирую|Найдено:/).first()).toBeVisible({
    timeout: 120_000,
  });

  // Бэктест и отчёт.
  await page.goto("/backtests");
  await expect(page.getByRole("heading", { name: "Бэктесты" })).toBeVisible();
  const instrument = page.getByLabel("Инструмент");
  const options = await instrument.locator("option").all();
  if (options.length > 1) {
    const value = await options[1].getAttribute("value");
    if (value) {
      await instrument.selectOption(value);
    }
  }
  await page.getByRole("button", { name: /Запустить бэктест/ }).click();
  await expect(page).toHaveURL(/\/backtests\/\d+/, { timeout: 120_000 });
  await expect(page.getByRole("heading", { name: /Бэктест #\d+/ })).toBeVisible();
  await expect(page.getByText("Эквити", { exact: false })).toBeVisible();
  await expect(page.getByText("Сделки", { exact: false }).first()).toBeVisible();
});

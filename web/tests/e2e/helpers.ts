import type { Page } from '@playwright/test';
import { expect } from '@playwright/test';
import { totp } from './totp';

export const email = process.env.FS_E2E_EMAIL ?? '';
export const password = process.env.FS_E2E_PASSWORD ?? '';
export const secret = process.env.FS_E2E_TOTP_SECRET ?? '';

export const hasCredentials = Boolean(email && password);

export async function signIn(page: Page): Promise<void> {
  await page.goto('/login');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill(password);
  if (secret) {
    await page.getByLabel(/TOTP/).fill(totp(secret));
  }
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: 'Check a claim' })).toBeVisible();
}


export async function capture(
  page: Page,
  name: string,
  base = '../docs/screenshots/phase-7',
): Promise<void> {
  // The application has one light theme (DECISIONS.md D147), so captures no longer
  // produce a dark variant.
  const variants: { suffix: string; width: number; height: number }[] = [
    { suffix: 'light', width: 1280, height: 900 },
    { suffix: 'narrow', width: 360, height: 800 },
    { suffix: 'wide', width: 1440, height: 900 },
  ];
  for (const variant of variants) {
    await page.setViewportSize({ width: variant.width, height: variant.height });
    await page.emulateMedia({ colorScheme: 'light' });
    await page.screenshot({ path: `${base}/${name}-${variant.suffix}.png`, fullPage: true });
  }
}

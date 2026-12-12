import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests/e2e',
  timeout: 120_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL: process.env.FS_WEB_URL ?? 'http://127.0.0.1:5173',
    // The bundled edge uses Caddy's internal TLS. A live acceptance run against
    // https://localhost:8443 opts in explicitly instead of weakening the default run.
    ignoreHTTPSErrors: process.env.FS_WEB_IGNORE_HTTPS === '1',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  webServer: {
    command: 'pnpm dev --port 5173',
    url: 'http://127.0.0.1:5173',
    reuseExistingServer: true,
    timeout: 120_000,
  },
});

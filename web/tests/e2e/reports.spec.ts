import { expect, test } from '@playwright/test';

test('the contract report URL renders a full report by result ID', async ({ page }) => {
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        user: {
          id: 'usr_reader',
          email: 'reader@test.invalid',
          display_name: 'Reader',
          permissions: ['claims:submit'],
          direct_index_allowed: false,
        },
        csrf_token: 'csrf-test',
        totp_setup_required: false,
        totp_enabled: false,
      }),
    }),
  );
  await page.route('**/v1/claims/fc_contract_1', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        result: {
          result: {
            id: 'fc_contract_1',
            job_id: 'job_contract_1',
            created_at: '2026-12-23T10:00:00Z',
            detected_language: 'en',
            response_language: 'en',
            status: 'complete',
            overall_verdict: 'true',
            overall_explanation: 'The report opened by the result ID from compact.report_url.',
            preliminary: false,
            include_narratives: false,
            version: 1,
            statements: [],
            evidence: [],
            warnings: [],
          },
          compact: null,
          rendering: null,
        },
        versions: [],
        feedback: { helpful: 0, unhelpful: 0, incorrect: 0, my_feedback: null },
      }),
    }),
  );

  await page.goto('/reports/fc_contract_1');
  await expect(page).toHaveURL(/\/reports\/fc_contract_1$/);
  await expect(page.getByRole('heading', { name: 'Report' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'True' })).toBeVisible();
  await expect(page.getByText('The report opened by the result ID from compact.report_url.')).toBeVisible();
  await expect(page.getByText('Not Found')).toHaveCount(0);
});

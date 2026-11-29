import { expect, test } from '@playwright/test';

const projectPath = '/projects/eks-compatibility-explorer/';
const title = 'SLO and Error Budget Calculator';
const timeMode = page => page.getByRole('radio', { name: 'Time-based availability', exact: true });
const requestMode = page => page.getByRole('radio', { name: 'Request success', exact: true });
const target = page => page.getByLabel('SLO target (%)', { exact: true });
const calculate = page => page.getByRole('button', { name: 'Calculate', exact: true }).click();
const allowed = page => page.locator('#slo-allowed');
const remaining = page => page.locator('#slo-remaining');
const burn = page => page.locator('#slo-burn-rate');

async function openCalculator(page) {
  await page.goto('./');
  const card = page.getByRole('article', { name: title, exact: true });
  await card.getByRole('link', { name: 'Calculate error budget', exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === `${projectPath}tools/slo/`);
  await expect(page.getByRole('heading', { name: title, exact: true, level: 1 })).toBeVisible();
}

async function selectUnit(page, field, unit) {
  const control = page.getByRole('combobox', { name: field, exact: true });
  const value = await control.getByRole('option', { name: unit }).getAttribute('value');
  await control.selectOption(value);
}

async function expectNoPageOverflow(page) {
  const width = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(width).toBeLessThanOrEqual(1);
}

test('calculates a precise availability budget and uses elapsed time for burn rate on mobile', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 820 });
  await openCalculator(page);
  await expect(timeMode(page)).toBeChecked();
  const measurementWindow = page.getByRole('combobox', { name: 'Measurement window', exact: true });
  await expect(measurementWindow.locator('option:checked')).toHaveText('30 days');
  const downtime = page.getByLabel('Downtime', { exact: true });
  const elapsed = page.getByLabel(/^Elapsed time(?: \(optional\))?$/i);

  await expect(target(page)).toHaveValue('99.999');
  await expect(allowed(page)).toHaveText(/^25\.92\s*(?:s|seconds?)$/i);
  await selectUnit(page, 'Downtime unit', /^seconds?$/i);

  await downtime.fill('12.96');
  await page.getByText('Use elapsed time for burn rate', { exact: true }).click();
  await elapsed.fill('15');
  await selectUnit(page, 'Elapsed time unit', /^days?$/i);
  await calculate(page);
  await expect(allowed(page)).toHaveText(/^25\.92\s*(?:s|seconds?)$/i);
  await expect(remaining(page)).toHaveText(/^12\.96\s*(?:s|seconds?)$/i);
  await expect(burn(page)).toHaveText(/^1(?:\.0+)?\s*[×x]$/i);
  await expect(page.getByRole('heading', { name: 'Error budget', exact: true })).toBeFocused();
  await expectNoPageOverflow(page);

  await elapsed.fill('31');
  await calculate(page);
  await expect(page.getByRole('alert')).toContainText(/(?:elapsed|observed).*window/i);
  await expect(elapsed).toHaveAttribute('aria-invalid', 'true');
  await expect(elapsed).toBeFocused();
  await expect(allowed(page)).toBeHidden();
  await expectNoPageOverflow(page);
});

test('keeps exact request budgets and validates failed requests in a partial sample', async ({ page }) => {
  await openCalculator(page);
  await requestMode(page).check();
  const eligible = page.getByLabel('Eligible requests', { exact: true });
  const failed = page.getByLabel('Failed requests', { exact: true });
  const observed = page.getByLabel(/^Observed requests(?: \(optional\))?$/i);

  await target(page).fill('99.999');
  await eligible.fill('1000000');
  await failed.fill('0');
  await calculate(page);
  await expect(allowed(page)).toHaveText(/^10(?:\s+requests?)?$/i);

  await target(page).fill('99.9');
  await eligible.fill('1500');
  await calculate(page);
  await expect(allowed(page)).toHaveText(/^1(?:\s+requests?)?$/i);

  await eligible.fill('1000');
  await failed.fill('1');
  await page.getByText('Use observed requests for burn rate', { exact: true }).click();
  await observed.fill('250');
  await calculate(page);
  await expect(allowed(page)).toHaveText(/^1(?:\s+requests?)?$/i);
  await expect(remaining(page)).toHaveText(/^0(?:\s+requests?)?$/i);
  await expect(burn(page)).toHaveText(/^4(?:\.0+)?\s*[×x]$/i);

  await failed.fill('2');
  await calculate(page);
  await expect(page.locator('#slo-over')).toHaveText('Budget exceeded by 1 request.');

  await failed.fill('251');
  await calculate(page);
  await expect(page.getByRole('alert')).toContainText(/requests.*exceed.*observed/i);
  await expect(failed).toHaveAttribute('aria-invalid', 'true');
  await expect(failed).toBeFocused();
  await expect(allowed(page)).toBeHidden();
});

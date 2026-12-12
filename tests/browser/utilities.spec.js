import { expect, test } from '@playwright/test';
import fs from 'node:fs';

const features = JSON.parse(fs.readFileSync(new URL('../../data/features.json', import.meta.url), 'utf8'));

const projectPath = '/projects/eks-compatibility-explorer/';
const podCommand = 'kubectl get pods -n NAMESPACE -o wide';

async function openUtility(page, title, link, slug) {
  await page.goto('./');
  const tool = page.getByRole('article', { name: title, exact: true });
  await tool.getByRole('link', { name: link, exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === `${projectPath}tools/${slug}/`);
  await expect(page.getByRole('heading', { name: title, level: 1, exact: true })).toBeVisible();
}

async function observeClipboard(page) {
  await page.addInitScript(() => {
    window.venkubeClipboard = { text: null, denied: false };
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: {
        async writeText(text) {
          if (window.venkubeClipboard.denied) throw new Error('Clipboard permission denied');
          window.venkubeClipboard.text = text;
        },
      },
    });
  });
}

async function expectNoPageOverflow(page) {
  const overflow = await page.evaluate(() => (
    document.documentElement.scrollWidth - document.documentElement.clientWidth
  ));
  expect(overflow).toBeLessThanOrEqual(1);
}

test('opens the kubectl reference from the catalog and searches, filters, and copies commands', async ({ page }) => {
  test.skip(features.kubectlToolkit === false, 'kubectl toolkit is disabled by feature configuration');
  await page.setViewportSize({ width: 390, height: 844 });
  await observeClipboard(page);
  await openUtility(page, 'Helpful kubectl commands', 'Browse commands', 'kubectl');
  await expectNoPageOverflow(page);

  const search = page.getByRole('searchbox', { name: 'Search commands', exact: true });
  const all = page.getByRole('button', { name: 'All commands', exact: true });
  const workloads = page.getByRole('button', { name: 'Workloads', exact: true });
  const pods = page.getByRole('heading', { name: 'List pods', exact: true });
  const previousLogs = page.getByRole('heading', { name: 'Read previous container logs', exact: true });

  await search.fill('PREVIOUS');
  await expect(previousLogs).toBeVisible();
  await expect(pods).toHaveCount(0);
  await workloads.click();
  await expect(workloads).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByText('No commands match your filters.', { exact: true })).toBeVisible();
  await expect(previousLogs).toHaveCount(0);
  await page.getByRole('button', { name: 'Clear filters', exact: true }).click();
  await expect(search).toHaveValue('');
  await expect(all).toHaveAttribute('aria-pressed', 'true');

  const copy = page.getByRole('button', { name: 'Copy List pods command', exact: true });
  await copy.click();
  await expect(page.locator('#copy-status')).toContainText(/copied/i);
  expect(await page.evaluate(() => window.venkubeClipboard.text)).toBe(podCommand);

  await page.evaluate(() => { window.venkubeClipboard.denied = true; });
  await copy.click();
  const manual = page.getByRole('textbox', { name: 'Command to copy manually', exact: true });
  await expect(manual).toBeVisible();
  await expect(manual).toHaveValue(podCommand);
  await expectNoPageOverflow(page);
});

test('opens the timezone converter and converts UTC across DST and calendar-day boundaries', async ({ page }) => {
  await observeClipboard(page);
  await openUtility(page, 'UTC to Timezone Converter', 'Convert a time', 'timezone');

  const date = page.getByLabel('UTC date', { exact: true });
  const time = page.getByLabel('UTC time', { exact: true });
  const destination = page.getByLabel('Destination timezone', { exact: true });
  const convert = page.getByRole('button', { name: 'Convert time', exact: true });
  const localTime = page.locator('#local-time');
  const localDate = page.locator('#local-date');
  const offset = page.locator('#utc-offset');
  const rollover = page.locator('#timezone-rollover');

  await date.fill('2025-07-15');
  await time.fill('04:30:00');
  await destination.fill('America/New_York');
  await convert.click();
  await expect(localTime).toHaveText('00:30:00');
  await expect(offset).toHaveText('UTC-04:00');
  await expect(rollover).toHaveText('');

  await date.fill('2025-01-15');
  await convert.click();
  await expect(localTime).toHaveText('23:30:00');
  await expect(localDate).toHaveText('Tuesday, 14 January 2025');
  await expect(offset).toHaveText('UTC-05:00');
  await expect(rollover).toHaveText('Previous calendar day');

  await time.fill('20:45:30');
  await destination.fill('Asia/Kolkata');
  await convert.click();
  await expect(localTime).toHaveText('02:15:30');
  await expect(localDate).toHaveText('Thursday, 16 January 2025');
  await expect(offset).toHaveText('UTC+05:30');
  await expect(rollover).toHaveText('Next calendar day');
  await page.getByRole('button', { name: 'Copy result', exact: true }).click();
  await expect(page.locator('#timezone-status')).toContainText(/copied/i);
  const copied = await page.evaluate(() => window.venkubeClipboard.text);
  expect(copied).toContain('02:15:30');
  expect(copied).toContain('UTC+05:30');

  await page.setViewportSize({ width: 320, height: 820 });
  await expectNoPageOverflow(page);
  await destination.fill('Not/A_Zone');
  await convert.click();
  await expect(page.getByRole('alert')).toContainText(/timezone/i);
  await expectNoPageOverflow(page);
});

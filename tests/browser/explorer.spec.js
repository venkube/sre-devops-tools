import { expect, test } from '@playwright/test';
import { syntheticSnapshot } from './fixture.js';

const projectPath = '/projects/eks-compatibility-explorer/';
const eks = page => page.getByRole('combobox', { name: 'EKS version', exact: true });
const comparison = page => page.getByRole('combobox', { name: 'Compare with', exact: true });
const search = page => page.getByRole('searchbox', { name: 'Search components', exact: true });
const category = page => page.getByRole('combobox', { name: 'Category', exact: true });
const matrixView = page => page.getByRole('button', { name: 'Full matrix', exact: true });
const copy = page => page.getByRole('button', { name: 'Copy Markdown', exact: true });
const evidence = (page, name, version) => page.getByRole('button', {
  name: `Evidence for ${name} on EKS ${version}`,
});
const cluster = page => page.locator('#cluster-results');

async function openFixture(page, snapshot = syntheticSnapshot) {
  await page.route('**/matrix.json', route => route.fulfill({ json: snapshot }));
  await page.goto('./explorer/');
  await expect(eks(page)).toHaveValue('1.35');
  await expect(cluster(page)).toContainText(snapshot.components[0].name);
}

async function captureClipboard(page, fail = false) {
  await page.addInitScript(shouldFail => {
    window.copiedMarkdown = null;
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: {
        async writeText(markdown) {
          if (shouldFail) throw new Error('Clipboard permission denied');
          window.copiedMarkdown = markdown;
        },
      },
    });
  }, fail);
}

async function exportedMarkdown(page) {
  await copy(page).click();
  await expect(page.locator('#copy-status')).toContainText(/copied/i);
  return page.evaluate(() => window.copiedMarkdown);
}

function tableRow(markdown, name) {
  return markdown.split('\n').find(line => line.startsWith('|') && line.includes(name));
}

test('loads the shipped data and static assets under the project URL', async ({ page, request }) => {
  const requests = [];
  const errors = [];
  page.on('response', response => requests.push({ path: new URL(response.url()).pathname, ok: response.ok() }));
  page.on('pageerror', error => errors.push(error.message));

  await page.goto('./explorer/');
  await expect(page.getByRole('heading', { name: 'EKS Compatibility Explorer', exact: true })).toBeVisible();
  await expect(cluster(page).locator('tbody tr').first()).toBeVisible();
  const canonical = await request.get('./explorer/matrix.json');
  const alias = await request.get('./matrix.json');
  expect(canonical.ok()).toBe(true);
  expect(alias.ok()).toBe(true);
  const shipped = await canonical.json();
  expect(await alias.json()).toEqual(shipped);
  const defaultVersion = (shipped.eksVersions[1] ?? shipped.eksVersions[0]).version;
  await expect(eks(page)).toHaveValue(defaultVersion);
  await expect(page.locator('#snapshot-date')).toHaveText(/\d{4}/);
  await expect(page.getByText('Generated snapshot—not deployment approval.').first()).toBeVisible();
  for (const asset of ['explorer/app.js', 'explorer/styles.css', 'explorer/matrix.json', 'product.css']) {
    expect(requests).toContainEqual({ path: `${projectPath}${asset}`, ok: true });
  }
  expect(errors).toEqual([]);
  expect((await request.get('/matrix.json')).status()).toBe(404);
});

test('filters the cluster view against its current EKS version and compares target releases', async ({ page }) => {
  await openFixture(page);
  await expect(page.locator('#eks-lifecycle')).toContainText(/standard support/i);
  await expect(page.locator('#eks-lifecycle')).toContainText('2026');
  await expect(cluster(page).getByText('3.8.11+build.23', { exact: true })).toBeVisible();
  await expect(cluster(page).getByText('Matching release', { exact: true })).toBeVisible();

  const readiness = page.locator('#readiness-filters');
  await expect(readiness.getByRole('button', { name: /all components.*20/i })).toBeVisible();
  await expect(readiness.getByRole('button', { name: /published evidence.*3/i })).toBeVisible();
  await expect(readiness.getByRole('button', { name: /explicitly tested.*1/i })).toBeVisible();
  await expect(readiness.getByRole('button', { name: /needs review.*eol.*18/i })).toBeVisible();
  await readiness.getByRole('button', { name: /explicitly tested/i }).click();
  await expect(cluster(page)).toContainText('Sample Network');
  await expect(cluster(page)).not.toContainText('Sample Stated');
  await expect(cluster(page)).not.toContainText('Sample Expired');
  await eks(page).selectOption('1.30');
  await expect(readiness.getByRole('button', { name: /explicitly tested.*0/i })).toHaveAttribute('aria-pressed', 'true');
  await expect(cluster(page)).toContainText(/no components/i);
  await eks(page).selectOption('1.35');

  await readiness.getByRole('button', { name: /published evidence/i }).click();
  await expect(cluster(page)).toContainText('Sample Stated');
  await expect(cluster(page)).toContainText('Sample Expired');
  await expect(cluster(page)).not.toContainText('Sample Review');

  await readiness.getByRole('button', { name: /needs review.*eol/i }).click();
  await expect(cluster(page)).toContainText('Sample Expired');
  await expect(cluster(page)).toContainText('Sample Review');
  await expect(cluster(page)).not.toContainText('Sample Stated');

  await readiness.getByRole('button', { name: /all components/i }).click();
  await category(page).selectOption({ label: 'Networking' });
  await search(page).fill('sample network');
  await expect(cluster(page)).toContainText('Sample Network');
  await expect(cluster(page)).not.toContainText('Sample Expired');

  await comparison(page).selectOption('1.36');
  await expect(cluster(page)).toContainText('4.0.1-rc.2+build.7');
  await expect(cluster(page)).toContainText('Matching release differs');
  await expect(cluster(page)).not.toContainText(/upgrade required|recommended/i);

  await page.getByRole('button', { name: 'Release history for Sample Network', exact: true }).click();
  await expect(cluster(page)).toContainText('3.7.6');
  await expect(cluster(page)).toContainText('3.1.29-eksbuild.12');
  await expect(cluster(page)).toContainText('>=1.36');
  await expect(cluster(page)).toContainText(/oldest recorded/i);
  await expect(cluster(page)).toContainText(/end-of-life|eol/i);

  await eks(page).selectOption('1.34');
  await search(page).fill('does not match');
  await expect(cluster(page)).toContainText(/no components/i);
});

test('opens exact-version matrix evidence and restores focus after keyboard navigation', async ({ page }) => {
  await openFixture(page);
  await matrixView(page).click();
  const trigger = evidence(page, 'Sample Network', '1.36');
  await trigger.focus();
  await page.keyboard.press('Enter');

  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('heading', { level: 2 })).toHaveText('Sample Network · EKS 1.36');
  await expect(dialog).toContainText('4.0.1-rc.2+build.7');
  await expect(dialog).toContainText('>=1.36');
  await expect(dialog).toContainText(/explicitly tested/i);
  await expect(dialog).toContainText('2025-07-01');
  await expect(dialog).toContainText('0123456789abcdef0123456789abcdef01234567');
  await expect(dialog.getByRole('link')).toHaveAttribute('href', 'https://example.org/evidence/4.0');
  await expect(dialog).toContainText(/not deployment approval/i);
  for (const key of ['Tab', 'Tab', 'Tab', 'Shift+Tab', 'Shift+Tab', 'Shift+Tab']) {
    await page.keyboard.press(key);
    expect(await dialog.evaluate(element => element.contains(document.activeElement))).toBe(true);
  }
  await page.keyboard.press('Escape');
  await expect(dialog).not.toBeVisible();
  await expect(trigger).toBeFocused();

  await evidence(page, 'Sample Network', '1.35').click();
  await expect(dialog).toContainText('3.8.11+build.23');
  await expect(dialog).toContainText('3.1');
  await expect(dialog).toContainText(/end-of-life|eol/i);
  await dialog.getByRole('button', { name: 'Close evidence', exact: true }).click();

  await evidence(page, 'Sample Stated', '1.35').click();
  await expect(dialog).toContainText(/stated support/i);
  await dialog.getByRole('button', { name: 'Close evidence', exact: true }).click();

  await evidence(page, 'Sample Review', '1.35').click();
  await expect(dialog).toContainText('Not published');
  await expect(dialog).toContainText('Not pinned');
  await expect(dialog).toContainText(/needs review/i);
  await expect(dialog).toContainText(/unknown lifecycle/i);
});

test('exports filtered cluster, comparison, and matrix Markdown with published sources and bounds', async ({ page }) => {
  await captureClipboard(page);
  await openFixture(page);
  await search(page).fill('Sample Network');
  await category(page).selectOption({ label: 'Networking' });

  await expect(copy(page)).toHaveAttribute('title', /cluster summary/i);
  const summary = await exportedMarkdown(page);
  expect(summary).toMatch(/2025-07-18/);
  expect(summary).toMatch(/1\.35/);
  expect(summary).toMatch(/networking/i);
  expect(summary).toMatch(/not deployment approval/i);
  expect(summary).toMatch(/guaranteed.*minimum/i);
  expect(summary).toContain('https://example.org/evidence/3.8');
  const summaryRow = tableRow(summary, 'Sample Network');
  expect(summaryRow).toContain('3.8.11+build.23');
  expect(summaryRow).toMatch(/explicitly tested/i);
  expect(summary).not.toContain('Sample Expired');
  expect(summary).not.toContain('4.0.1-rc.2+build.7');

  await comparison(page).selectOption('1.36');
  await expect(copy(page)).toHaveAttribute('title', /upgrade comparison/i);
  const upgrade = await exportedMarkdown(page);
  expect(upgrade).toMatch(/1\.35/);
  expect(upgrade).toMatch(/1\.36/);
  expect(upgrade).toContain('Matching release differs');
  expect(upgrade).toContain('4.0.1-rc.2+build.7');
  expect(upgrade).toContain('https://example.org/evidence/4.0');
  expect(upgrade).not.toContain('Sample Expired');

  await matrixView(page).click();
  await expect(copy(page)).toHaveAttribute('title', /full matrix/i);
  const matrix = await exportedMarkdown(page);
  expect(matrix).toMatch(/full matrix/i);
  expect(matrix).toMatch(/1\.23/);
  expect(matrix).toMatch(/1\.36/);
  expect(matrix).toMatch(/end.of.life|eol/i);
  expect(matrix).toContain('https://example.org/evidence/3.1');
  expect(matrix).not.toContain('Sample Expired');
  expect(matrix).not.toContain('Matching release differs');

  await page.getByRole('button', { name: 'Cluster view', exact: true }).click();
  await comparison(page).selectOption('');
  await matrixView(page).click();
  expect(await exportedMarkdown(page)).toBe(matrix);
});

test('offers the same Markdown in a persistent manual-copy field after clipboard failure', async ({ page }) => {
  await captureClipboard(page, true);
  await openFixture(page);
  await copy(page).click();
  const fallback = page.locator('#manual-markdown');
  const error = page.locator('#copy-error');
  await expect(error).toBeVisible();
  await expect(error).toContainText(/copy/i);
  await expect(fallback).toBeVisible();
  await expect(fallback).toHaveAttribute('readonly', '');
  await expect(fallback).toHaveValue(/2025-07-18/);
  await expect(fallback).toHaveValue(/3\.8\.11\+build\.23/);
  await fallback.focus();
  await page.keyboard.press('ControlOrMeta+a');
  expect(await fallback.evaluate(field => field.selectionEnd - field.selectionStart)).toBeGreaterThan(100);
  await expect(error).toBeVisible();
});

test('renders untrusted record content as text and escapes Markdown table cells', async ({ page }) => {
  const snapshot = structuredClone(syntheticSnapshot);
  const name = '<img src=x onerror=window.injected=1> Pipe | Slash \\ Break\nTail';
  snapshot.components[0].name = name;
  snapshot.components[0].releaseCycles[1].caveat = '<script>window.injected=1</script>';
  snapshot.components[0].releaseCycles[1].evidenceUrl = 'javascript:window.injected=1';
  const longBuild = `3.8.11+${'a'.repeat(140)}`;
  snapshot.components[0].releaseCycles[1].latest = longBuild;
  await captureClipboard(page);
  await openFixture(page, snapshot);
  await expect(cluster(page)).toContainText('Pipe | Slash');
  await expect(cluster(page).locator('img')).toHaveCount(0);
  const markdown = await exportedMarkdown(page);
  const matchingRow = tableRow(markdown, 'Pipe');
  expect(matchingRow).toContain('Pipe \\| Slash \\\\ Break');
  expect(matchingRow).toContain('Tail');
  expect(matchingRow).toContain('\\<img');
  expect(matchingRow).not.toContain('javascript:');
  expect(markdown).not.toMatch(/^Tail/m);

  const trigger = page.getByRole('button', { name: /Evidence for.*Pipe.*EKS 1\.35/i });
  await trigger.click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('<script>window.injected=1</script>');
  await expect(dialog).toContainText(longBuild);
  await expect(dialog.locator('script, img, a[href^="javascript:"]')).toHaveCount(0);
  expect(await page.locator('#evidence-content').evaluate(element => (
    element.scrollWidth <= element.clientWidth + 1
  ))).toBe(true);
  expect(await page.evaluate(() => window.injected)).toBeUndefined();
});

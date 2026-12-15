import { expect, test } from '@playwright/test';
import { syntheticSnapshot } from './fixture.js';
import fs from 'node:fs';

const features = JSON.parse(fs.readFileSync(new URL('../../data/features.json', import.meta.url), 'utf8'));

const widths = [1024, 1280, 1366, 1440, 1920];
const showMatrix = page => page.getByRole('button', { name: 'Full matrix', exact: true }).click();
const scrollArea = page => page.getByRole('region', { name: 'Compatibility across published EKS versions', exact: true });
const earlier = page => page.getByRole('button', { name: 'Earlier versions', exact: true });
const later = page => page.getByRole('button', { name: 'Later versions', exact: true });
const select = page => page.getByRole('combobox', { name: 'EKS version', exact: true });

async function openMatrixFixture(page, width = 1280) {
  await page.setViewportSize({ width, height: 900 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.route('**/matrix.json', route => route.fulfill({ json: syntheticSnapshot }));
  await page.goto('./explorer/');
  await expect(select(page)).toHaveValue('1.35');
  await showMatrix(page);
  await expect(scrollArea(page)).toBeVisible();
}

async function selectedIsVisible(page, version) {
  const header = scrollArea(page).locator(`thead [data-eks="${version}"]`);
  await expect(header).toHaveClass(/is-selected/);
  await expect.poll(() => header.evaluate(cell => {
    const area = document.getElementById('matrix-scroll');
    const sticky = cell.parentElement.firstElementChild;
    const cellBounds = cell.getBoundingClientRect();
    const areaBounds = area.getBoundingClientRect();
    return cellBounds.left >= sticky.getBoundingClientRect().right - 2
      && cellBounds.right <= areaBounds.left + area.clientLeft + area.clientWidth + 2;
  })).toBe(true);
}

async function scrollToBoundary(page, button, direction) {
  const area = scrollArea(page);
  for (let attempt = 0; attempt < 12 && await button.isEnabled(); attempt += 1) {
    const previous = await area.evaluate(element => element.scrollLeft);
    await button.click();
    const position = () => area.evaluate(element => element.scrollLeft);
    if (direction === 'left') await expect.poll(position).toBeLessThan(previous);
    else await expect.poll(position).toBeGreaterThan(previous);
  }
  await expect(button).toBeDisabled();
}

for (const width of widths) {
  test(`keeps the selected matrix column visible and typography compact at ${width}px`, async ({ page }) => {
    await openMatrixFixture(page, width);
    await selectedIsVisible(page, '1.35');
    await expect(scrollArea(page).locator('thead').first()).toContainText(/standard support/i);
    await expect(scrollArea(page).locator('thead').first()).toContainText(/extended support/i);
    await expect(scrollArea(page).locator('thead').first()).toContainText(/end of support/i);
    await expect(scrollArea(page)).toHaveAttribute('tabindex', '0');

    const measurements = await page.evaluate(() => {
      const scroll = document.getElementById('matrix-scroll');
      const title = document.querySelector('h1');
      return {
        rootFont: Number.parseFloat(getComputedStyle(document.documentElement).fontSize),
        titleFont: Number.parseFloat(getComputedStyle(title).fontSize),
        documentWidth: document.documentElement.scrollWidth,
        viewportWidth: document.documentElement.clientWidth,
        tableWidth: scroll.scrollWidth,
        scrollWidth: scroll.clientWidth,
        scrollHeight: scroll.clientHeight,
        contentHeight: scroll.scrollHeight,
      };
    });
    expect(measurements.rootFont).toBe(15);
    expect(measurements.titleFont).toBeGreaterThanOrEqual(38);
    expect(measurements.titleFont).toBeLessThanOrEqual(44);
    expect(measurements.documentWidth).toBeLessThanOrEqual(measurements.viewportWidth + 1);
    expect(measurements.tableWidth).toBeGreaterThan(measurements.scrollWidth);
    expect(measurements.scrollHeight).toBeLessThanOrEqual(600);
    expect(measurements.contentHeight).toBeGreaterThan(measurements.scrollHeight);

    await select(page).selectOption('1.24');
    await selectedIsVisible(page, '1.24');
    await select(page).selectOption('1.35');
    await selectedIsVisible(page, '1.35');
    await page.setViewportSize({ width: width === 1024 ? 1280 : 1024, height: 900 });
    await selectedIsVisible(page, '1.35');
  });
}

test('pins row and column headers and disables each scroll control at its boundary', async ({ page }) => {
  await openMatrixFixture(page);
  const area = scrollArea(page);
  await expect(earlier(page)).toBeEnabled();
  await scrollToBoundary(page, earlier(page), 'left');
  await expect(later(page)).toBeEnabled();

  const component = area.getByRole('rowheader', { name: 'Sample Network', exact: true });
  const header = area.getByRole('columnheader', { name: /component/i });
  const nameX = (await component.boundingBox()).x;
  const headerY = (await header.boundingBox()).y;
  await scrollToBoundary(page, later(page), 'right');
  await expect(earlier(page)).toBeEnabled();
  expect(Math.abs((await component.boundingBox()).x - nameX)).toBeLessThanOrEqual(2);

  await area.evaluate(element => element.scrollTo({ top: 380, behavior: 'instant' }));
  await expect.poll(() => area.evaluate(element => element.scrollTop)).toBeGreaterThan(100);
  expect(Math.abs((await header.boundingBox()).y - headerY)).toBeLessThanOrEqual(2);
  await area.focus();
  await expect(area).toBeFocused();
  const previousScroll = await area.evaluate(element => element.scrollTop);
  await page.keyboard.press('ArrowUp');
  await expect.poll(() => area.evaluate(element => element.scrollTop)).toBeLessThan(previousScroll);
});

test('uses a smaller regular-weight oldest line and labels EOL in matching and older records', async ({ page }) => {
  await openMatrixFixture(page);
  const cell = (component, version) => scrollArea(page).locator(`.matrix-cell[data-component="${component}"][data-eks="${version}"]`);
  const relevant = cell('sample-network', '1.35');
  const newest = relevant.locator('.matrix-latest');
  const oldest = relevant.locator('.matrix-oldest');
  await expect(newest).toHaveText('3.8.11+build.23');
  await expect(oldest).toContainText(/oldest 3\.1/i);
  await expect(relevant).toContainText(/eol/i);
  await expect(page.locator('#matrix-view')).toContainText(/oldest.*oldest recorded compatible line.*guaranteed/i);
  const typography = locator => locator.evaluate(element => {
    const style = getComputedStyle(element);
    return { fontSize: Number.parseFloat(style.fontSize), fontWeight: Number.parseFloat(style.fontWeight), opacity: style.opacity };
  });
  const olderStyle = await typography(oldest);
  const newerStyle = await typography(newest);
  expect(olderStyle.fontWeight).toBe(400);
  expect(newerStyle.fontWeight).toBeGreaterThan(olderStyle.fontWeight);
  expect(olderStyle.fontSize).toBeLessThan(newerStyle.fontSize);
  expect(olderStyle.opacity).toBe('1');
  await expect(cell('sample-stated', '1.35').locator('.matrix-oldest')).toHaveCount(0);
  await expect(cell('sample-expired', '1.35')).toContainText(/eol/i);
  await expect(cell('sample-network', '1.36').locator('.matrix-latest')).toHaveText('4.0.1-rc.2+build.7');
});

test('provides canonical and social metadata for public routes', async ({ page }) => {
  const routes = [
    ['./', 'https://venkube.com/'],
    ['./contact/', 'https://venkube.com/contact/'],
  ];
  if (features.eksCompatibilityExplorer !== false) routes.push(['./explorer/', 'https://venkube.com/explorer/']);
  if (features.awsVersionAudit !== false) routes.push(['./tools/aws-audit/', 'https://venkube.com/tools/aws-audit/']);
  if (features.sloCalculator !== false) routes.push(['./tools/slo/', 'https://venkube.com/tools/slo/']);
  if (features.kubectlToolkit !== false) routes.push(['./tools/kubectl/', 'https://venkube.com/tools/kubectl/']);
  if (features.timezoneConverter !== false) routes.push(['./tools/timezone/', 'https://venkube.com/tools/timezone/']);

  for (const [route, canonical] of routes) {
    await page.goto(route);
    await expect(page.locator('meta[name="description"]')).toHaveCount(1);
    await expect(page.locator('link[rel="canonical"]')).toHaveAttribute('href', canonical);
    await expect(page.locator('meta[property="og:title"]')).toHaveCount(1);
  }
});

test('does not expose the disabled EKS upgrade guidance feature', async ({ page }) => {
  await page.goto('./');
  await expect(page.getByRole('heading', { name: 'EKS Upgrade Guidance', exact: true })).toHaveCount(0);
  await page.goto('./tools/upgrade/');
  await expect(page.getByRole('heading', { name: "We couldn't find that page.", exact: true })).toBeVisible();
});

test('does not expose the disabled AWS audit feature', async ({ page }) => {
  test.skip(features.awsVersionAudit !== false, 'AWS audit is enabled by feature configuration');
  await page.goto('./');
  await expect(page.getByRole('heading', { name: 'AWS Version Audit', level: 1, exact: true })).toHaveCount(0);
  await page.goto('./tools/aws-audit/');
  await expect(page.getByRole('heading', { name: "We couldn't find that page.", exact: true })).toBeVisible();
});

test('shows the branded 404 page for missing routes', async ({ page }) => {
  await page.goto('./missing-page/');
  await expect(page.getByRole('heading', { name: "We couldn't find that page.", exact: true })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Back to home', exact: true })).toBeVisible();
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute('content', 'noindex, follow');
});

test('starts in a light theme and keeps the accessible dark-mode choice across reloads', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.goto('./explorer/');
  const toggle = page.getByRole('button', { name: 'Dark mode', exact: true });
  await expect(toggle).toHaveAttribute('aria-pressed', 'false');
  const background = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  const light = await background();
  await toggle.focus();
  await page.keyboard.press('Space');
  const lightModeToggle = page.getByRole('button', { name: 'Light mode', exact: true });
  await expect(lightModeToggle).toHaveAttribute('aria-pressed', 'true');
  const dark = await background();
  expect(dark).not.toBe(light);
  await page.reload();
  await expect(lightModeToggle).toHaveAttribute('aria-pressed', 'true');
  expect(await background()).toBe(dark);
  await lightModeToggle.click();
  await expect(page.getByRole('button', { name: 'Dark mode', exact: true })).toHaveAttribute('aria-pressed', 'false');
  expect(await background()).toBe(light);
});

test('shows the theme toggle in the shared header on every route', async ({ page }) => {
  await page.goto('./');
  await page.evaluate(() => localStorage.removeItem('eks-compatibility-theme'));

  const routes = [
    './',
    './contact/',
  ];
  if (features.eksCompatibilityExplorer !== false) routes.push('./explorer/');
  if (features.awsVersionAudit !== false) routes.push('./tools/aws-audit/');
  if (features.kubectlToolkit !== false) routes.push('./tools/kubectl/');
  if (features.sloCalculator !== false) routes.push('./tools/slo/');
  if (features.timezoneConverter !== false) routes.push('./tools/timezone/');

  for (const route of routes) {
    await page.evaluate(() => localStorage.removeItem('eks-compatibility-theme'));
    await page.goto(route);
    const toggle = page.locator('.product-actions').getByRole('button', { name: 'Dark mode', exact: true });
    await expect(toggle).toBeVisible();
    await toggle.click();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  }

  await page.goto('./explorer/');
  await expect(page.locator('.workbench-actions #theme-toggle')).toHaveCount(0);
});

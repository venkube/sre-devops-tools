import { expect, test } from '@playwright/test';

const projectPath = '/projects/eks-compatibility-explorer/';
const landingTitle = 'Practical tools for everyday DevOps.';
const explorerTitle = 'EKS Compatibility Explorer';
const matrixTool = page => page.getByRole('article', { name: 'EKS Compatibility Matrix', exact: true });

async function expectNoPageOverflow(page) {
  const widths = await page.evaluate(() => ({
    content: document.documentElement.scrollWidth,
    viewport: document.documentElement.clientWidth,
  }));
  expect(widths.content).toBeLessThanOrEqual(widths.viewport + 1);
}

async function followLandingAnchor(page, link, id) {
  await link.click();
  await expect(page).toHaveURL(url => url.pathname === projectPath && url.hash === `#${id}`);
  await expect(page.locator(`#${id}`)).toBeVisible();
}

test('shows published releases and links from VenKube to both Explorer views', async ({ page, request }) => {
  await page.goto('./');
  await expect(page.getByRole('heading', { name: landingTitle, exact: true })).toBeVisible();

  const response = await request.get('./matrix.json');
  expect(response.ok()).toBe(true);
  const snapshot = await response.json();
  const newest = snapshot.eksVersions
    .filter(({ releaseDate }) => releaseDate)
    .sort((left, right) => right.releaseDate.localeCompare(left.releaseDate))
    .slice(0, 4);
  const figure = page.getByRole('figure', { name: 'Recent Amazon EKS releases', exact: true });
  const releases = figure.locator('#landing-releases').getByRole('listitem');
  await expect(releases).toHaveCount(4);
  for (const { version, releaseDate } of newest) {
    const release = releases.filter({ has: page.getByText(version, { exact: true }) });
    await expect(release.locator('time')).toHaveAttribute('datetime', releaseDate);
  }

  const footer = page.getByRole('contentinfo');
  await followLandingAnchor(page, footer.getByRole('link', { name: 'About', exact: true }), 'about');
  await footer.getByRole('link', { name: 'Contact us', exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === `${projectPath}contact/` && url.hash === '');
  await expect(page.getByRole('heading', { name: /VenuMadhav Palugula/ })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Email me', exact: true })).toHaveAttribute(
    'href', 'mailto:info.venkube@gmail.com',
  );
  await expect(page.getByRole('link', { name: /Email a bug report/ })).toHaveAttribute(
    'href', 'mailto:info.venkube@gmail.com?subject=VenKube%20bug%20report',
  );
  await footer.getByRole('link', { name: 'Home', exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === projectPath && url.hash === '');
  await followLandingAnchor(page, footer.getByRole('link', { name: 'Tools', exact: true }), 'tools');
  await footer.getByRole('link', { name: 'Home', exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === projectPath && url.hash === '');

  const header = page.getByRole('banner');
  await followLandingAnchor(page, header.getByRole('link', { name: 'Tools', exact: true }), 'tools');
  await expect(matrixTool(page).getByRole('heading', { name: 'EKS Compatibility Matrix', exact: true })).toBeVisible();
  await matrixTool(page).getByRole('link', { name: 'Open Explorer', exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === `${projectPath}explorer/`);
  await expect(page.getByRole('heading', { name: explorerTitle, exact: true })).toBeVisible();
  await expect(page.locator('#cluster-results .component-row').first()).toBeVisible();
  await page.getByRole('button', { name: 'Dark mode', exact: true }).click();

  await header.getByRole('link', { name: 'Home', exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === projectPath && url.hash === '');
  await expect(page.getByRole('heading', { name: landingTitle, exact: true })).toBeVisible();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');

  await matrixTool(page).getByRole('link', { name: 'View full matrix', exact: true }).click();
  await expect(page).toHaveURL(url => (
    url.pathname === `${projectPath}explorer/` && url.searchParams.get('view') === 'matrix'
  ));
  await expect(page.getByRole('button', { name: 'Full matrix', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('#matrix-scroll thead .is-selected')).toContainText(`EKS ${snapshot.defaultEksVersion}`);
});

test('opens the explorer from the mobile landing without widening either page', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('./');
  await expect(page.getByRole('heading', { name: landingTitle, exact: true })).toBeVisible();
  await expectNoPageOverflow(page);

  await followLandingAnchor(page, page.getByRole('link', { name: 'Browse tools', exact: true }), 'tools');
  await matrixTool(page).getByRole('link', { name: 'Open Explorer', exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === `${projectPath}explorer/`);
  await expect(page.getByRole('combobox', { name: 'EKS version', exact: true })).toBeEnabled();
  await expectNoPageOverflow(page);

  await page.getByRole('button', { name: 'Full matrix', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Compatibility across published EKS versions' })).toBeVisible();
  await expectNoPageOverflow(page);
});

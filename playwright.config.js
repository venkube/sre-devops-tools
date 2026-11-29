import { defineConfig } from '@playwright/test';

const origin = 'http://127.0.0.1:4173';
const prefix = '/projects/eks-compatibility-explorer/';
const chromiumExecutable = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;

export default defineConfig({
  testDir: 'tests/browser',
  outputDir: 'work/browser-results',
  forbidOnly: Boolean(process.env.CI),
  workers: 2,
  reporter: 'list',
  use: {
    baseURL: `${origin}${prefix}`,
    browserName: 'chromium',
    viewport: { width: 1280, height: 900 },
    launchOptions: chromiumExecutable ? { executablePath: chromiumExecutable } : {},
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  webServer: {
    command: 'python3 scripts/build.py && python3 tests/browser/serve.py',
    url: `${origin}${prefix}`,
    timeout: 30_000,
  },
});

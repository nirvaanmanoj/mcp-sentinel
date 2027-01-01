import { defineConfig, devices } from '@playwright/test'

// Without E2E_COMPOSE, the tests run against a site that is already up, such as a deployment.
const local = Boolean(process.env.E2E_COMPOSE)

export default defineConfig({
  testDir: 'tests',
  fullyParallel: true,
  workers: 2,
  forbidOnly: Boolean(process.env.CI),
  // No retries: a security test that passes only sometimes has found something.
  retries: 0,
  timeout: 45_000,
  expect: { timeout: 10_000 },
  reporter: [['list'], ['html', { open: 'never' }]],
  use: {
    ...devices['Desktop Chrome'],
    baseURL: process.env.E2E_DASHBOARD_URL,
    screenshot: 'only-on-failure',
    // A trace would contain passwords and API keys.
    trace: 'off',
  },
  projects: [
    { name: 'main', testIgnore: 'restart.spec.ts' },
    // Replaces the containers, so nothing else may be running.
    ...(local ? [{ name: 'restart', testMatch: 'restart.spec.ts', dependencies: ['main'] }] : []),
  ],
  webServer: local
    ? {
        command: 'npx vite preview --outDir ../e2e/.dashboard --port 5183',
        cwd: '../frontend',
        url: 'http://localhost:5183',
        reuseExistingServer: false,
      }
    : undefined,
})

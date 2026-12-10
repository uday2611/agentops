import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  timeout: 45_000,
  use: {
    baseURL: process.env.AGENTOPS_E2E_URL || 'http://localhost:8080',
    launchOptions: {
      executablePath: process.env.AGENTOPS_BROWSER,
      args: process.env.AGENTOPS_VERIFY_3D ? ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] : [],
    },
  },
})

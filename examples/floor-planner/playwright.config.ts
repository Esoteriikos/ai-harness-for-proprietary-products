import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "test", testMatch: "*.browser.ts", reporter: "list",
  use: { baseURL: "http://127.0.0.1:5199", viewport: { width: 1280, height: 800 } },
  webServer: { command: "node dist/serve.js", env: { PORT: "5199" }, url: "http://127.0.0.1:5199", reuseExistingServer: false },
});

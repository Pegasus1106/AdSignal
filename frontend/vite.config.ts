import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import basicSsl from "@vitejs/plugin-basic-ssl";

// VITE_DEV_HTTPS=1 serves the dev server over HTTPS with a local self-signed certificate.
// Needed when Tag Assistant / Chrome upgrades 127.0.0.1 to https (ERR_SSL_PROTOCOL_ERROR).
const https = process.env.VITE_DEV_HTTPS === "1";

export default defineConfig({
  plugins: [react(), ...(https ? [basicSsl()] : [])],
  server: { host: "127.0.0.1", port: 5173, strictPort: true },
  test: { environment: "jsdom", include: ["src/**/*.test.ts"] },
} as never);

import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  base: "/",
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
  server: {
    proxy: {
      "/api": "http://127.0.0.1:7060",
      "/health": "http://127.0.0.1:7060",
      "/scheduler": "http://127.0.0.1:7060",
      "/ws": {
        target: "ws://127.0.0.1:7060",
        ws: true,
      },
    },
  },
  test: {
    testTimeout: 20000,
    exclude: ["node_modules/**", "dist/**", "e2e/**"],
  },
});

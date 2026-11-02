import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const daemon = "http://127.0.0.1:8765";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "/ws": { target: daemon, ws: true },
      "/api": { target: daemon },
    },
  },
  preview: {
    host: "127.0.0.1",
    port: 4173,
    strictPort: true,
    proxy: {
      "/ws": { target: daemon, ws: true },
      "/api": { target: daemon },
    },
  },
});

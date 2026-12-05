import { loadEnv } from "vite";
import type { UserConfig, UserConfigFnObject } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

/**
 * Dev proxy: the browser talks only to the Vite origin, so no CORS is needed and
 * the WebSocket handshake goes through the same host. Override the backend with
 * VITE_API_TARGET (see .env.example).
 */
const config: UserConfigFnObject = ({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const target = env.VITE_API_TARGET ?? "http://127.0.0.1:8000";

  const options: UserConfig = {
    plugins: [react(), tailwindcss()],
    server: {
      host: "127.0.0.1",
      port: 5173,
      strictPort: true,
      proxy: {
        "/api": { target, changeOrigin: true },
        "/healthz": { target, changeOrigin: true },
        "/readyz": { target, changeOrigin: true },
        "/ws": { target, changeOrigin: true, ws: true },
      },
    },
    build: {
      outDir: "dist",
      sourcemap: true,
    },
  };
  return options;
};

export default config;

// Vite/React setup and development proxy from frontend /api requests to FastAPI.

import { defineConfig } from "vite"
import react from "@vitejs/plugin-react"

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8001",
        changeOrigin: true,
        // Remove the frontend-only prefix before forwarding to FastAPI.
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
})

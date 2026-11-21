import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// API_TARGET lets a second checkout run its Flask server on another port.
const apiTarget = process.env.API_TARGET ?? 'http://localhost:5001'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: apiTarget,
        changeOrigin: true,
      },
    },
  },
})

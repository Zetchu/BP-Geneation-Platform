import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

// Backend port must match start.sh's BACKEND_PORT (8001 by default — a
// non-default port chosen to avoid colliding with other local projects).
// Override with BACKEND_PORT=... when launching Vite if the backend moves.
const BACKEND_PORT = process.env.BACKEND_PORT || '8001'

export default defineConfig({
  plugins: [react()],
  define: {
    // Polyfill process for libraries that expect Node.js environment
    'global': 'globalThis',
    'process.env.NODE_ENV': JSON.stringify(process.env.NODE_ENV || 'development'),
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    host: '0.0.0.0',         // Listen on all interfaces (external access)
    port: 5174,
    strictPort: true,
    // Allow the DDNS host + common tunnel domains. `true` would allow any host;
    // we keep it explicit for safety in dev.
    allowedHosts: [
      'localhost',
      '127.0.0.1',
      'benjbara.ddns.net',
      '.ts.net',                // Tailscale Funnel
      '.trycloudflare.com',     // Cloudflare quick tunnel
      '.ngrok-free.app',        // ngrok free
      '.ngrok.io',              // ngrok legacy
    ],
    proxy: {
      // All API requests + WebSocket go through Vite → backend on :$BACKEND_PORT.
      // Keeping everything on one port simplifies external exposure
      // (one port to forward / one tunnel to set up).
      '/api': {
        target: `http://127.0.0.1:${BACKEND_PORT}`,
        changeOrigin: true,
        secure: false,
        ws: true,                // proxy WebSocket upgrades for /api/v1/ws
      },
    },
  },
})

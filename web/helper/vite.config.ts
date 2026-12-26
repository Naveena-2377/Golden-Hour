// OWNER: M4. M4-07: precache shell; manifest + exceptions network-first (3 s) then cache; versioned packs cache-first (docs/02_ARCHITECTURE.md section 10).
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { VitePWA } from 'vite-plugin-pwa';

// DEV_HTTPS=1 serves the dev build over https with a local self-signed certificate (.dev-certs/), so a phone on the LAN gets
// a secure context (GPS and crypto.subtle for the pack check). Off by default.
import { existsSync, readFileSync } from 'fs';
const devHttps = process.env.DEV_HTTPS === '1' && existsSync('.dev-certs/cert.pem');
const httpsOpts = devHttps ? { key: readFileSync('.dev-certs/key.pem'), cert: readFileSync('.dev-certs/cert.pem') } : undefined;

export default defineConfig({
  // /v2 goes to the Golden Hour API on this laptop, so the phone talks to one origin (no CORS, no mixed content).
  server: { https: httpsOpts, proxy: { '/v1': { target: 'http://127.0.0.1:8000', changeOrigin: true }, '/v2': { target: 'http://127.0.0.1:8000', changeOrigin: true, ws: true } } },
  plugins: [
    react(),
    VitePWA({
      registerType: 'autoUpdate',
      manifest: { name: 'Golden Hour', short_name: 'Golden Hour', display: 'standalone', start_url: '/', theme_color: '#b00020', background_color: '#ffffff', icons: [{ src: 'icons/icon-192.png', sizes: '192x192', type: 'image/png' }, { src: 'icons/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'any maskable' }] },
      workbox: {
        globPatterns: ['**/*.{js,css,html,json,png,woff2}'],
        navigateFallback: '/index.html',
        // The Gap Map dashboard is served by the API at /gaps/. Without this, the phone app's service worker
        // answers navigations to /gaps/ with the phone app's index.html.
        navigateFallbackDenylist: [/^\/gaps(\/|$)/],
        runtimeCaching: [
          { urlPattern: /\/v1\/(packs\/[^/]+\/manifest|exceptions\/[^/]+)$/, handler: 'NetworkFirst', options: { cacheName: 'gh-live', networkTimeoutSeconds: 3, expiration: { maxEntries: 8 } } },
          { urlPattern: /\/v1\/packs\/[^/]+\/[^/]+$/, handler: 'CacheFirst', options: { cacheName: 'gh-packs', expiration: { maxEntries: 4 } } },
        ],
      },
    }),
  ],
});

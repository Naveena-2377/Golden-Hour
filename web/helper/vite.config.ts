// OWNER: M4. M4-07: precache shell; manifest + exceptions network-first (3 s) then cache; versioned packs cache-first (docs/02_ARCHITECTURE.md section 10).
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { VitePWA } from 'vite-plugin-pwa';

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: 'autoUpdate',
      manifest: { name: 'Golden Hour', short_name: 'Golden Hour', display: 'standalone', start_url: '/', theme_color: '#b00020', background_color: '#ffffff', icons: [{ src: 'icons/icon-192.png', sizes: '192x192', type: 'image/png' }, { src: 'icons/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'any maskable' }] },
      workbox: {
        globPatterns: ['**/*.{js,css,html,json,png,woff2}'],
        navigateFallback: '/index.html',
        runtimeCaching: [
          { urlPattern: /\/v1\/(packs\/[^/]+\/manifest|exceptions\/[^/]+)$/, handler: 'NetworkFirst', options: { cacheName: 'gh-live', networkTimeoutSeconds: 3, expiration: { maxEntries: 8 } } },
          { urlPattern: /\/v1\/packs\/[^/]+\/[^/]+$/, handler: 'CacheFirst', options: { cacheName: 'gh-packs', expiration: { maxEntries: 4 } } },
        ],
      },
    }),
  ],
});

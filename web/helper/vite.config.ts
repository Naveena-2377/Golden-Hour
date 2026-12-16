// OWNER: M4. TODO(M4-07): precache shell, runtime strategies per docs/02_ARCHITECTURE.md section 10.
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { VitePWA } from 'vite-plugin-pwa';

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: 'autoUpdate',
      manifest: { name: 'Golden Hour', short_name: 'Golden Hour', display: 'standalone', start_url: '/', theme_color: '#b00020', background_color: '#ffffff', icons: [] },
      workbox: { globPatterns: ['**/*.{js,css,html,json}'] },
    }),
  ],
});

import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

// `npm run dev` proxies /api to a running `marcarr serve`; `npm run build`
// writes ui/dist, which the FastAPI app serves.
const api = process.env.MARCARR_API || 'http://127.0.0.1:7470';

export default defineConfig({
  plugins: [react()],
  // Keep a single React when @marcarr/settings-kit has its own node_modules
  // (npm ci in the kit, or a file: dependency). Two copies make kit hooks
  // throw "Cannot read properties of null (reading 'useState')" on /settings.
  resolve: { dedupe: ['react', 'react-dom'] },
  server: {
    port: 5470,
    proxy: {
      '/api': {
        target: api,
        changeOrigin: true,
        // Marcarr refuses writes whose Origin is not its own host (cross-site
        // blocking), so the dev server presents the API's origin, not its own.
        configure: (proxy) => {
          proxy.on('proxyReq', (req) => {
            if (req.getHeader('origin')) req.setHeader('origin', new URL(api).origin);
          });
        },
      },
    },
  },
  build: { outDir: 'dist', emptyOutDir: true },
  test: { environment: 'jsdom', globals: false },
});

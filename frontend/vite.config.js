import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
export default defineConfig(function (_a) {
    var mode = _a.mode;
    var configDir = dirname(fileURLToPath(import.meta.url));
    var projectRoot = resolve(configDir, '..');
    var env = loadEnv(mode, projectRoot, '');
    var apiTarget = env.DASHBOARD_API_TARGET || 'http://127.0.0.1:8000';
    var internalKey = env.API_INTERNAL_KEY || '';
    return {
        plugins: [react()],
        server: {
            host: '0.0.0.0',
            port: 5173,
            strictPort: true,
            proxy: {
                '/api': {
                    target: apiTarget,
                    changeOrigin: true,
                    configure: function (proxy) {
                        proxy.on('proxyReq', function (proxyReq) {
                            // Development-only server-side key injection. Never expose API_INTERNAL_KEY
                            // through VITE_* variables or browser JavaScript.
                            if (internalKey)
                                proxyReq.setHeader('X-API-Key', internalKey);
                        });
                    },
                },
                '/health': {
                    target: apiTarget,
                    changeOrigin: true,
                },
            },
        },
        build: { sourcemap: false },
    };
});

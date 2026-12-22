import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

function resolveAllowedHosts(rawHosts?: string): string[] | true {
  const trimmed = (rawHosts || '').trim();
  if (trimmed === 'true' || trimmed === '*') {
    return true;
  }
  const extraHosts = trimmed
    .split(',')
    .map((host) => host.trim())
    .filter(Boolean);

  const hosts = ['.trycloudflare.com', ...extraHosts];
  return hosts.filter((host, index) => hosts.indexOf(host) === index);
}

export default defineConfig(({ mode }) => {
  const rootEnv = loadEnv(mode, '..', 'VITE_');
  const frontendEnv = loadEnv(mode, '.', 'VITE_');
  const allowedHosts = resolveAllowedHosts(
    frontendEnv.VITE_ALLOWED_HOSTS || rootEnv.VITE_ALLOWED_HOSTS
  );

  return {
    plugins: [react()],
    server: {
      port: 5173,
      allowedHosts,
      proxy: {
        '/api': {
          target: 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
        '/media': {
          target: 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
        '/sfx_cache': {
          target: 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
      },
    },
    preview: {
      port: 4173,
      allowedHosts,
    },
  };
});

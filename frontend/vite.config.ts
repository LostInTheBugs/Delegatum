/// <reference types="vitest/config" />
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import fs from 'fs'
import path from 'path'

function readVersion(): string {
  // Docker path
  if (fs.existsSync('/app/VERSION')) {
    return fs.readFileSync('/app/VERSION', 'utf8').trim();
  }
  // Local dev path
  const localPath = path.join(__dirname, '..', 'VERSION');
  if (fs.existsSync(localPath)) {
    return fs.readFileSync(localPath, 'utf8').trim();
  }
  return '0.0.0';
}

const VERSION = readVersion();

export default defineConfig({
  plugins: [react()],
  define: {
    __APP_VERSION__: JSON.stringify(VERSION),
  },
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://localhost:8005',
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    include: ['src/**/*.test.ts'],
  },
})

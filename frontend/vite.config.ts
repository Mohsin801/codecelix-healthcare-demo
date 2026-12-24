import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// If port 8000 is taken, start the backend on another one and set API_URL to match.
const backend = process.env.API_URL ?? 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Two pages: the clinic website, and the dashboard at /staff.
  build: { rolldownOptions: { input: ['index.html', 'staff/index.html'] } },
  server: {
    host: '127.0.0.1',
    proxy: { '/api': backend },
    fs: { allow: ['.', '../data'] }, // the landing page reads data/clinic.json
  },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
    setupFiles: 'src/test-setup.ts',
    maxWorkers: 1, // this laptop has 8 GB of RAM
  },
})

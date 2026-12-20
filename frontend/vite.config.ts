import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// In dev the console calls /api on its own origin and Vite forwards it to
// `qgen serve`. The Host header stays localhost, which the API accepts.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
})

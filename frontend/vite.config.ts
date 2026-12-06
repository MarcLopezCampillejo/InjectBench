import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig({
  devtools: {
    // Remove this `apply` property to enable devtools for build as well
    apply: 'serve',
  },
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { '@':path.resolve(import.meta.dirname, 'src') },
},
  server: {
    proxy: { '/api': 'http://localhost:8000' },
  },
})

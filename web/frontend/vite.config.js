import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// https://vite.dev/config/
export default defineConfig({
  plugins: [vue()],
  // `npm run dev` serves the page on its own port; the API stays with the bot
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
})

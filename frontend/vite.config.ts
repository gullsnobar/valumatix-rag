import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ command, mode }) => {
  // The API origin is compiled into the bundle, so a production build cannot run without it.
  if (command === 'build' && !loadEnv(mode, '.', 'VITE_').VITE_API_URL?.trim()) {
    throw new Error('Set VITE_API_URL to the backend URL, for example https://your-api.vercel.app.')
  }
  return {
    plugins: [react(), tailwindcss()],
    server: { port: 5173, strictPort: true },
  }
})

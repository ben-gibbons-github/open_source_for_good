import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import darkTheme from './scripts/darkTheme.ts'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), darkTheme()],
  build: {
    rolldownOptions: {
      input: ['index.html', 'logo-lab.html'],
    },
  },
  server: {
    port: 3210,
    strictPort: true,
    // the score multipliers are read from the server's shared file (server/src/shared/scoreMultipliers.ts), one level above the client
    fs: { allow: ['..'] },
  },
})

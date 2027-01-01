import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { loadEnv, type Plugin } from 'vite'
import { defineConfig } from 'vitest/config'

/** Let the built page run only its own code and talk only to the API. Development needs more. */
function contentSecurityPolicy(apiUrl: string): Plugin {
  const policy = [
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self'",
    `connect-src ${new URL(apiUrl).origin}`,
    "base-uri 'none'",
    "form-action 'none'",
  ].join('; ')
  return {
    name: 'content-security-policy',
    apply: 'build',
    transformIndexHtml: () => [
      {
        tag: 'meta',
        attrs: { 'http-equiv': 'Content-Security-Policy', content: policy },
        injectTo: 'head-prepend',
      },
    ],
  }
}

export default defineConfig(({ command, mode }) => {
  const apiUrl = process.env.VITE_API_URL ?? loadEnv(mode, process.cwd()).VITE_API_URL
  if (command === 'build' && !apiUrl) {
    throw new Error('Set VITE_API_URL to the address of the Sentinel backend, without a path.')
  }
  return {
    plugins: [react(), tailwindcss(), contentSecurityPolicy(apiUrl ?? 'http://localhost:8000')],
    server: { port: 5173, strictPort: true },
    preview: { port: 5173, strictPort: true },
    test: {
      environment: 'jsdom',
      setupFiles: './tests/setup.ts',
      include: ['tests/**/*.test.tsx'],
    },
  }
})

import { readFileSync } from 'node:fs'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'
import type { Plugin } from 'vite'

interface VercelHeaders { headers?: { headers: { key: string; value: string }[] }[] }

const loopback = new Set(['localhost', '127.0.0.1', '[::1]'])

/** Read the connect-src sources of the Content-Security-Policy header that Vercel serves. */
function vercelConnectSources(): string[] {
  const config = JSON.parse(readFileSync(new URL('./vercel.json', import.meta.url), 'utf8')) as VercelHeaders
  const policy = config.headers?.flatMap(({ headers }) => headers)
    .find(({ key }) => key.toLowerCase() === 'content-security-policy')?.value ?? ''
  const directive = policy.split(';').map((part) => part.trim().split(/\s+/))
    .find(([name]) => name === 'connect-src')
  return directive?.slice(1) ?? []
}

/**
 * Add the Content-Security-Policy as a meta tag with connect-src set to the API origin compiled
 * into the bundle, so `vite preview` and any static host enforce it too. On Vercel the header in
 * vercel.json applies as well and adds frame-ancestors, which a meta tag cannot set. The build
 * fails if that header does not allow the API origin, because the deployed app could not call it.
 */
function contentSecurityPolicy(apiUrl: string): Plugin {
  const api = new URL(apiUrl)
  if (!loopback.has(api.hostname) && !vercelConnectSources().includes(api.origin)) {
    throw new Error(`Add ${api.origin} to connect-src in the Content-Security-Policy header in frontend/vercel.json.`)
  }
  const policy = [
    "default-src 'self'",
    "script-src 'self'",
    // Motion animates with inline style attributes.
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self'",
    `connect-src 'self' ${api.origin}`,
    "base-uri 'self'",
    "form-action 'self'",
    "object-src 'none'",
  ].join('; ')
  return {
    name: 'policydesk-content-security-policy',
    apply: 'build',
    transformIndexHtml: () => [{
      tag: 'meta', attrs: { 'http-equiv': 'Content-Security-Policy', content: policy }, injectTo: 'head-prepend',
    }],
  }
}

export default defineConfig(({ command, mode }) => {
  // The API origin is compiled into the bundle, so a production build cannot run without it.
  const apiUrl = loadEnv(mode, '.', 'VITE_').VITE_API_URL?.trim()
  if (command === 'build' && !apiUrl) {
    throw new Error('Set VITE_API_URL to the backend URL, for example https://your-api.vercel.app.')
  }
  return {
    plugins: [react(), tailwindcss(), ...(command === 'build' && apiUrl ? [contentSecurityPolicy(apiUrl)] : [])],
    server: { port: 5173, strictPort: true },
  }
})

import tailwindcss from '@tailwindcss/vite'
import { SITE_DESCRIPTION } from './shared/site'

export default defineNuxtConfig({
  compatibilityDate: '2026-03-01',
  devtools: { enabled: false },
  ssr: true,
  css: ['~/assets/css/main.css', '~/assets/css/mpra-illustration.css'],
  vite: { plugins: [tailwindcss()] },
  runtimeConfig: {
    databaseUrl: process.env.NUXT_DATABASE_URL || 'http://192.168.4.101:22289/',
    catalogPath: process.env.NUXT_CATALOG_PATH || './data/catalog.json',
    catalogRefreshSeconds: 900,
  },
  app: { head: {
    htmlAttrs: { lang: 'en' }, title: 'OpenMPRA · Continuously updated MPRA database',
    meta: [{ name: 'description', content: SITE_DESCRIPTION }, { name: 'theme-color', content: '#fafbf8' }],
    link: [
      { rel: 'icon', type: 'image/x-icon', href: '/favicon.ico' },
      { rel: 'icon', type: 'image/png', sizes: '32x32', href: '/favicon-32x32.png' },
      { rel: 'icon', type: 'image/png', sizes: '16x16', href: '/favicon-16x16.png' },
      { rel: 'apple-touch-icon', sizes: '180x180', href: '/apple-touch-icon.png' },
      { rel: 'manifest', href: '/site.webmanifest' },
      { rel: 'preload', href: '/fonts/NebulaSans-Book.woff2', as: 'font', type: 'font/woff2', crossorigin: 'anonymous' },
    ],
  } },
  nitro: { preset: 'node-server', compressPublicAssets: true },
})

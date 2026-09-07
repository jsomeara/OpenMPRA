import { syncCatalog } from '../lib/catalog-sync.mjs'

export default defineNitroPlugin(nitro => {
  const config = useRuntimeConfig()
  let running = false
  let closed = false
  async function refresh() {
    if (running || closed) return
    running = true
    try { await syncCatalog({ databaseUrl: config.databaseUrl, catalogPath: config.catalogPath }) }
    catch (error) { console.error('[catalog] Refresh failed; retaining last successful snapshot:', error instanceof Error ? error.message : 'Unknown error') }
    finally { running = false }
  }
  const seconds = Number(config.catalogRefreshSeconds)
  const timer = setInterval(() => void refresh(), Math.max(60, Number.isFinite(seconds) ? seconds : 900) * 1000)
  timer.unref()
  void refresh()
  nitro.hooks.hook('close', () => { closed = true; clearInterval(timer) })
})

import { syncCatalog } from '../server/lib/catalog-sync.mjs'
await syncCatalog({ databaseUrl: process.env.NUXT_DATABASE_URL, catalogPath: process.env.NUXT_CATALOG_PATH })

import { mkdir, writeFile, rename } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'

function validateMetadata(record, experiment = false) {
  if (!record || typeof record !== 'object' || Array.isArray(record)) throw new Error('Metadata must be an object')
  const fields = experiment
    ? ['experiment_title', 'experiment_description', 'target_organism', 'biosample_id', 'perturbation', 'design_focus', 'assay_type', 'assay_type_other_details', 'assay_type_additional_details', 'reference_genome', 'region_of_interest', 'quality_control_description', 'agent_comments']
    : ['study_title', 'study_abstract', 'doi', 'publication_date']
  for (const field of fields) {
    if (record[field] == null) record[field] = null
    else if (typeof record[field] !== 'string') throw new Error(`Invalid metadata field: ${field}`)
  }
  if (experiment) {
    if (record.column_descriptions == null) record.column_descriptions = null
    else if (typeof record.column_descriptions !== 'object' || Array.isArray(record.column_descriptions) || Object.values(record.column_descriptions).some(v => typeof v !== 'string')) throw new Error('Invalid column dictionary')
  } else {
    for (const field of ['authors', 'links']) {
      if (record[field] == null) record[field] = null
      else if (!Array.isArray(record[field]) || record[field].some(v => typeof v !== 'string')) throw new Error(`Invalid metadata field: ${field}`)
    }
  }
  return record
}

export async function syncCatalog({ databaseUrl = 'http://192.168.4.101:22289/', catalogPath = 'data/catalog.json' } = {}) {
const origin = new URL(databaseUrl)
if (!origin.pathname.endsWith('/')) origin.pathname += '/'
const target = resolve(catalogPath)
async function request(path) {
  const r = await fetch(new URL(path, origin), { signal: AbortSignal.timeout(30000), redirect: 'error' })
  if (!r.ok) throw new Error(`HTTP ${r.status}: ${path}`)
  return r
}
async function entries(path) {
  const html = await (await request(path)).text()
  return [...html.matchAll(/href="([^"]+)"/g)].flatMap(m => {
    try {
      const value = decodeURIComponent(m[1])
      if (!value || value.startsWith('.') || /[\\?#\x00-\x1f]/.test(value) || value.slice(0, -1).includes('/') || value.startsWith('/')) return []
      return [value]
    } catch { return [] }
  })
}
const encode = path => path.split('/').map(encodeURIComponent).join('/')
async function rawFiles(path, depth = 0) {
  if (depth > 12) throw new Error('Raw directory nesting exceeds limit')
  const found = []
  for (const name of await entries(encode(path))) {
    if (name.endsWith('/')) found.push(...await rawFiles(path + name, depth + 1))
    else found.push(path + name)
  }
  return found
}
const ids = (await entries('')).filter(n => /^S[0-9][0-9A-Z]{7}\/$/.test(n)).map(n => n.slice(0, -1))
const studies = [], skipped = []
let cursor = 0
await Promise.all(Array.from({ length: 6 }, async () => {
  while (cursor < ids.length) {
    const id = ids[cursor++]
    try {
      const marker = await fetch(new URL(`${id}/finalized`, origin), { signal: AbortSignal.timeout(30000), redirect: 'error' })
      if (marker.status === 404) continue
      if (!marker.ok) throw new Error(`Finalization check failed: HTTP ${marker.status}`)
      await marker.arrayBuffer()
      const metadata = validateMetadata(await (await request(`${id}/metadata.json`)).json())
      if (metadata.study_id !== id) throw new Error('Study ID mismatch')
      const base = `${id}/processed_data/experiments/`
      const experiments = []
      for (const dir of (await entries(base)).filter(n => /^E[0-9][0-9A-Z]{7}\/$/.test(n))) {
        const e = validateMetadata(await (await request(`${base}${dir}metadata.json`)).json(), true)
        if (e.study_id !== id || e.experiment_id !== dir.slice(0, -1)) throw new Error('Experiment ID mismatch')
        experiments.push(e)
      }
      if (!experiments.length) throw new Error('No experiments')
      const raw_files = (await rawFiles(`${id}/raw_data/`)).map(p => p.slice(id.length + 10))
      studies.push({ ...metadata, experiments, raw_files })
      if (studies.length % 25 === 0) console.log(`Indexed ${studies.length}/${ids.length} studies`)
    } catch (error) { skipped.push({ study_id: id, reason: error.message }); console.warn(`Skipped ${id}: ${error.message}`) }
  }
}))
if (!studies.length) throw new Error('No finalized studies found; existing catalog preserved')
if (skipped.length) throw new Error(`${skipped.length} studies could not be indexed; existing catalog preserved. First failure: ${skipped[0].study_id}: ${skipped[0].reason}`)
studies.sort((a, b) => (b.publication_date || '').localeCompare(a.publication_date || '') || a.study_id.localeCompare(b.study_id))
await mkdir(dirname(target), { recursive: true })
await writeFile(`${target}.tmp`, JSON.stringify({ generated_at: new Date().toISOString(), studies, skipped }))
await rename(`${target}.tmp`, target)
console.log(`Catalog saved: ${studies.length} studies, ${studies.reduce((n, s) => n + s.experiments.length, 0)} experiments; ${skipped.length} skipped`)
return { studies: studies.length, generated_at: new Date().toISOString() }
}

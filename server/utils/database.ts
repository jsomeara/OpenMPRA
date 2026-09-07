import { readFile, stat } from 'node:fs/promises'
import { Readable } from 'node:stream'
import type { Catalog } from '../../shared/types'

let cached: Catalog | undefined
let modified = 0
export async function catalog(): Promise<Catalog> {
  try {
    const path = useRuntimeConfig().catalogPath
    const info = await stat(path)
    if (!cached || info.mtimeMs !== modified) {
      const next = JSON.parse(await readFile(path, 'utf8')) as Catalog
      if (!Array.isArray(next.studies)) throw new Error('Invalid catalog')
      cached = next
      modified = info.mtimeMs
    }
    return cached
  } catch { throw createError({ statusCode: 503, statusMessage: 'The study catalog is unavailable. Please try again later.' }) }
}
export async function findStudy(id: string | undefined) {
  if (!id || !/^S[0-9][0-9A-Z]{7}$/.test(id)) throw createError({ statusCode: 404, statusMessage: 'Study not found' })
  const study = (await catalog()).studies.find(s => s.study_id === id)
  if (!study) throw createError({ statusCode: 404, statusMessage: 'Study not found' })
  return study
}
export async function findExperiment(sid: string | undefined, eid: string | undefined) {
  const study = await findStudy(sid)
  const experiment = study.experiments.find(e => e.experiment_id === eid)
  if (!experiment) throw createError({ statusCode: 404, statusMessage: 'Experiment not found' })
  return { study, experiment }
}
export function tablePath(sid: string, eid: string) { return `${sid}/processed_data/experiments/${eid}/table.csv` }
export async function upstream(path: string, signal?: AbortSignal) {
  // Only call with catalog-validated paths. Never accept user-supplied origins.
  if (path.split('/').some(p => !p || p === '.' || p === '..' || /[\\\x00-\x1f]/.test(p))) throw createError({ statusCode: 400, statusMessage: 'Invalid file path' })
  const base = useRuntimeConfig().databaseUrl.replace(/\/?$/, '/')
  try {
    const response = await fetch(new URL(path.split('/').map(encodeURIComponent).join('/'), base), {
      signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(600000)]) : AbortSignal.timeout(600000), redirect: 'error',
    })
    if (!response.ok || !response.body) throw new Error('Unavailable')
    return response
  } catch { throw createError({ statusCode: 502, statusMessage: 'The data file is temporarily unavailable. Please try again.' }) }
}
export const nodeBody = (response: Response) => Readable.fromWeb(response.body as Parameters<typeof Readable.fromWeb>[0])

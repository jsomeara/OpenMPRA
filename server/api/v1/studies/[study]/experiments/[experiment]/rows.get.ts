import { csvRows, rowMatches } from '~~/server/utils/table'

let active = 0
export default defineEventHandler(async event => {
  const { study, experiment } = await findExperiment(getRouterParam(event, 'study'), getRouterParam(event, 'experiment'))
  const query = getQuery(event)
  for (const key of ['q', 'column', 'op', 'value', 'page']) {
    if (query[key] !== undefined && (typeof query[key] !== 'string' || String(query[key]).length > 200)) throw createError({ statusCode: 400, statusMessage: `Invalid ${key}; supply a single value of at most 200 characters` })
  }
  const page = Number(query.page || 1)
  if (!Number.isSafeInteger(page) || page < 1 || page > 10000) throw createError({ statusCode: 400, statusMessage: 'Invalid page' })
  const filter = { q: String(query.q || '').slice(0, 200), column: String(query.column || ''), op: String(query.op || 'contains'), value: String(query.value || '').slice(0, 200) }
  if (!['contains', 'eq', 'gte', 'lte'].includes(filter.op)) throw createError({ statusCode: 400, statusMessage: 'Invalid filter operator' })
  if (['gte', 'lte'].includes(filter.op) && filter.value && !Number.isFinite(Number(filter.value))) throw createError({ statusCode: 400, statusMessage: 'Enter a numeric filter value' })
  if (active >= 4) throw createError({ statusCode: 429, statusMessage: 'Table readers are busy. Please try again shortly.' })
  active++
  let released = false
  const release = () => { if (!released) { active--; released = true } }
  const controller = new AbortController()
  let scanTimedOut = false
  const timer = setTimeout(() => { scanTimedOut = true; controller.abort() }, 60000)
  event.node.res.on('close', () => { controller.abort(); clearTimeout(timer); release() })
  try {
    let columns: string[] = []
    const parser = csvRows(nodeBody(await upstream(tablePath(study.study_id, experiment.experiment_id), controller.signal)), headers => { columns = headers })
    const iterator = parser[Symbol.asyncIterator]()
    const first = await iterator.next()
    if (filter.column && !columns.includes(filter.column)) { parser.destroy(); throw createError({ statusCode: 400, statusMessage: 'Unknown column' }) }
    async function* matching() {
      try {
        if (!first.done && rowMatches(first.value, filter)) yield first.value as Record<string, string>
        while (true) { const next = await iterator.next(); if (next.done) break; if (rowMatches(next.value, filter)) yield next.value as Record<string, string> }
      } finally { parser.destroy(); controller.abort(); clearTimeout(timer); release() }
    }
    const rows: Record<string, string>[] = []
    const offset = (page - 1) * 50
    let matched = 0, hasMore = false
    for await (const row of matching()) {
      if (matched++ < offset) continue
      if (rows.length === 50) { hasMore = true; break }
      rows.push(row)
    }
    return { columns, rows, page, pageSize: 50, hasMore }
  } catch (error) {
    clearTimeout(timer); release(); controller.abort()
    if (scanTimedOut) throw createError({ statusCode: 504, statusMessage: 'Table scan timed out. Download the processed CSV for local analysis.' })
    if (isError(error)) throw error
    throw createError({ statusCode: 502, statusMessage: 'The source table could not be read.' })
  }
})

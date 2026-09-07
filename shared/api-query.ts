import type { Study } from './types'
import { matchingExperiments, type Filters } from './catalog'

export function parseApiQuery(query: Record<string, unknown>) {
  const string = (key: string, fallback = '') => {
    const value = query[key]
    if (value === undefined) return fallback
    if (typeof value !== 'string' || value.length > 200) throw new Error(`Invalid ${key}; use a single string of at most 200 characters`)
    return value
  }
  const integer = (key: string, fallback: number, max: number) => {
    const value = string(key, String(fallback))
    if (!/^\d+$/.test(value) || Number(value) < 1 || Number(value) > max) throw new Error(`${key} must be an integer from 1 to ${max}`)
    return Number(value)
  }
  const sort = string('sort', 'newest')
  if (!['newest', 'oldest', 'title', 'experiments'].includes(sort)) throw new Error('Invalid sort; use newest, oldest, title, or experiments')
  const filters: Filters = Object.fromEntries(['q', 'assay', 'organism', 'genome', 'focus', 'biosample', 'year'].map(k => [k, string(k)]))
  return { filters, page: integer('page', 1, 100000), limit: integer('limit', 25, 100), sort }
}
export function queryStudies(studies: Study[], query: ReturnType<typeof parseApiQuery>) {
  const found = studies.map(study => ({ study, experiments: matchingExperiments(study, query.filters) })).filter(s => s.experiments.length)
  found.sort((a, b) => {
    let order = 0
    if (query.sort === 'title') order = (a.study.study_title || a.study.study_id).localeCompare(b.study.study_title || b.study.study_id)
    else if (query.sort === 'experiments') order = b.experiments.length - a.experiments.length
    else if (query.sort === 'oldest') order = (a.study.publication_date || '9999').localeCompare(b.study.publication_date || '9999')
    else order = (b.study.publication_date || '').localeCompare(a.study.publication_date || '')
    return order || a.study.study_id.localeCompare(b.study.study_id)
  })
  return found
}
export function paginate<T>(rows: T[], page: number, limit: number) {
  return { data: rows.slice((page - 1) * limit, page * limit), pagination: { page, limit, total: rows.length, pages: Math.ceil(rows.length / limit), has_more: page * limit < rows.length } }
}

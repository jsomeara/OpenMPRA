import { parse } from 'csv-parse'
import type { Readable } from 'node:stream'

export interface RowFilter { q: string; column: string; op: string; value: string }
export function rowMatches(row: Record<string, string>, filter: RowFilter) {
  if (filter.q && !Object.values(row).some(v => v.toLowerCase().includes(filter.q.toLowerCase()))) return false
  if (!filter.column || !filter.value) return true
  const value = row[filter.column] ?? ''
  if (filter.op === 'contains') return value.toLowerCase().includes(filter.value.toLowerCase())
  if (filter.op === 'eq') return value === filter.value
  if (!value.trim() || !Number.isFinite(Number(value)) || !Number.isFinite(Number(filter.value))) return false
  if (filter.op === 'gte') return Number(value) >= Number(filter.value)
  if (filter.op === 'lte') return Number(value) <= Number(filter.value)
  return false
}
export function csvRows(source: Readable, onColumns?: (columns: string[]) => void) {
  const parser = parse({ columns: (columns: string[]) => {
    if (columns.some(c => !c.trim()) || new Set(columns).size !== columns.length) throw new Error('CSV headers must be nonempty and unique')
    onColumns?.(columns)
    return columns
  }, bom: true, skip_empty_lines: true, max_record_size: 8 * 1024 * 1024 })
  source.on('error', error => parser.destroy(error))
  parser.on('close', () => source.destroy())
  return source.pipe(parser)
}

import type { H3Event } from 'h3'
import { parseApiQuery } from '../../shared/api-query'
export function apiQuery(event: H3Event) {
  try { return parseApiQuery(getQuery(event)) }
  catch (error) { throw createError({ statusCode: 400, statusMessage: error instanceof Error ? error.message : 'Invalid query parameters' }) }
}

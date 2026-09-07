import { test } from 'node:test'
import assert from 'node:assert/strict'
import { parseApiQuery, queryStudies, paginate } from '../shared/api-query'
import { OPENAPI, API_ENDPOINTS } from '../shared/api-contract'
import type { Study, Experiment } from '../shared/types'

test('public API parameters have bounded pagination and reject malformed or repeated values', () => {
  assert.deepEqual(parseApiQuery({}).page, 1)
  assert.equal(parseApiQuery({}).limit, 25)
  for (const query of [{ page: '0' }, { page: '1.5' }, { page: 'NaN' }, { limit: '101' }, { q: ['a', 'b'] }, { sort: 'no' }, { q: 'x'.repeat(201) }]) assert.throws(() => parseApiQuery(query))
})
test('API facets operate within an experiment and pagination follows stable study order', () => {
  const study = (id: string, experiments: Partial<Experiment>[]) => ({ study_id: id, study_title: 'Example', publication_date: '2025', experiments } as Study)
  const studies = [study('S00000002', [{ assay_type: 'A', target_organism: 'mouse' }]), study('S00000001', [{ assay_type: 'A', target_organism: 'human' }, { assay_type: 'B', target_organism: 'mouse' }])]
  const mixed = queryStudies(studies, parseApiQuery({ assay: 'A', organism: 'mouse' }))
  assert.deepEqual(mixed.map(s => s.study.study_id), ['S00000002'])
  const ordered = queryStudies(studies, parseApiQuery({}))
  assert.equal(paginate(ordered, 1, 1).data[0]?.study.study_id, 'S00000001')
  assert.equal(paginate(ordered, 2, 1).pagination.has_more, false)
  assert.deepEqual(paginate(ordered, 3, 1).data, [])
})
test('OpenAPI documents public endpoints and every schema reference resolves', () => {
  assert.equal(Object.keys(OPENAPI.paths).length, API_ENDPOINTS.length)
  const json = JSON.stringify(OPENAPI)
  for (const match of json.matchAll(/"\$ref":"#\/components\/schemas\/([^"]+)"/g)) assert.ok(match[1]! in OPENAPI.components.schemas, match[1])
  assert.ok(!json.includes('full_text'))
  assert.equal(OPENAPI.servers[0]?.url, 'https://mpra.johnomeara.com/api/v1')
})

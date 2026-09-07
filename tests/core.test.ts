import { test } from 'node:test'
import assert from 'node:assert/strict'
import { Readable } from 'node:stream'
import { matchingExperiments, safeLink } from '../shared/catalog'
import type { Experiment, Study } from '../shared/types'
import { csvRows, rowMatches } from '../server/utils/table'

test('facets must match the same experiment; search includes publication and experiment context', () => {
  const study = { study_id: 'S00000001', study_title: 'Skin enhancer discovery', authors: ['Researcher One'], publication_date: '2025', experiments: [
    { experiment_id: 'E00000001', assay_type: 'Integrated lentiMPRA', target_organism: 'NCBITaxon:9606', biosample_id: 'CL:1' },
    { experiment_id: 'E00000002', assay_type: 'Standard STARR-seq', target_organism: 'NCBITaxon:10090', biosample_id: 'CL:2' },
  ] as Experiment[] } as Study
  assert.equal(matchingExperiments(study, { assay: 'Standard STARR-seq', organism: 'NCBITaxon:9606' }).length, 0)
  assert.equal(matchingExperiments(study, { q: 'skin human researcher', year: '2025' }).length, 1)
  assert.equal(matchingExperiments(study, { biosample: 'CL:2' })[0]?.experiment_id, 'E00000002')
  assert.equal(matchingExperiments(study, { q: 'not-present' }).length, 0)
})
test('numeric filtering excludes missing/nonfinite values and preserves exact text semantics', () => {
  const filter = { q: '', column: 'fdr', op: 'lte', value: '0.05' }
  for (const value of ['', ' ', 'NA', 'Infinity', 'abc']) assert.equal(rowMatches({ fdr: value }, filter), false)
  for (const value of ['0', '0.05', '1e-4']) assert.equal(rowMatches({ fdr: value }, filter), true)
  assert.equal(rowMatches({ fdr: '0.06' }, filter), false)
  assert.equal(rowMatches({ gene: 'IRF6', effect: '-2.1' }, { q: 'irf6', column: 'effect', op: 'gte', value: '-3' }), true)
  assert.equal(rowMatches({ id: '001' }, { q: '', column: 'id', op: 'eq', value: '1' }), false)
})
test('CSV parser handles BOM, commas, multiline cells, escaped quotes and scientific strings', async () => {
  const rows = []
  for await (const row of csvRows(Readable.from(['\uFEFFid,note,p\r\n001,"first, line\nsecond ""quoted"" line",1e-8\r\n']))) rows.push(row)
  assert.deepEqual(rows, [{ id: '001', note: 'first, line\nsecond "quoted" line', p: '1e-8' }])
})
test('publication links permit only HTTP and HTTPS', () => {
  assert.equal(safeLink('javascript:alert(1)'), false)
  assert.equal(safeLink('https://doi.org/10.123/test'), true)
  assert.equal(safeLink('/relative'), false)
})
test('header-only tables retain their actual headers; duplicate headers fail instead of discarding data', async () => {
  let headers: string[] = []
  for await (const _row of csvRows(Readable.from(['id,activity\n']), value => { headers = value })) { /* No data rows. */ }
  assert.deepEqual(headers, ['id', 'activity'])
  await assert.rejects(async () => { for await (const _row of csvRows(Readable.from(['id,id\n1,2\n']))) { /* Must fail. */ } }, /unique/)
})

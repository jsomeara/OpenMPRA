import test from 'node:test'
import assert from 'node:assert/strict'
import { databaseCitations, CITATION_FORMATS } from '../shared/citations'

test('database citation formats retain authorship, URL, and access date without invented publication details', () => {
  const citations = databaseCitations('2026-09-08')
  assert.deepEqual(Object.keys(citations), [...CITATION_FORMATS])
  for (const value of Object.values(citations)) {
    assert.ok(value.includes('https://mpra.johnomeara.com'))
    assert.ok(!/placeholder|technical report|doi|journal/i.test(value))
  }
  assert.ok(citations['Plain text'].includes("O'Meara, John S."))
  assert.ok(citations.BibTeX.includes('urldate = {2026-09-08}'))
  assert.ok(citations.RIS.includes("AU  - O'Meara, John S."))
  assert.ok(citations.RIS.endsWith('ER  -'))
  const csl = JSON.parse(citations['CSL-JSON'])
  assert.deepEqual(csl.author, [{ family: "O'Meara", given: 'John S.' }])
  assert.deepEqual(csl.accessed['date-parts'], [[2026, 9, 8]])
  assert.equal(csl.issued, undefined)
})

test('citation dates reject missing, malformed and impossible values', () => {
  for (const value of ['', '2026-02-30', '2026-13-01', '2026-9-8', 'not a date']) assert.throws(() => databaseCitations(value))
  assert.doesNotThrow(() => databaseCitations('2024-02-29'))
})

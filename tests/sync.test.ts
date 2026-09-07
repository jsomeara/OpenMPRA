import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { syncCatalog } from '../server/lib/catalog-sync.mjs'

test('refresh discovers additions, edits, removals and preserves the snapshot on failure', async t => {
  const dir = await mkdtemp(join(tmpdir(), 'openmpra-sync-test-'))
  const path = join(dir, 'catalog.json')
  let ids = ['S00000001']
  let title = 'Original study'
  let failing = false
  let finalized = true
  const links = (names: string[]) => names.map(n => `<a href="${n}">${n}</a>`).join('\n')
  const server = createServer((req, res) => {
    if (failing && req.url?.endsWith('metadata.json')) { res.writeHead(503).end(); return }
    if (req.url === '/') { res.end(links([...ids.map(i => `${i}/`), '../', '%2e%2e/', 'https://evil.test/'])); return }
    if (req.url?.endsWith('/finalized')) { res.writeHead(finalized ? 200 : 404).end(); return }
    if (req.url?.endsWith('/processed_data/experiments/')) { res.end(links(['E00000001/'])); return }
    if (req.url?.endsWith('/raw_data/')) { res.end(links(['source%20file.csv', 'nested/', '../', '%2e%2e%2fsecret'])); return }
    if (req.url?.endsWith('/raw_data/nested/')) { res.end(links(['input.csv'])); return }
    if (req.url?.endsWith('metadata.json')) {
      const id = req.url.split('/')[1]
      res.setHeader('content-type', 'application/json')
      res.end(JSON.stringify(req.url.includes('/experiments/') ? { study_id: id, experiment_id: 'E00000001', experiment_title: 'Experiment' } : { study_id: id, study_title: title, publication_date: '2025' })); return
    }
    res.writeHead(404).end()
  })
  await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve))
  t.after(async () => { await new Promise<void>(resolve => server.close(() => resolve())); await rm(dir, { recursive: true, force: true }) })
  const address = server.address() as { port: number }
  const options = { databaseUrl: `http://127.0.0.1:${address.port}/`, catalogPath: path }
  await syncCatalog(options)
  let catalog = JSON.parse(await readFile(path, 'utf8'))
  assert.equal(catalog.studies.length, 1)
  assert.deepEqual(catalog.studies[0].raw_files, ['source file.csv', 'nested/input.csv'])
  title = 'Edited study'; ids.push('S00000002')
  await syncCatalog(options)
  catalog = JSON.parse(await readFile(path, 'utf8'))
  assert.equal(catalog.studies.length, 2)
  assert.equal(catalog.studies[0].study_title, 'Edited study')
  ids = ['S00000002']
  await syncCatalog(options)
  catalog = JSON.parse(await readFile(path, 'utf8'))
  assert.deepEqual(catalog.studies.map((s: StudyRecord) => s.study_id), ['S00000002'])
  const good = await readFile(path, 'utf8')
  failing = true
  await assert.rejects(syncCatalog(options), /existing catalog preserved/)
  assert.equal(await readFile(path, 'utf8'), good)
  failing = false; finalized = false
  await assert.rejects(syncCatalog(options), /No finalized studies/)
  assert.equal(await readFile(path, 'utf8'), good)
})
type StudyRecord = { study_id: string }

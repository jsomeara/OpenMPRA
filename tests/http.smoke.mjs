import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { mkdtemp, writeFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { execFile } from 'node:child_process'
import { promisify } from 'node:util'

const base = process.env.TEST_BASE_URL || 'http://localhost:3000'
const origin = process.env.NUXT_DATABASE_URL || 'http://192.168.4.101:22289/'
const canonical = 'https://mpra.johnomeara.com'
const sid = 'S01W08WW3', eid = 'E0BH5W6AR'
const prefix = `/api/v1/studies/${sid}/experiments/${eid}`
const request = (path, options = {}) => fetch(`${base}${path}`, { signal: AbortSignal.timeout(120000), ...options })
async function json(path) { const response = await request(path); assert.equal(response.status, 200, path); return response.json() }
const info = await json('/api/v1/')
assert.ok(info.study_count > 0)
assert.equal(info.base_url, `${canonical}/api/v1/`)
const study = await json(`/api/v1/studies/${sid}`)
const detail = await json(prefix)
assert.equal(detail.experiment.experiment_id, eid)
for (const path of ['/', '/?q=keratinocyte', '/api-docs', '/about', `/studies/${sid}`, `/studies/${sid}/experiments/${eid}`]) {
  const response = await request(path, { headers: { 'User-Agent': 'Googlebot' } })
  assert.equal(response.status, 200, path)
  const html = await response.text()
  assert.ok(html.includes('OpenMPRA'))
  assert.ok(!html.includes('192.168.4.101'), 'private origin must not appear in HTML')
  assert.ok(!/Browse the atlas|Small sequences|From publication to possibility|Catalog updated|Add to export|Download original/.test(html))
  assert.ok(html.includes('name="description"'))
  assert.ok(html.includes('nuxt-loading-indicator'))
  assert.ok(html.includes(`rel="canonical" href="${canonical}${path.split('?')[0]}"`))
  assert.ok(html.includes('https://github.com/jsomeara/OpenMPRA/'))
  assert.ok(html.includes('Citation'))
  assert.ok(html.includes('BibTeX') && html.includes('CSL-JSON') && html.includes('RIS'))
  assert.ok(html.includes('Access date'))
  assert.ok(!html.includes('Placeholder citation'))
  assert.ok(html.includes('Cite the OpenMPRA database.'))
  assert.ok(!html.includes('Cite the OpenMPRA database by John S. O\'Meara.'))
  assert.ok(!html.includes('This citation describes the online database'))
  if (path.includes('?')) assert.ok(html.includes('noindex, follow'))
  if (path.startsWith('/studies/')) {
    const title = path.includes('/experiments/') ? detail.experiment.experiment_title : study.study_title
    assert.ok(html.includes(`<title>${title} · OpenMPRA</title>`))
    assert.ok(html.includes(`property="og:title" content="${title}"`))
    assert.ok(html.includes(`name="twitter:title" content="${title}"`))
    assert.ok(html.includes(title), 'record content is available without JavaScript')
    assert.ok(!html.includes('?text=1'))
  }
  if (path.includes('/experiments/')) {
    assert.ok(html.includes('not standardized'))
    assert.ok(html.includes('column-label'))
    assert.ok(!/<th[^>]+title=/.test(html), 'headers must use custom tooltips')
    assert.ok(html.includes('Column dictionary'))
  }
  console.log(`Page and Googlebot SEO OK: ${path}`)
}
for (const asset of ['/favicon.ico', '/favicon-32x32.png', '/favicon-16x16.png', '/apple-touch-icon.png', '/android-chrome-192x192.png', '/android-chrome-512x512.png', '/fonts/NebulaSans-Book.woff2', '/fonts/NebulaSans-Semibold.woff2', '/fonts/license.txt']) {
  const response = await request(asset)
  assert.equal(response.status, 200, asset)
  assert.ok((await response.arrayBuffer()).byteLength > 0)
}
assert.equal((await json('/site.webmanifest')).name, 'OpenMPRA')
const robots = await (await request('/robots.txt')).text()
assert.ok(robots.includes(`Sitemap: ${canonical}/sitemap.xml`))
assert.ok(!robots.includes('Disallow: /\n'))
const sitemap = await (await request('/sitemap.xml')).text()
assert.ok(sitemap.includes(`${canonical}/studies/${sid}/experiments/${eid}`))
assert.ok(!sitemap.includes('<lastmod>'))
const openapi = await json('/api/v1/openapi.json')
assert.equal(openapi.openapi, '3.1.0')
assert.equal(openapi.servers[0].url, `${canonical}/api/v1`)
for (const operation of Object.values(openapi.paths)) assert.ok(operation.get.responses['200'])
console.log('Font, favicon, robots, sitemap and OpenAPI checks passed.')

const studies1 = await json('/api/v1/studies?limit=2')
const studies2 = await json('/api/v1/studies?limit=2&page=2')
assert.equal(studies1.data.length, 2)
assert.equal(studies1.pagination.total, info.study_count)
assert.ok(studies1.data.every(a => !studies2.data.some(b => b.study_id === a.study_id)))
const experiments = await json('/api/v1/experiments?organism=NCBITaxon%3A9606&focus=Variant-focused&limit=5')
assert.ok(experiments.data.length)
assert.ok(experiments.data.every(e => e.target_organism === 'NCBITaxon:9606' && e.design_focus === 'Variant-focused'))
const first = await json(`${prefix}/rows`)
const second = await json(`${prefix}/rows?page=2`)
assert.equal(first.rows.length, 50)
assert.notDeepEqual(first.rows[0], second.rows[0])
const filtered = await json(`${prefix}/rows?column=d0_allelic_fdr&op=lte&value=0.05`)
assert.ok(filtered.rows.length)
assert.ok(filtered.rows.every(row => row.d0_allelic_fdr.trim() && Number(row.d0_allelic_fdr) <= 0.05))
for (const path of ['/api/v1/studies?limit=101', '/api/v1/studies?page=0', '/api/v1/experiments?sort=invalid', `${prefix}/rows?column=not_a_column`, `${prefix}/rows?q=a&q=b`]) {
  assert.equal((await request(path)).status, 400, path)
}
for (const path of ['/search', '/export', '/api/export', `/api/files/${sid}?text=1`, `/api/v1/studies/${sid}/full_text.txt`, `/api/v1/studies/${sid}/raw?file=..%2Ffull_text.txt`, `/api/v1/studies/${sid}/raw?file=https%3A%2F%2Fevil.test`]) {
  assert.equal((await request(path)).status, 404, path)
}
const cors = await request('/api/v1/studies', { method: 'OPTIONS', headers: { Origin: 'https://example.org', 'Access-Control-Request-Method': 'GET' } })
assert.equal(cors.status, 204)
assert.equal(cors.headers.get('access-control-allow-origin'), '*')
assert.equal((await request('/api/v1/studies', { method: 'POST' })).status, 405)
assert.equal((await request('/api/v1/studies')).headers.get('x-robots-tag'), 'noindex, nofollow')
console.log('API search, pagination, filters, CORS, removed routes, and path validation passed.')

async function digest(response) {
  assert.equal(response.status, 200)
  const hash = createHash('sha256')
  for await (const chunk of response.body) hash.update(chunk)
  return hash.digest('hex')
}
assert.equal(await digest(await request(`${prefix}/table.csv`)), await digest(await fetch(`${origin}${sid}/processed_data/experiments/${eid}/table.csv`)))
const rawStudy = await json('/api/v1/studies/S7OGDAMGE')
const files = await json('/api/v1/studies/S7OGDAMGE/raw-files')
assert.equal(files.files.length, rawStudy.raw_files.length)
const dir = await mkdtemp(join(tmpdir(), 'openmpra-http-test-'))
try {
  const response = await request('/api/v1/studies/S7OGDAMGE/raw.zip')
  assert.equal(response.status, 200)
  const zip = join(dir, 'raw.zip')
  await writeFile(zip, Buffer.from(await response.arrayBuffer()))
  const exec = promisify(execFile)
  await exec('unzip', ['-t', zip])
  const listing = await exec('unzip', ['-Z1', zip])
  assert.deepEqual(listing.stdout.trim().split('\n').sort(), rawStudy.raw_files.map(f => `S7OGDAMGE/raw_data/${f}`).sort())
  for (const file of files.files) {
    const expected = await digest(await fetch(`${origin}S7OGDAMGE/raw_data/${file.name.split('/').map(encodeURIComponent).join('/')}`))
    assert.equal(await digest(await request(file.download_url)), expected)
    const zipped = await exec('unzip', ['-p', zip, `S7OGDAMGE/raw_data/${file.name}`], { encoding: 'buffer', maxBuffer: 16 * 1024 * 1024 })
    assert.equal(createHash('sha256').update(zipped.stdout).digest('hex'), expected)
  }
} finally { await rm(dir, { recursive: true, force: true }) }
console.log('Downloads passed: processed CSV checksum, raw-file checksums, raw ZIP contents and integrity.')
console.log('All HTTP smoke checks passed.')

import { SITE_URL } from '../../shared/site'
export default defineEventHandler(async event => {
  const studies = (await catalog()).studies
  const paths = ['/', '/about', '/api-docs', ...studies.flatMap(s => [`/studies/${s.study_id}`, ...s.experiments.map(e => `/studies/${s.study_id}/experiments/${e.experiment_id}`)])]
  setHeader(event, 'Content-Type', 'application/xml; charset=utf-8')
  setHeader(event, 'Cache-Control', 'public, max-age=300')
  // Index refresh times are not publication/edit timestamps. Do not invent lastmod.
  return `<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">${paths.map(path => `<url><loc>${SITE_URL}${path}</loc></url>`).join('')}</urlset>`
})

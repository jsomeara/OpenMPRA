import { SITE_URL } from '../../../shared/site'
export default defineEventHandler(async () => {
  const data = await catalog()
  return { name: 'OpenMPRA API', version: '1', base_url: `${SITE_URL}/api/v1/`, documentation_url: `${SITE_URL}/api-docs`, openapi_url: `${SITE_URL}/api/v1/openapi.json`, study_count: data.studies.length, experiment_count: data.studies.reduce((n, s) => n + s.experiments.length, 0) }
})

import { SITE_URL } from './site'

export const API_ENDPOINTS = [
  { path: '/', id: 'getApi', summary: 'API information and database counts', response: 'ApiInfo' },
  { path: '/studies', id: 'listStudies', summary: 'Search and paginate study summaries', response: 'StudyList' },
  { path: '/experiments', id: 'listExperiments', summary: 'Search and paginate experiment metadata', response: 'ExperimentList' },
  { path: '/studies/{study}', id: 'getStudy', summary: 'Study metadata, experiments, and raw-file names', response: 'Study' },
  { path: '/studies/{study}/experiments/{experiment}', id: 'getExperiment', summary: 'Parent study and complete experiment metadata', response: 'ExperimentDetail' },
  { path: '/studies/{study}/experiments/{experiment}/rows', id: 'getRows', summary: 'Read and filter a processed table, 50 rows at a time', response: 'Rows' },
  { path: '/studies/{study}/experiments/{experiment}/table.csv', id: 'getProcessedTable', summary: 'Download the complete processed CSV, with unchanged values', response: 'csv' },
  { path: '/studies/{study}/raw-files', id: 'listRawFiles', summary: 'List retained raw files and their download URLs', response: 'RawFiles' },
  { path: '/studies/{study}/raw', id: 'getRawFile', summary: 'Download one retained raw file using the file query parameter', response: 'binary' },
  { path: '/studies/{study}/raw.zip', id: 'getRawZip', summary: 'Download all retained raw files as a ZIP with nested folders preserved', response: 'zip' },
] as const

const nullableString = { type: ['string', 'null'] }
const ref = (name: string) => ({ $ref: `#/components/schemas/${name}` })
const array = (items: object) => ({ type: 'array', items })
const object = (properties: Record<string, object>, required = Object.keys(properties)) => ({ type: 'object', properties, required })
const experiment = object({ study_id: { type: 'string' }, experiment_id: { type: 'string' }, ...Object.fromEntries(['experiment_title', 'experiment_description', 'target_organism', 'biosample_id', 'perturbation', 'design_focus', 'assay_type', 'assay_type_other_details', 'assay_type_additional_details', 'reference_genome', 'region_of_interest', 'quality_control_description', 'agent_comments'].map(k => [k, nullableString])), column_descriptions: { type: ['object', 'null'], additionalProperties: { type: 'string' } } })
const studyProperties = { study_id: { type: 'string' }, study_title: nullableString, study_abstract: nullableString, doi: nullableString, publication_date: nullableString, authors: { type: ['array', 'null'], items: { type: 'string' } } }
const query = (name: string, description: string, schema: object = { type: 'string', maxLength: 200 }) => ({ name, in: 'query', required: false, description, schema })
const listParameters = [
  query('q', 'Whitespace-separated, case-insensitive terms in publication and experiment metadata; all terms must match.'),
  ...['assay', 'organism', 'genome', 'focus', 'biosample', 'year'].map(k => query(k, k === 'year' ? 'Publication year, e.g. 2025' : 'Exact metadata value. Filters must match within the same experiment.')),
  query('page', 'Page number', { type: 'integer', minimum: 1, maximum: 100000, default: 1 }),
  query('limit', 'Results per page', { type: 'integer', minimum: 1, maximum: 100, default: 25 }),
  query('sort', 'Study ordering; experiments are grouped in this study order.', { type: 'string', enum: ['newest', 'oldest', 'title', 'experiments'], default: 'newest' }),
]
const rowParameters = [query('page', 'Page number; each page contains up to 50 matching rows.', { type: 'integer', minimum: 1, maximum: 10000, default: 1 }), query('q', 'Case-insensitive substring in any cell.'), query('column', 'Exact column name to filter.'), query('op', 'Text equality is exact and case-sensitive. Numeric comparisons exclude empty and nonnumeric cells.', { type: 'string', enum: ['contains', 'eq', 'lte', 'gte'], default: 'contains' }), query('value', 'Filter value. Both column and a nonempty value are required to apply the column filter.')]
export const OPENAPI = {
  openapi: '3.1.0',
  info: { title: 'OpenMPRA API', version: '1.0.0', description: 'Public read-only access to the continuously updated OpenMPRA database. No API key required. Processed table schemas are experiment-specific. Source licenses apply.' },
  servers: [{ url: `${SITE_URL}/api/v1` }],
  paths: Object.fromEntries(API_ENDPOINTS.map(endpoint => {
    const parameters: object[] = [...endpoint.path.matchAll(/\{(\w+)\}/g)].map(m => ({ name: m[1], in: 'path', required: true, schema: { type: 'string', pattern: m[1] === 'study' ? '^S[0-9][0-9A-Z]{7}$' : '^E[0-9][0-9A-Z]{7}$' } }))
    if (['listStudies', 'listExperiments'].includes(endpoint.id)) parameters.push(...listParameters)
    if (endpoint.id === 'getRows') parameters.push(...rowParameters)
    if (endpoint.id === 'getRawFile') parameters.push({ ...query('file', 'Exact relative filename from raw-files, including any nested folder. URL-encode this value.'), required: true })
    const format = endpoint.response
    const mime = format === 'csv' ? 'text/csv' : format === 'zip' ? 'application/zip' : format === 'binary' ? 'application/octet-stream' : 'application/json'
    const schema = ['csv', 'zip', 'binary'].includes(format) ? { type: 'string', format: 'binary' } : ref(format)
    return [endpoint.path, { get: { operationId: endpoint.id, summary: endpoint.summary, parameters, responses: { '200': { description: 'Success', content: { [mime]: { schema } } }, ...Object.fromEntries([400, 404, 405, 429, 500, 502, 503, 504].map(status => [status, { description: ({400: 'Invalid parameters',404: 'Record or file not found',405: 'Read-only API',429: 'Concurrency limit reached; retry with backoff',500: 'Unexpected server error',502: 'Source file unavailable or invalid',503: 'Study index unavailable',504: 'Table scan timed out'} as Record<number,string>)[status], content: { 'application/json': { schema: ref('Error') } } }])) } } }]
  })),
  components: { schemas: {
    ApiInfo: object({ name: { type: 'string' }, version: { type: 'string' }, base_url: { type: 'string' }, documentation_url: { type: 'string' }, openapi_url: { type: 'string' }, study_count: { type: 'integer' }, experiment_count: { type: 'integer' } }),
    Pagination: object({ page: { type: 'integer' }, limit: { type: 'integer' }, total: { type: 'integer' }, pages: { type: 'integer' }, has_more: { type: 'boolean' } }),
    StudySummary: object({ ...studyProperties, experiment_count: { type: 'integer' }, matching_experiment_ids: array({ type: 'string' }), url: { type: 'string' } }),
    Study: object({ ...studyProperties, links: { type: ['array', 'null'], items: { type: 'string' } }, experiments: array(ref('Experiment')), raw_files: array({ type: 'string' }) }),
    Experiment: experiment,
    StudyList: object({ data: array(ref('StudySummary')), pagination: ref('Pagination') }),
    ExperimentList: object({ data: array(ref('Experiment')), pagination: ref('Pagination') }),
    ExperimentDetail: object({ study: ref('Study'), experiment: ref('Experiment') }),
    Rows: object({ columns: array({ type: 'string' }), rows: array({ type: 'object', additionalProperties: { type: 'string' } }), page: { type: 'integer' }, pageSize: { type: 'integer', const: 50 }, hasMore: { type: 'boolean' } }),
    RawFiles: object({ study_id: { type: 'string' }, files: array(object({ name: { type: 'string' }, download_url: { type: 'string' } })), zip_url: { type: 'string' } }),
    Error: object({ statusCode: { type: 'integer' }, statusMessage: { type: 'string' } }),
  } },
}

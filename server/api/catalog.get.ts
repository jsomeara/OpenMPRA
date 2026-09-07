export default defineEventHandler(async event => {
  setHeader(event, 'Cache-Control', 'public, max-age=60')
  const data = await catalog()
  // Large column dictionaries and raw file manifests belong on detail pages.
  return { generated_at: data.generated_at, studies: data.studies.map(s => ({ ...s, links: null, raw_files: [], experiments: s.experiments.map(e => ({ ...e, column_descriptions: null, quality_control_description: null, agent_comments: null })) })) }
})

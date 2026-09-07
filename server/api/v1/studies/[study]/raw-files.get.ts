export default defineEventHandler(async event => {
  const study = await findStudy(getRouterParam(event, 'study'))
  return { study_id: study.study_id, files: study.raw_files.map(name => ({ name, download_url: `/api/v1/studies/${study.study_id}/raw?file=${encodeURIComponent(name)}` })), zip_url: `/api/v1/studies/${study.study_id}/raw.zip` }
})

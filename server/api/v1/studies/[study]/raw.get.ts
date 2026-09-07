export default defineEventHandler(async event => {
  const study = await findStudy(getRouterParam(event, 'study'))
  const file = getQuery(event).file
  if (typeof file !== 'string' || !study.raw_files.includes(file)) throw createError({ statusCode: 404, statusMessage: 'Raw file not found' })
  return downloadFile(event, `${study.study_id}/raw_data/${file}`, file.split('/').pop()!)
})

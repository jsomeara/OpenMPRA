export default defineEventHandler(async event => {
  setHeader(event, 'Cache-Control', 'no-store')
  const data = await catalog()
  return { status: 'ok', release: process.env.OPENMPRA_RELEASE || 'development', studies: data.studies.length }
})

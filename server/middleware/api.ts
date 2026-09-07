export default defineEventHandler(event => {
  const path = getRequestURL(event).pathname
  if (!path.startsWith('/api/')) return
  setHeader(event, 'X-Robots-Tag', 'noindex, nofollow')
  setHeader(event, 'X-Content-Type-Options', 'nosniff')
  if (path !== '/api/v1' && !path.startsWith('/api/v1/')) return
  setHeader(event, 'Access-Control-Allow-Origin', '*')
  setHeader(event, 'Access-Control-Allow-Methods', 'GET, HEAD, OPTIONS')
  setHeader(event, 'Access-Control-Allow-Headers', 'Accept, Content-Type')
  setHeader(event, 'Access-Control-Expose-Headers', 'Content-Disposition, Content-Length, Retry-After')
  if (event.method === 'OPTIONS') { setResponseStatus(event, 204); return '' }
  if (!['GET', 'HEAD'].includes(event.method)) { setHeader(event, 'Allow', 'GET, HEAD, OPTIONS'); throw createError({ statusCode: 405, statusMessage: 'This API is read-only' }) }
})

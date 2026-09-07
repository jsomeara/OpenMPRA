import archiver from 'archiver'
import type { H3Event } from 'h3'
import type { Study } from '../../shared/types'

let activeDownloads = 0
let activeArchives = 0
export async function downloadFile(event: H3Event, path: string, name: string, type = 'application/octet-stream') {
  if (activeDownloads >= 8) throw createError({ statusCode: 429, statusMessage: 'Downloads are busy. Retry shortly.' })
  activeDownloads++
  const controller = new AbortController()
  let released = false
  const release = () => { if (!released) { released = true; activeDownloads--; controller.abort() } }
  event.node.res.once('close', release)
  try {
    const response = await upstream(path, controller.signal)
    setHeader(event, 'Content-Type', type)
    setHeader(event, 'Content-Disposition', `attachment; filename*=UTF-8''${encodeURIComponent(name)}`)
    if (response.headers.get('content-length')) setHeader(event, 'Content-Length', Number(response.headers.get('content-length')))
    return await sendStream(event, nodeBody(response))
  } finally { release() }
}

export async function downloadRawArchive(event: H3Event, study: Study) {
  if (!study.raw_files.length) throw createError({ statusCode: 404, statusMessage: 'No raw files are available for this study' })
  if (activeArchives >= 2) throw createError({ statusCode: 429, statusMessage: 'Raw archives are busy. Retry shortly.' })
  activeArchives++
  const controller = new AbortController()
  const archive = archiver('zip', { zlib: { level: 1 } })
  let released = false
  const release = () => { if (!released) { released = true; activeArchives--; controller.abort(); clearTimeout(timer) } }
  const timer = setTimeout(() => archive.destroy(new Error('Raw archive exceeded the download time limit')), 600000)
  event.node.res.once('close', () => { archive.abort(); release() })
  archive.once('error', release)
  let first: Response
  try { first = await upstream(`${study.study_id}/raw_data/${study.raw_files[0]}`, controller.signal) }
  catch (error) { archive.abort(); release(); throw error }
  setHeader(event, 'Content-Type', 'application/zip')
  setHeader(event, 'Content-Disposition', `attachment; filename="${study.study_id}-raw-data.zip"`)
  void (async () => {
    try {
      for (const [index, file] of study.raw_files.entries()) {
        if (controller.signal.aborted) throw new Error('Download cancelled')
        const response = index === 0 ? first : await upstream(`${study.study_id}/raw_data/${file}`, controller.signal)
        const stream = nodeBody(response)
        await new Promise<void>((resolve, reject) => {
          stream.once('end', resolve); stream.once('error', reject)
          stream.once('close', () => { if (!stream.readableEnded) reject(new Error('Source stream interrupted')) })
          archive.append(stream, { name: `${study.study_id}/raw_data/${file}` })
        })
      }
      await archive.finalize()
    } catch { archive.destroy(new Error('Raw archive interrupted: source unavailable or download cancelled')) }
    finally { release() }
  })()
  return sendStream(event, archive)
}

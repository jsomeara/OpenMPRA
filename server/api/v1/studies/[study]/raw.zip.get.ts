export default defineEventHandler(async event => downloadRawArchive(event, await findStudy(getRouterParam(event, 'study'))))

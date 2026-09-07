import { paginate, queryStudies } from '../../../../shared/api-query'
export default defineEventHandler(async event => {
  const query = apiQuery(event)
  const found = queryStudies((await catalog()).studies, query).flatMap(s => s.experiments)
  return paginate(found, query.page, query.limit)
})

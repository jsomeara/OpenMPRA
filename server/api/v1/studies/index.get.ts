import { paginate, queryStudies } from '../../../../shared/api-query'
export default defineEventHandler(async event => {
  const query = apiQuery(event)
  const found = queryStudies((await catalog()).studies, query)
  return paginate(found.map(({ study, experiments }) => ({ study_id: study.study_id, study_title: study.study_title, study_abstract: study.study_abstract, authors: study.authors, doi: study.doi, publication_date: study.publication_date, experiment_count: study.experiments.length, matching_experiment_ids: experiments.map(e => e.experiment_id), url: `/api/v1/studies/${study.study_id}` })), query.page, query.limit)
})

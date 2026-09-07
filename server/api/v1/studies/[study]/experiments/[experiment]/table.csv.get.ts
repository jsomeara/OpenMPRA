export default defineEventHandler(async event => {
  const { study, experiment } = await findExperiment(getRouterParam(event, 'study'), getRouterParam(event, 'experiment'))
  return downloadFile(event, tablePath(study.study_id, experiment.experiment_id), `${experiment.experiment_id}-processed.csv`, 'text/csv; charset=utf-8')
})

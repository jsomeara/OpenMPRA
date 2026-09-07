export default defineEventHandler(event => findExperiment(getRouterParam(event, 'study'), getRouterParam(event, 'experiment')))

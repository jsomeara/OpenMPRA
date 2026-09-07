import type { Study, Experiment } from './types'

export const organismLabel = (value: string | null) => ({ 'NCBITaxon:9606': 'Human', 'NCBITaxon:10090': 'Mouse', 'NCBITaxon:7227': 'Fruit fly', 'NCBITaxon:7955': 'Zebrafish', 'NCBITaxon:4932': 'Budding yeast' })[value || ''] || value || 'Not reported'
export const experimentKey = (e: Experiment) => `${e.study_id}/${e.experiment_id}`
export const experimentUrl = (e: Experiment) => `/studies/${e.study_id}/experiments/${e.experiment_id}`
export const safeLink = (value: string) => { try { return ['http:', 'https:'].includes(new URL(value).protocol) } catch { return false } }
export interface Filters { q?: string; assay?: string; organism?: string; genome?: string; focus?: string; biosample?: string; year?: string }
export function matchingExperiments(study: Study, f: Filters) {
  const studyText = [study.study_id, study.study_title, study.study_abstract, study.doi, ...(study.authors || [])].join(' ').toLowerCase()
  const terms = (f.q || '').trim().toLowerCase().split(/\s+/).filter(Boolean)
  return study.experiments.filter(e => {
    const text = studyText + ' ' + [e.experiment_id, e.experiment_title, e.experiment_description, e.assay_type, e.biosample_id, e.perturbation, e.reference_genome, e.region_of_interest, e.design_focus, e.target_organism, organismLabel(e.target_organism)].join(' ').toLowerCase()
    return terms.every(t => text.includes(t)) && (!f.assay || e.assay_type === f.assay) && (!f.organism || e.target_organism === f.organism) && (!f.genome || e.reference_genome === f.genome) && (!f.focus || e.design_focus === f.focus) && (!f.biosample || e.biosample_id === f.biosample) && (!f.year || study.publication_date?.startsWith(f.year))
  })
}

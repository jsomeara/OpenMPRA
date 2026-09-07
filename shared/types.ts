export interface Experiment {
  study_id: string
  experiment_id: string
  experiment_title: string | null
  experiment_description: string | null
  target_organism: string | null
  biosample_id: string | null
  perturbation: string | null
  design_focus: string | null
  assay_type: string | null
  assay_type_other_details: string | null
  assay_type_additional_details: string | null
  reference_genome: string | null
  region_of_interest: string | null
  quality_control_description: string | null
  column_descriptions: Record<string, string> | null
  agent_comments: string | null
}
export interface Study {
  study_id: string
  study_title: string | null
  study_abstract: string | null
  doi: string | null
  publication_date: string | null
  authors: string[] | null
  links: string[] | null
  experiments: Experiment[]
  raw_files: string[]
}
export interface Catalog { generated_at: string; studies: Study[]; skipped: { study_id: string; reason: string }[] }

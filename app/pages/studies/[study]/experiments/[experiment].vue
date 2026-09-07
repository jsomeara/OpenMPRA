<script setup lang="ts">
import { organismLabel } from '#shared/catalog'
const route = useRoute()
const { data, error } = await useFetch(`/api/v1/studies/${route.params.study}/experiments/${route.params.experiment}`)
if (error.value || !data.value) throw createError({ statusCode: error.value?.statusCode || 404, statusMessage: 'Experiment unavailable' })
const e = computed(() => data.value!.experiment)
const title = e.value.experiment_title || e.value.experiment_id
const description = e.value.experiment_description || 'Inspect the processed MPRA table, column definitions, and quality-control notes.'
useSeoMeta({ title: `${title} · OpenMPRA`, description, ogTitle: title, ogDescription: description, twitterTitle: title, twitterDescription: description })
const metadata = computed(() => ({ 'Organism': organismLabel(e.value.target_organism), 'Taxonomy ID': e.value.target_organism, 'Biosample': e.value.biosample_id, 'Reference genome': e.value.reference_genome, 'Design focus': e.value.design_focus, 'Region of interest': e.value.region_of_interest === '*' ? 'Unbiased whole-genome assay (*)' : e.value.region_of_interest }))
</script>
<template>
  <div v-if="data" class="shell page">
    <div class="breadcrumbs"><NuxtLink to="/">Browse studies</NuxtLink><AppIcon name="ChevronRight" :size="12" /><NuxtLink :to="`/studies/${e.study_id}`">{{ e.study_id }}</NuxtLink><AppIcon name="ChevronRight" :size="12" /><span>{{ e.experiment_id }}</span></div>
    <div class="tags"><span class="eyebrow">Experiment / {{ e.experiment_id }}</span><span class="pill purple">{{ e.assay_type || 'Assay not reported' }}</span></div>
    <h1 class="page-title">{{ e.experiment_title || e.experiment_id }}</h1>
    <NuxtLink :to="`/studies/${e.study_id}`" class="card-link">{{ data.study.study_title || e.study_id }}<AppIcon name="ArrowUpRight" :size="14" /></NuxtLink>
    <p class="page-description">{{ e.experiment_description || 'Description not reported.' }}</p>
    <div class="actions"><a class="btn btn-primary" :href="`/api/v1/studies/${e.study_id}/experiments/${e.experiment_id}/table.csv`"><AppIcon name="Download" :size="16" />Download processed table (CSV)</a><NuxtLink :to="`/studies/${e.study_id}#raw-data`" class="btn">Raw source data<AppIcon name="ArrowRight" :size="15" /></NuxtLink><NuxtLink to="/api-docs" class="btn">API documentation</NuxtLink></div>
    <p class="notice mb-6"><AppIcon name="Info" :size="17" /><span>Processed tables are specific to each experiment. Column names, units, measurements, and table structure are not standardized across the database. Check this experiment’s column definitions and quality-control notes before comparing or combining data.</span></p>
    <section class="panel"><dl class="metadata"><div v-for="(value, label) in metadata" :key="label"><dt>{{ label }}</dt><dd>{{ value || 'Not reported / not applicable' }}</dd></div></dl><details class="mt-5"><summary>Perturbation & assay details</summary><p class="prose-text">{{ e.perturbation || 'Perturbation not reported.' }}</p><p class="prose-text mt-3">{{ e.assay_type_additional_details }}</p><p v-if="e.assay_type_other_details" class="prose-text mt-3">{{ e.assay_type_other_details }}</p></details></section>
    <TableExplorer :experiment="e" />
    <div class="grid md:grid-cols-2 gap-6 mt-6"><section class="panel"><h2>Quality control</h2><p class="prose-text">{{ e.quality_control_description || 'Quality-control details were not reported in the metadata.' }}</p></section><section class="panel"><h2>Curation notes</h2><p class="prose-text">{{ e.agent_comments || 'No additional curation notes reported.' }}</p></section></div>
  </div>
</template>

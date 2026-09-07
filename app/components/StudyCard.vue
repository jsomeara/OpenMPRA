<script setup lang="ts">
import type { Study, Experiment } from '#shared/types'
import { organismLabel } from '#shared/catalog'
defineProps<{ study: Study; experiments: Experiment[] }>()
</script>
<template>
  <article class="study-card">
    <div class="card-top"><span class="study-id">{{ study.study_id }} <span class="mx-2">/</span> {{ study.publication_date?.slice(0, 4) || 'Date not reported' }}</span></div>
    <h3><NuxtLink :to="`/studies/${study.study_id}`">{{ study.study_title || study.study_id }}</NuxtLink></h3>
    <p class="authors">{{ study.authors?.slice(0, 3).join(', ') || 'Authors not reported' }}{{ (study.authors?.length || 0) > 3 ? ' et al.' : '' }}<span v-if="study.doi" class="hidden xl:inline"> · {{ study.doi }}</span></p>
    <p class="card-description">{{ study.study_abstract || 'Explore the curated experiments and source data from this study.' }}</p>
    <div class="card-bottom"><div class="tags"><span class="pill"><AppIcon name="FlaskConical" :size="12" />{{ experiments.length }} {{ experiments.length === 1 ? 'experiment' : 'experiments' }}</span><span v-for="organism in [...new Set(experiments.map(e => organismLabel(e.target_organism)))].slice(0, 2)" :key="organism" class="pill">{{ organism }}</span><span v-if="experiments[0]?.assay_type" class="pill purple">{{ experiments[0].assay_type }}</span><span v-if="[...new Set(experiments.map(e => e.assay_type))].length > 1" class="pill">+{{ [...new Set(experiments.map(e => e.assay_type))].length - 1 }} assays</span></div><NuxtLink :to="`/studies/${study.study_id}`" class="card-link">View study<AppIcon name="ArrowRight" :size="14" /></NuxtLink></div>
  </article>
</template>

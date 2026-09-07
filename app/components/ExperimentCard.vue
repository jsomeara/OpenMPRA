<script setup lang="ts">
import type { Experiment } from '#shared/types'
import { experimentUrl, organismLabel } from '#shared/catalog'
defineProps<{ experiment: Experiment }>()
</script>
<template>
  <article class="study-card">
    <div class="card-top"><span class="study-id">{{ experiment.experiment_id }}</span></div>
    <h3><NuxtLink :to="experimentUrl(experiment)">{{ experiment.experiment_title || experiment.experiment_id }}</NuxtLink></h3>
    <p class="card-description">{{ experiment.experiment_description || 'Description not reported.' }}</p>
    <div class="card-bottom"><div class="tags"><span class="pill purple">{{ experiment.assay_type || 'Assay not reported' }}</span><span class="pill">{{ organismLabel(experiment.target_organism) }}</span><span v-if="experiment.reference_genome" class="pill">{{ experiment.reference_genome }}</span></div><NuxtLink class="card-link" :to="experimentUrl(experiment)">Explore data<AppIcon name="ArrowRight" :size="14" /></NuxtLink></div>
  </article>
</template>

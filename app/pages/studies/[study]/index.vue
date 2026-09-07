<script setup lang="ts">
import { safeLink } from '#shared/catalog'
const route = useRoute()
const { data: study, error } = await useFetch(`/api/v1/studies/${route.params.study}`)
if (error.value || !study.value) throw createError({ statusCode: error.value?.statusCode || 404, statusMessage: 'Study unavailable' })
const title = study.value.study_title || study.value.study_id
const description = study.value.study_abstract?.slice(0, 180) || 'Explore experiments and source data from this MPRA study.'
useSeoMeta({ title: `${title} · OpenMPRA`, description, ogTitle: title, ogDescription: description, twitterTitle: title, twitterDescription: description })
const rawSearch = ref('')
const rawFiles = computed(() => study.value!.raw_files.filter(f => f.toLowerCase().includes(rawSearch.value.toLowerCase())))
const copied = ref(false)
const copyError = ref('')
const citation = computed(() => `${study.value!.authors?.join(', ') || 'Authors not reported'}. ${title}. ${study.value!.publication_date || 'Date not reported'}.${study.value!.doi ? ` https://doi.org/${study.value!.doi}` : ''}`)
async function copyCitation() { try { await navigator.clipboard.writeText(citation.value); copied.value = true } catch { copyError.value = 'Copy unavailable. Select the citation text below to copy it.' } }
</script>
<template>
  <div v-if="study" class="shell page">
    <div class="breadcrumbs"><NuxtLink to="/">Browse studies</NuxtLink><AppIcon name="ChevronRight" :size="12" /><span>{{ study.study_id }}</span></div>
    <div class="tags"><span class="eyebrow">Study / {{ study.study_id }}</span><span class="pill">{{ study.publication_date || 'Date not reported' }}</span></div>
    <h1 class="page-title">{{ study.study_title || study.study_id }}</h1>
    <p class="prose-text">{{ study.authors?.slice(0, 5).join(', ') || 'Authors not reported' }}{{ (study.authors?.length || 0) > 5 ? ' et al.' : '' }}</p>
    <div class="actions"><a v-if="study.doi" class="btn btn-primary" :href="`https://doi.org/${encodeURI(study.doi)}`" target="_blank" rel="noopener noreferrer">Read publication<AppIcon name="ArrowUpRight" :size="15" /></a><a class="btn" href="#raw-data"><AppIcon name="FileText" :size="15" />Raw data ({{ study.raw_files.length }})</a><a v-if="study.raw_files.length" class="btn" :href="`/api/v1/studies/${study.study_id}/raw.zip`"><AppIcon name="Download" :size="15" />Download all raw data (ZIP)</a><button class="btn" @click="copyCitation"><AppIcon :name="copied ? 'Check' : 'Copy'" :size="15" />{{ copied ? 'Citation copied' : 'Copy citation' }}</button></div>
    <p v-if="copyError" role="status" class="notice">{{ copyError }}</p>
    <div class="detail-grid">
      <div><section class="panel"><h2>About this study</h2><p class="prose-text">{{ study.study_abstract || 'An abstract was not available in the source metadata.' }}</p><details><summary>Full author list & citation</summary><p class="prose-text">{{ citation }}</p></details></section>
        <section><div class="section-heading"><h2>Experiments <span class="count ml-2">{{ study.experiments.length }}</span></h2></div><ExperimentCard v-for="experiment in study.experiments" :key="experiment.experiment_id" :experiment="experiment" /></section>
        <section id="raw-data" class="panel mt-6 scroll-mt-6"><h2>Raw source data <span class="count">{{ study.raw_files.length }} files</span></h2><p class="prose-text mb-4">Original supplemental and deposited inputs retained for this study. Download files individually or together as a ZIP; nested folders are preserved. Source reuse terms apply, and sequencing reads may be omitted.</p><a v-if="study.raw_files.length" class="btn mb-4" :href="`/api/v1/studies/${study.study_id}/raw.zip`"><AppIcon name="Download" :size="15" />Download all {{ study.raw_files.length }} files (ZIP)</a><input v-if="study.raw_files.length > 5" v-model="rawSearch" class="mb-3" type="search" aria-label="Filter raw files" placeholder="Find a source file…"><p v-if="!rawFiles.length" class="muted small">{{ study.raw_files.length ? 'No files match your search.' : 'No raw files are listed for this study.' }}</p><a v-for="file in rawFiles" :key="file" :href="`/api/v1/studies/${study.study_id}/raw?file=${encodeURIComponent(file)}`" class="flex items-center justify-between gap-4 py-3 border-b border-[#e8ece3] text-xs text-teal-700"><span class="break-all flex gap-2"><AppIcon name="FileText" :size="14" class="shrink-0" />{{ file }}</span><AppIcon name="Download" :size="15" class="shrink-0" /></a></section>
      </div>
      <aside><section class="panel"><h3>Using these data</h3><p class="prose-text">Each experiment includes its own column definitions, quality-control criteria, and curation notes. Read these before comparing measurements across studies.</p><NuxtLink class="card-link mt-4" to="/api-docs">API documentation<AppIcon name="ArrowRight" :size="14" /></NuxtLink></section><section v-if="study.links?.length" class="panel"><h3>Publication & resources</h3><div class="max-h-96 overflow-auto"><a v-for="(link, i) in study.links.filter(safeLink)" :key="i" :href="link" target="_blank" rel="noopener noreferrer" class="flex items-start gap-2 py-3 text-xs text-teal-700 border-b border-[#e8ece3]"><AppIcon name="ExternalLink" :size="13" class="shrink-0 mt-1" /><span class="break-all">{{ link.replace(/^https?:\/\//, '') }}</span></a></div></section></aside>
    </div>
  </div>
</template>

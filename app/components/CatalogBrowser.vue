<script setup lang="ts">
import { matchingExperiments, organismLabel, type Filters } from '#shared/catalog'
const route = useRoute()
const router = useRouter()
const { data, status, error, refresh } = await useFetch('/api/catalog')
const fields = ['assay', 'organism', 'genome', 'focus', 'biosample', 'year'] as const
const filters = computed<Filters>(() => Object.fromEntries(['q', ...fields].map(k => [k, typeof route.query[k] === 'string' ? route.query[k] : ''])))
const draft = ref(filters.value.q || '')
watch(() => filters.value.q, v => { draft.value = v || '' })
function update(key: string, value: string) { router.push({ query: { ...route.query, [key]: value || undefined, page: undefined } }) }
function reset() { draft.value = ''; router.push({ query: {} }) }
const experiments = computed(() => data.value?.studies.flatMap(s => s.experiments) || [])
const options = computed(() => ({
  assay: [...new Set(experiments.value.map(e => e.assay_type).filter(Boolean))].sort(),
  organism: [...new Set(experiments.value.map(e => e.target_organism).filter(Boolean))].sort(),
  genome: [...new Set(experiments.value.map(e => e.reference_genome).filter(Boolean))].sort(),
  focus: [...new Set(experiments.value.map(e => e.design_focus).filter(Boolean))].sort(),
  biosample: [...new Set(experiments.value.map(e => e.biosample_id).filter(Boolean))].sort(),
  year: [...new Set(data.value?.studies.map(s => s.publication_date?.slice(0, 4)).filter(Boolean))].sort().reverse(),
}))
const labels = { assay: 'Assay type', organism: 'Organism', genome: 'Reference genome', focus: 'Design focus', biosample: 'Biosample', year: 'Publication year' }
const allLabels = { assay: 'All assay types', organism: 'All organisms', genome: 'All reference genomes', focus: 'All design focuses', biosample: 'All biosamples', year: 'All publication years' }
const results = computed(() => {
  const list = (data.value?.studies || []).map(study => ({ study, experiments: matchingExperiments(study, filters.value) })).filter(s => s.experiments.length)
  if (route.query.sort === 'oldest') list.sort((a, b) => (a.study.publication_date || '9999').localeCompare(b.study.publication_date || '9999'))
  else if (route.query.sort === 'experiments') list.sort((a, b) => b.experiments.length - a.experiments.length)
  else if (route.query.sort === 'title') list.sort((a, b) => (a.study.study_title || '').localeCompare(b.study.study_title || ''))
  return list
})
const page = computed(() => Math.min(Math.max(1, Number(route.query.page) || 1), Math.max(1, Math.ceil(results.value.length / 12))))
const visible = computed(() => results.value.slice((page.value - 1) * 12, page.value * 12))
const resultExperiments = computed(() => results.value.reduce((n, s) => n + s.experiments.length, 0))
const applied = computed(() => Object.entries(filters.value).filter(([, v]) => v))
</script>
<template>
  <div class="shell">
    <section class="hero database-hero">
      <div class="hero-text">
        <h1>A continuously updated<br>MPRA database.</h1>
        <p class="hero-copy">OpenMPRA brings together massively parallel reporter assay studies, experiment metadata, and processed data tables. Search the database below, download source files, or access the data through the API. New studies and revisions are added on an ongoing basis.</p>
      </div>
      <MpraIllustration />
    </section>
    <div v-if="data" class="stats">
      <div class="stat"><span class="stat-icon"><AppIcon name="Layers" :size="21" /></span><div><strong>{{ data.studies.length.toLocaleString() }}</strong><small>Studies</small></div></div>
      <div class="stat"><span class="stat-icon"><AppIcon name="FlaskConical" :size="21" /></span><div><strong>{{ experiments.length.toLocaleString() }}</strong><small>Experiments</small></div></div>
      <div class="stat"><span class="stat-icon"><AppIcon name="Dna" :size="21" /></span><div><strong>{{ options.organism.length }}</strong><small>Organisms</small></div></div>
      <div class="stat"><span class="stat-icon"><AppIcon name="Database" :size="21" /></span><div><strong>{{ options.assay.length }}</strong><small>Assay types</small></div></div>
    </div>
    <div class="section-heading"><h2>Browse the database</h2></div>
    <div v-if="error" class="empty" role="alert"><h2>We couldn’t load the database</h2><p>The study index is temporarily unavailable.</p><button class="btn" @click="refresh()">Try again</button></div>
    <div v-else class="catalog-layout">
      <aside class="filter-panel" aria-label="Study filters">
        <div class="filter-title"><strong><AppIcon name="SlidersHorizontal" :size="15" />Filters<span v-if="applied.length" class="count">{{ applied.length }}</span></strong><button class="text-button" @click="reset">Reset</button></div>
        <div class="filter-fields"><label v-for="field in fields" :key="field" class="field"><span>{{ labels[field] }}</span><select :value="filters[field] || ''" @change="update(field, ($event.target as HTMLSelectElement).value)"><option value="">{{ allLabels[field] }}</option><option v-for="option in options[field]" :key="option!" :value="option!">{{ field === 'organism' ? organismLabel(option!) : option }}</option></select></label></div>
        <p class="filter-foot">Filters match within the same experiment. Your search is saved in the URL for easy sharing.</p>
      </aside>
      <section aria-label="Study results" :aria-busy="status === 'pending'">
        <form class="searchbar" role="search" @submit.prevent="update('q', draft)"><AppIcon name="Search" :size="18" /><input v-model="draft" aria-label="Search studies" placeholder="Search by keyword, gene, author, DOI, or study ID…" type="search"><button class="btn btn-primary m-1 !min-h-8 !py-1" type="submit">Search</button></form>
        <div v-if="applied.length" class="tags mt-3"><button v-for="[key, value] in applied" :key="key" class="pill teal" :aria-label="`Remove ${key} filter`" @click="update(key, '')">{{ key === 'organism' ? organismLabel(value!) : value }}<AppIcon name="X" :size="12" /></button></div>
        <div class="results-toolbar"><p role="status"><strong class="text-ink">{{ results.length }}</strong> studies <span class="mx-1">·</span> {{ resultExperiments.toLocaleString() }} matching experiments</p><label class="flex items-center gap-2">Sort by<select :value="route.query.sort || 'newest'" aria-label="Sort studies" @change="update('sort', ($event.target as HTMLSelectElement).value)"><option value="newest">Newest first</option><option value="oldest">Oldest first</option><option value="experiments">Most experiments</option><option value="title">Title A–Z</option></select></label></div>
        <div v-if="status === 'pending'" class="empty" role="status">Loading studies…</div>
        <div v-else-if="!results.length" class="empty"><AppIcon name="Search" :size="28" /><h2>No matching studies</h2><p>Try a broader keyword or remove a filter.</p><button class="btn" @click="reset">Clear search & filters</button></div>
        <StudyCard v-for="item in visible" :key="item.study.study_id" :study="item.study" :experiments="item.experiments" />
        <div v-if="results.length" class="pagination"><span>Showing {{ (page - 1) * 12 + 1 }}–{{ Math.min(page * 12, results.length) }} of {{ results.length }} studies</span><div class="flex gap-2 items-center"><button class="btn" :disabled="page === 1" aria-label="Previous page" @click="router.push({ query: { ...route.query, page: page - 1 } })"><AppIcon name="ChevronLeft" :size="14" /></button><span class="px-2">{{ page }} / {{ Math.ceil(results.length / 12) }}</span><button class="btn" :disabled="page * 12 >= results.length" aria-label="Next page" @click="router.push({ query: { ...route.query, page: page + 1 } })"><AppIcon name="ChevronRight" :size="14" /></button></div></div>
        <p class="small muted leading-relaxed">Each experiment has a processed table with documented columns. Table structures and measurements vary between experiments. <NuxtLink to="/about" class="underline">About the database</NuxtLink></p>
      </section>
    </div>
  </div>
</template>

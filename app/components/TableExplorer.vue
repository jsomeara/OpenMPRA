<script setup lang="ts">
import type { Experiment } from '#shared/types'
const props = defineProps<{ experiment: Experiment }>()
const route = useRoute()
const router = useRouter()
const state = computed(() => ({ q: String(route.query.q || ''), column: String(route.query.column || ''), op: String(route.query.op || 'contains'), value: String(route.query.value || ''), page: Math.max(1, Number(route.query.page) || 1) }))
const draft = reactive({ ...state.value })
watch(state, value => Object.assign(draft, value))
const api = `/api/v1/studies/${props.experiment.study_id}/experiments/${props.experiment.experiment_id}/rows`
interface TablePage { columns: string[]; rows: Record<string, string>[]; page: number; pageSize: number; hasMore: boolean }
const { data, status, error, refresh } = await useFetch<TablePage>(api, { query: state, timeout: 65000 })
const hidden = ref<string[]>([])
const visibleColumns = computed(() => (data.value?.columns || []).filter(c => !hidden.value.includes(c)))
const columnSearch = ref('')
const definitions = computed(() => Object.entries(props.experiment.column_descriptions || {}).filter(([k, v]) => `${k} ${v}`.toLowerCase().includes(columnSearch.value.toLowerCase())))
function apply() { router.push({ query: { q: draft.q || undefined, column: draft.column || undefined, op: draft.column ? draft.op : undefined, value: draft.column ? draft.value || undefined : undefined } }) }
function reset() { router.push({ query: {} }) }
const cell = ref<{ column: string; value: string } | null>(null)
const dialog = ref<HTMLDialogElement>()
const copied = ref(false)
function inspect(column: string, value: string) { cell.value = { column, value }; copied.value = false; dialog.value?.showModal() }
async function copy() { try { await navigator.clipboard.writeText(cell.value?.value || ''); copied.value = true } catch { copied.value = false } }
</script>
<template>
  <section class="panel">
    <div class="section-heading"><div><h2 class="!mb-1">Processed data</h2><p class="small muted">50 rows per page. Click a cell to inspect its full value.</p></div></div>
    <form class="flex flex-wrap gap-3 mb-4 items-end" @submit.prevent="apply">
      <label class="min-w-48 flex-1 text-xs"><span class="block mb-2">Search table values</span><input v-model="draft.q" type="search" placeholder="Element ID, gene, sequence…"></label>
      <label class="w-52 text-xs"><span class="block mb-2">Filter column</span><select v-model="draft.column"><option value="">Any column</option><option v-for="column in data?.columns || Object.keys(experiment.column_descriptions || {})" :key="column">{{ column }}</option></select></label>
      <label class="w-36 text-xs"><span class="block mb-2">Operator</span><select v-model="draft.op" :disabled="!draft.column"><option value="contains">Contains</option><option value="eq">Equals (text)</option><option value="lte">≤ numeric</option><option value="gte">≥ numeric</option></select></label>
      <label class="w-32 text-xs"><span class="block mb-2">Value</span><input v-model="draft.value" :disabled="!draft.column" placeholder="e.g. 0.05"></label>
      <button class="btn btn-primary" type="submit">Apply</button><button class="icon-button" aria-label="Reset table filters" type="button" @click="reset"><AppIcon name="RotateCcw" :size="16" /></button>
    </form>
    <details class="mb-4"><summary>Visible columns ({{ visibleColumns.length }} of {{ data?.columns.length || 0 }})</summary><div class="flex gap-4 mb-3"><button class="text-button" @click="hidden = []">Show all</button><button class="text-button" @click="hidden = (data?.columns || []).slice(6)">Show first six</button></div><div class="grid sm:grid-cols-2 lg:grid-cols-3 gap-3 max-h-60 overflow-auto"><label v-for="column in data?.columns" :key="column" class="text-xs flex items-start gap-2 break-all"><input type="checkbox" :checked="!hidden.includes(column)" @change="hidden = hidden.includes(column) ? hidden.filter(c => c !== column) : [...hidden, column]">{{ column }}</label></div></details>
    <p v-if="status === 'pending'" role="status" class="notice mb-4">Reading table… Filters scan the source data and may take a moment for large experiments.</p>
    <div v-if="error" role="alert" class="empty"><h2>We couldn’t read this table</h2><p>{{ error.statusMessage || 'The data source may be unavailable or the scan timed out.' }}</p><button class="btn" @click="refresh()">Try again</button><a class="btn ml-3" :href="`/api/v1/studies/${experiment.study_id}/experiments/${experiment.experiment_id}/table.csv`">Download processed table</a></div>
    <template v-else-if="data && status !== 'pending'">
      <div v-if="!data.rows.length" class="empty"><h2>No matching rows</h2><p>Try removing a filter or using a different value.</p><button class="btn" @click="reset">Clear filters</button></div>
      <p v-else-if="!visibleColumns.length" class="notice">All columns are hidden. <button class="underline" @click="hidden = []">Show columns</button></p>
      <div v-else class="data-table-wrap" tabindex="0" aria-label="Experiment table; scroll horizontally to see more columns"><table class="data-table"><thead><tr><th scope="col">Row</th><th v-for="column in visibleColumns" :key="column" scope="col"><ColumnTooltip :label="column" :description="experiment.column_descriptions?.[column] || 'Definition not reported'" /></th></tr></thead><tbody><tr v-for="(row, i) in data.rows" :key="i"><td class="!min-w-12 text-gray-400">{{ (state.page - 1) * 50 + i + 1 }}</td><td v-for="column in visibleColumns" :key="column"><button :aria-label="`Inspect ${column}: ${row[column]?.slice(0, 80) || 'empty'}`" @click="inspect(column, row[column] || '')">{{ row[column] || '—' }}</button></td></tr></tbody></table></div>
      <div class="pagination"><span>Page {{ state.page }} · {{ data.rows.length }} rows{{ data.hasMore ? ' · More results available' : ' · End of results' }}</span><div class="flex gap-2"><button class="btn" :disabled="state.page === 1" @click="router.push({ query: { ...route.query, page: state.page - 1 } })"><AppIcon name="ChevronLeft" :size="14" />Previous</button><button class="btn" :disabled="!data.hasMore" @click="router.push({ query: { ...route.query, page: state.page + 1 } })">Next<AppIcon name="ChevronRight" :size="14" /></button></div></div>
    </template>
    <p class="small muted">Filters apply to this table only. The CSV download contains the complete processed table; filtered rows are available through the <NuxtLink to="/api-docs#table-rows" class="underline">API</NuxtLink>.</p>
    <details class="mt-5 border-t border-[#e1e7da] pt-3"><summary>Column dictionary · {{ Object.keys(experiment.column_descriptions || {}).length }} definitions</summary><input v-model="columnSearch" class="my-3" aria-label="Search column definitions" placeholder="Find a column or definition…"><dl class="max-h-96 overflow-auto"><div v-for="[column, definition] in definitions" :key="column" class="py-3 border-b border-[#e8ede2]"><dt class="text-xs font-mono text-teal-700 break-all">{{ column }}</dt><dd class="prose-text mt-1">{{ definition }}</dd></div></dl><p v-if="!definitions.length" class="muted small">No definitions found.</p></details>
    <dialog ref="dialog" class="m-auto rounded-xl p-6 w-[min(760px,90vw)] max-h-[80vh] backdrop:bg-[#183b2f66]" @close="cell = null"><div v-if="cell"><div class="flex justify-between gap-4 items-start"><h2 class="break-all">{{ cell.column }}</h2><button class="icon-button shrink-0" aria-label="Close cell inspector" @click="dialog?.close()"><AppIcon name="X" /></button></div><p class="prose-text mt-3">{{ experiment.column_descriptions?.[cell.column] }}</p><pre class="whitespace-pre-wrap break-all text-xs my-5 bg-[#f3f7ee] p-4 rounded max-h-96 overflow-auto">{{ cell.value || '(empty)' }}</pre><button class="btn" @click="copy"><AppIcon :name="copied ? 'Check' : 'Copy'" :size="14" />{{ copied ? 'Copied' : 'Copy value' }}</button></div></dialog>
  </section>
</template>

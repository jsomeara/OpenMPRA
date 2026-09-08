<script setup lang="ts">
import { CITATION_FORMATS, databaseCitations, type CitationFormat } from '#shared/citations'
const dialog = ref<HTMLDialogElement>()
const message = ref('')
const format = ref<CitationFormat>('Plain text')
const accessDate = useState('citation-access-date', () => new Date().toISOString().slice(0, 10))
const citations = computed(() => { try { return databaseCitations(accessDate.value) } catch { return null } })
const citation = computed(() => citations.value?.[format.value] || '')
watch([format, accessDate], () => { message.value = '' })
function open() { message.value = ''; dialog.value?.showModal() }
defineExpose({ open })
async function copy() {
  if (!citation.value) return
  try { await navigator.clipboard.writeText(citation.value); message.value = `${format.value} citation copied.` }
  catch { message.value = 'Select the citation text to copy it manually.' }
}
</script>
<template>
  <dialog ref="dialog" class="app-dialog" aria-labelledby="citation-title" @click="($event.target === dialog) && dialog?.close()">
    <div class="flex items-start justify-between gap-4"><h2 id="citation-title">Cite OpenMPRA</h2><button class="icon-button" aria-label="Close citation" @click="dialog?.close()"><AppIcon name="X" /></button></div>
    <p class="prose-text mt-3">Cite the OpenMPRA database by John S. O'Meara. Include your access date because the collection changes over time.</p>
    <div class="grid gap-4 sm:grid-cols-2 mt-5">
      <label><span class="small muted">Citation format</span><select v-model="format" class="citation-text mt-2"><option v-for="item in CITATION_FORMATS" :key="item" :value="item">{{ item }}</option></select></label>
      <label><span class="small muted">Access date</span><input v-model="accessDate" type="date" class="citation-text mt-2" :aria-invalid="!citations" /></label>
    </div>
    <p v-if="!citations" role="alert" class="small mt-3">Enter a valid access date.</p>
    <label class="block mt-5"><span class="small muted">{{ format }} citation</span><textarea class="citation-text mt-2" readonly :value="citation" :rows="format === 'Plain text' ? 5 : 10" spellcheck="false" @focus="($event.target as HTMLTextAreaElement).select()" /></label>
    <button class="btn btn-primary mt-4" :disabled="!citation" @click="copy"><AppIcon name="Copy" :size="15" />Copy citation</button><p role="status" class="small muted mt-3">{{ message }}</p>
    <p class="small muted mt-3">This citation describes the online database, not a journal article. No publication date or DOI is assigned here; “n.d.” means no date.</p>
    <p class="prose-text mt-4">Please also cite the source studies when using their data.</p>
  </dialog>
</template>

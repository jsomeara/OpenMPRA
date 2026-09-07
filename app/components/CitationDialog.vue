<script setup lang="ts">
import { DATABASE_CITATION } from '#shared/site'
const dialog = ref<HTMLDialogElement>()
const message = ref('')
function open() { message.value = ''; dialog.value?.showModal() }
defineExpose({ open })
async function copy() {
  try { await navigator.clipboard.writeText(DATABASE_CITATION); message.value = 'Citation copied.' }
  catch { message.value = 'Select the citation text to copy it manually.' }
}
</script>
<template>
  <dialog ref="dialog" class="app-dialog" aria-labelledby="citation-title" @click="($event.target === dialog) && dialog?.close()">
    <div class="flex items-start justify-between gap-4"><h2 id="citation-title">Cite OpenMPRA</h2><button class="icon-button" aria-label="Close citation" @click="dialog?.close()"><AppIcon name="X" /></button></div>
    <p class="prose-text mt-3">Placeholder citation. Final publication details will be added later.</p>
    <label class="block mt-5"><span class="small muted">Database citation</span><textarea class="citation-text mt-2" readonly :value="DATABASE_CITATION" rows="5" @focus="($event.target as HTMLTextAreaElement).select()" /></label>
    <button class="btn btn-primary mt-4" @click="copy"><AppIcon name="Copy" :size="15" />Copy citation</button><p role="status" class="small muted mt-3">{{ message }}</p>
    <p class="prose-text mt-4">Please also cite the source studies when using their data.</p>
  </dialog>
</template>

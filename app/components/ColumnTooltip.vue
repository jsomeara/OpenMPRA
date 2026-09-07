<script setup lang="ts">
defineProps<{ label: string; description: string }>()
const id = useId()
const trigger = ref<HTMLButtonElement>()
const visible = ref(false)
const position = ref<Record<string, string>>({ left: '0px', top: '0px' })
let timer: ReturnType<typeof setTimeout> | undefined
function cancelHide() { clearTimeout(timer) }
function hide() { clearTimeout(timer); visible.value = false; window.removeEventListener('scroll', hide, true); window.removeEventListener('resize', hide); window.removeEventListener('keydown', escape) }
function escape(event: KeyboardEvent) { if (event.key === 'Escape') hide() }
function show() {
  cancelHide()
  const rect = trigger.value?.getBoundingClientRect()
  if (!rect) return
  const width = Math.min(340, window.innerWidth - 24)
  position.value = { left: `${Math.max(12, Math.min(rect.left, window.innerWidth - width - 12))}px`, ...(rect.bottom > window.innerHeight - 200 ? { bottom: `${window.innerHeight - rect.top + 8}px` } : { top: `${rect.bottom + 8}px` }) }
  visible.value = true
  window.addEventListener('scroll', hide, true); window.addEventListener('resize', hide); window.addEventListener('keydown', escape)
}
function scheduleHide() { timer = setTimeout(hide, 100) }
onBeforeUnmount(() => { if (import.meta.client) hide() })
</script>
<template>
  <button ref="trigger" class="column-label" :aria-describedby="visible ? id : undefined" @mouseenter="show" @mouseleave="scheduleHide" @focus="show" @blur="hide" @click="show">{{ label }}<AppIcon name="Info" :size="13" /></button>
  <Teleport to="body"><div v-if="visible" :id="id" role="tooltip" class="column-tooltip" :style="position" @mouseenter="cancelHide" @mouseleave="scheduleHide">{{ description }}</div></Teleport>
</template>

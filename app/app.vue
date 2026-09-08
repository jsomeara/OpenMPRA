<script setup lang="ts">
import { SITE_URL } from '#shared/site'
const menu = ref(false)
const compactHeader = ref(false)
function updateHeader() {
  // Hysteresis prevents the height transition from toggling at its own boundary.
  if (window.scrollY > 64) compactHeader.value = true
  else if (window.scrollY < 12) compactHeader.value = false
}
onMounted(() => { updateHeader(); window.addEventListener('scroll', updateHeader, { passive: true }) })
onBeforeUnmount(() => { window.removeEventListener('scroll', updateHeader) })
const route = useRoute()
const citationDialog = ref<{ open: () => void }>()
const canonical = computed(() => `${SITE_URL}${route.path === '/' ? '/' : route.path.replace(/\/$/, '')}`)
useHead(() => ({ link: [{ rel: 'canonical', href: canonical.value }] }))
useSeoMeta({ ogSiteName: 'OpenMPRA', ogUrl: () => canonical.value, robots: () => Object.keys(route.query).length ? 'noindex, follow' : 'index, follow' })
watch(() => route.path, () => { menu.value = false })
</script>
<template>
  <div>
    <NuxtLoadingIndicator color="#267967" :height="3" :throttle="100" />
    <a class="skip-link" href="#main">Skip to content</a>
    <header :class="['site-header', { 'is-compact': compactHeader }]">
      <div class="shell header-inner">
        <NuxtLink to="/" class="brand" aria-label="OpenMPRA home">OpenMPRA</NuxtLink>
        <nav aria-label="Main navigation" :class="['nav', { 'nav-open': menu }]">
          <NuxtLink to="/" :class="{ active: route.path === '/' || route.path.startsWith('/studies') }">Browse studies</NuxtLink>
          <NuxtLink to="/api-docs" active-class="active">API</NuxtLink>
          <button aria-haspopup="dialog" @click="citationDialog?.open(); menu = false">Citation</button>
          <NuxtLink to="/about" active-class="active">About</NuxtLink>
        </nav>
        <a class="github-link" href="https://github.com/jsomeara/OpenMPRA/" target="_blank" rel="noopener noreferrer"><AppIcon name="Github" :size="17" /><span>GitHub</span></a>
        <button class="icon-button mobile-menu" aria-label="Toggle navigation" :aria-expanded="menu" @click="menu = !menu"><AppIcon name="Menu" /></button>
      </div>
    </header>
    <main id="main"><NuxtPage /></main>
    <CitationDialog ref="citationDialog" />
    <footer class="shell site-footer"><NuxtLink to="/" class="font-semibold">OpenMPRA</NuxtLink><p>A continuously updated MPRA database.</p><NuxtLink to="/about">About the database <AppIcon name="ArrowUpRight" :size="14" /></NuxtLink></footer>
  </div>
</template>

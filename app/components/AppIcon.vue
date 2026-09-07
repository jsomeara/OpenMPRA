<script setup lang="ts">
import { Search, ArrowUpRight, ArrowRight, Download, SlidersHorizontal, Layers, FlaskConical, Dna, Database, X, Check, ChevronLeft, ChevronRight, ExternalLink, FileText, Copy, Menu, Info, RotateCcw, Github } from 'lucide-vue-next'
const icons = { Search, ArrowUpRight, ArrowRight, Download, SlidersHorizontal, Layers, FlaskConical, Dna, Database, X, Check, ChevronLeft, ChevronRight, ExternalLink, FileText, Copy, Menu, Info, RotateCcw, Github }
defineProps<{ name: keyof typeof icons; size?: number }>()
</script>
<template><component :is="icons[name]" :size="size || 18" :stroke-width="1.65" aria-hidden="true" /></template>

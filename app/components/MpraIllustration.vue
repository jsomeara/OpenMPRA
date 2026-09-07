<script setup lang="ts">
// Decorative assay schematic, not measurements or sequences from the database.
const constructs = [
  { sequence: 'ACGTACGATCGA', signal: 72 },
  { sequence: 'ACGTGCGATCGA', signal: 42 },
  { sequence: 'TGCAATCGGTAC', signal: 88 },
  { sequence: 'TGCAGTCGGTAC', signal: 57 },
  { sequence: 'GATCTAGCATGC', signal: 34 },
  { sequence: 'GATCCAGCATGC', signal: 64 },
]
</script>
<template>
  <figure class="mpra-illustration" aria-label="MPRA schematic: a library of sequence variants is linked to different reporter readouts.">
    <div class="mpra-plate" aria-hidden="true">
      <div class="mpra-plate-top"><span class="mpra-plate-label"><AppIcon name="Dna" :size="16" />MPRA</span><span class="mpra-plate-caption">Sequence → activity</span></div>
      <div class="mpra-column-labels"><span>Sequence library</span><span>Reporter readout</span></div>
      <div class="mpra-lanes">
        <div v-for="(construct, index) in constructs" :key="index" class="mpra-lane" :style="{ '--lane': index, '--signal': `${construct.signal}%` }">
          <div class="mpra-sequence"><span v-for="(base, position) in construct.sequence" :key="position" :class="['mpra-base', `base-${base}`, { 'base-variant': position === 4 }]">{{ base }}</span></div>
          <div class="mpra-connector"><span /></div>
          <div class="mpra-readout"><span class="mpra-signal" /></div>
        </div>
        <span class="mpra-scan" />
      </div>
      <div class="mpra-plate-bottom"><span><i class="mpra-variant-key" />Sequence variant</span></div>
    </div>
  </figure>
</template>

<script setup lang="ts">
import { SITE_DESCRIPTION } from '#shared/site'
useSeoMeta({ title: 'OpenMPRA · Continuously updated MPRA database', description: SITE_DESCRIPTION, ogTitle: 'OpenMPRA · MPRA database', ogDescription: SITE_DESCRIPTION, twitterTitle: 'OpenMPRA · MPRA database', twitterDescription: SITE_DESCRIPTION })
</script>
<template><CatalogBrowser /></template>

<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import { mediaUrl } from './api'
const props = defineProps<{ id: string; kind: string }>()
const url = ref(''), error = ref('')
let generation = 0
watch(() => props.id, async id => {
  const current = ++generation
  if (url.value) URL.revokeObjectURL(url.value)
  url.value = ''; error.value = ''
  try {
    const loaded = await mediaUrl(id)
    if (current === generation) url.value = loaded
    else URL.revokeObjectURL(loaded)
  } catch { error.value = '파일을 불러오지 못했습니다.' }
}, { immediate: true })
onUnmounted(() => { generation++; if (url.value) URL.revokeObjectURL(url.value) })
</script>
<template><p v-if="error" role="alert">{{ error }}</p><img v-else-if="url && kind === 'image'" :src="url" class="scene-image" alt="장면 삽화" /><video v-else-if="url && kind === 'video'" :src="url" controls preload="metadata" class="video-preview"></video><audio v-else-if="url" :src="url" controls preload="metadata"></audio></template>

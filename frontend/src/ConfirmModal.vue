<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'

const props = defineProps<{ title: string; text: string; busy?: boolean }>()
const emit = defineEmits<{ confirm: []; cancel: [] }>()

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && !props.busy) emit('cancel')
}
onMounted(() => window.addEventListener('keydown', onKeydown))
onUnmounted(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <div class="confirm-backdrop" @click.self="!busy && $emit('cancel')">
    <div class="confirm-dialog card bg-base-100" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title" aria-describedby="confirm-text">
      <h2 id="confirm-title">{{ title }}</h2>
      <p id="confirm-text">{{ text }}</p>
      <div class="confirm-actions">
        <button type="button" class="btn" :disabled="busy" autofocus @click="$emit('cancel')">취소</button>
        <button type="button" class="btn btn-primary" :disabled="busy" @click="$emit('confirm')">{{ busy ? '삭제 중…' : '삭제' }}</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.confirm-backdrop{position:fixed;inset:0;z-index:1001;background:rgba(24,37,30,.46);display:grid;place-items:center;padding:20px}
.confirm-dialog{width:min(100%,480px);background:#fffdf9;border-radius:16px;padding:27px;box-shadow:0 20px 70px #18251e44}
.confirm-dialog h2{margin:0 0 12px;font-size:19px;color:#284a3b}
.confirm-dialog p{margin:0 0 24px;line-height:1.6;overflow-wrap:anywhere}
.confirm-actions{display:flex;justify-content:flex-end;gap:9px}
@media(max-width:600px){.confirm-backdrop{padding:10px}.confirm-dialog{padding:20px}}
</style>

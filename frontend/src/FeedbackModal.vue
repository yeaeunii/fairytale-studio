<script setup lang="ts">
defineProps<{ text: string; error?: boolean }>()
defineEmits<{ close: [] }>()
</script>

<template>
  <div class="feedback-backdrop" @click.self="$emit('close')">
    <div class="feedback-dialog card bg-base-100" role="dialog" aria-modal="true" :aria-label="error ? '오류 안내' : '작업 안내'">
      <h2>{{ error ? '오류 상세 내용' : '완료했습니다' }}</h2>
      <div class="feedback-message" :class="{ 'feedback-error': error }"><pre>{{ text }}</pre></div>
      <div class="feedback-actions"><button class="primary btn btn-primary" autofocus @click="$emit('close')">확인</button></div>
    </div>
  </div>
</template>

<style scoped>
.feedback-backdrop{position:fixed;inset:0;z-index:1000;background:rgba(24,37,30,.46);display:grid;place-items:center;padding:20px}
.feedback-dialog{display:flex;flex-direction:column;width:min(100%,760px);max-height:90vh;overflow:hidden;background:#fffdf9;border-radius:16px;padding:27px;box-shadow:0 20px 70px #18251e44}
.feedback-dialog h2{margin:0 0 12px;font-size:19px;color:#284a3b}
.feedback-message{min-height:0;overflow:auto;margin:0 0 20px;padding:14px;border-radius:8px;background:#f4f6f1}
.feedback-message pre{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word;font:inherit;line-height:1.65;user-select:text}
.feedback-error{background:#fff3ef;color:#642f25}
.feedback-actions{flex:none}
.feedback-dialog button{display:block;margin-left:auto}
@media(max-width:600px){.feedback-backdrop{padding:10px}.feedback-dialog{max-height:94vh;padding:20px}}
</style>

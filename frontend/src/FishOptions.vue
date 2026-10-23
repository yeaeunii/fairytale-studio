<script setup lang="ts">
import { computed } from 'vue'
import type { FishOptions } from './types'
const props = defineProps<{ modelValue: FishOptions }>()
const emit = defineEmits<{ 'update:modelValue': [value: FishOptions] }>()
const rates = computed(() => ratesFor(props.modelValue.format))
function ratesFor(format:string) { return format==='opus'?[48000]:format==='mp3'?[32000,44100]:[8000,16000,24000,32000,44100] }
function update(key: keyof FishOptions, value: unknown) {
  const next={...props.modelValue,[key]:value}
  if(key==='format' && !ratesFor(String(value)).includes(props.modelValue.sample_rate)) next.sample_rate=value==='opus'?48000:44100
  emit('update:modelValue',next as FishOptions)
}
</script>
<template>
  <div class="fish-options">
    <section class="option-card card bg-base-100">
      <h3>감정 및 연기 디렉팅</h3><p>캐릭터의 감정과 말투를 고르고 연기 지시를 적어 주세요.</p>
      <div class="option-grid">
        <label>감정<select :value="modelValue.emotion" @change="update('emotion',($event.target as HTMLSelectElement).value)"><option value="neutral">기본</option><option value="happy">기쁨</option><option value="sad">슬픔</option><option value="angry">화남</option><option value="excited">신남</option><option value="calm">차분함</option><option value="surprised">놀람</option><option value="scared">두려움</option></select></label>
        <label>말투<select :value="modelValue.style" @change="update('style',($event.target as HTMLSelectElement).value)"><option value="">기본</option><option value="whispering">속삭임</option><option value="soft tone">부드럽게</option><option value="storytelling">이야기하듯</option><option value="shouting">외치듯</option></select></label>
      </div>
      <label>추가 연기 지시<textarea class="instruction" :value="modelValue.instruction" maxlength="2000" placeholder="예: 비밀을 발견해 들뜬 느낌으로, 조심스럽게" @input="update('instruction',($event.target as HTMLTextAreaElement).value)"></textarea></label>
      <small>{{modelValue.instruction.length.toLocaleString()}} / 2,000자 · 감정 표현은 목소리와 대사에 따라 달라질 수 있습니다.</small>
    </section>
    <section class="option-card card bg-base-100">
      <h3>오디오 미세 조정</h3><p>말하는 속도와 소리 크기를 조절하세요.</p>
      <div class="option-grid">
        <div class="adjust-card"><div class="adjust-head"><strong>속도</strong><span>{{modelValue.speed}}배</span></div><div class="adjust-controls"><input class="range range-primary" aria-label="속도" type="range" min="0.5" max="2" step="0.05" :value="modelValue.speed" @input="update('speed',Number(($event.target as HTMLInputElement).value))"/><input aria-label="속도 숫자 입력" type="number" min="0.5" max="2" step="0.05" :value="modelValue.speed" @input="update('speed',Number(($event.target as HTMLInputElement).value))"/></div><small>0.5배 ~ 2배</small></div>
        <div class="adjust-card"><div class="adjust-head"><strong>음량</strong><span>{{modelValue.volume}} dB</span></div><div class="adjust-controls"><input class="range range-primary" aria-label="음량" type="range" min="-20" max="20" step="1" :value="modelValue.volume" @input="update('volume',Number(($event.target as HTMLInputElement).value))"/><input aria-label="음량 숫자 입력" type="number" min="-20" max="20" step="1" :value="modelValue.volume" @input="update('volume',Number(($event.target as HTMLInputElement).value))"/></div><small>-20 dB ~ +20 dB</small></div>
      </div>
    </section>
    <details class="option-card advanced card bg-base-100"><summary>고급 설정 <small>생성 다양성, 파일 형식 및 샘플레이트</small></summary><div class="option-grid"><label>표현 다양성 (temperature)<input type="number" min="0" max="1" step="0.05" :value="modelValue.temperature" @input="update('temperature',Number(($event.target as HTMLInputElement).value))"/></label><label>샘플링 범위 (top_p)<input type="number" min="0" max="1" step="0.05" :value="modelValue.top_p" @input="update('top_p',Number(($event.target as HTMLInputElement).value))"/></label><label>API 원본 형식<select :value="modelValue.format" @change="update('format',($event.target as HTMLSelectElement).value)"><option value="wav">WAV</option><option value="pcm">PCM</option><option value="mp3">MP3</option><option value="opus">Opus</option></select></label><label>API 샘플레이트<select :value="modelValue.sample_rate" @change="update('sample_rate',Number(($event.target as HTMLSelectElement).value))"><option v-for="rate in rates" :key="rate" :value="rate">{{rate.toLocaleString()}} Hz</option></select></label></div><small>영상 제작용 파일은 기존 규격인 24kHz WAV로 저장됩니다.</small></details>
  </div>
</template>
<style scoped>
.fish-options{display:grid;gap:12px;margin:14px 0;min-width:0}.option-card{min-width:0;border:1px solid #dce7dc;border-radius:12px;padding:20px;background:#fff;box-shadow:0 2px 10px #234b2f08}.option-card h3{font-size:15px;font-weight:750;color:#254d38;margin:0 0 4px}.option-card p{font-size:12px;color:#748576;margin:0 0 16px}.option-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}label{display:flex;flex-direction:column;gap:7px;font-size:12px;font-weight:650;color:#355441;margin:10px 0}select,input[type=number],textarea{width:100%;max-width:100%;border:1px solid #d3e0d3;border-radius:8px;background:#fff;padding:10px;color:#263c2e}textarea.instruction{min-height:125px;resize:vertical}small{color:#778779;font-size:11px;font-weight:400}.adjust-card{min-width:0;background:#f6f9f5;border:1px solid #edf2eb;border-radius:9px;padding:14px}.adjust-head{display:flex;justify-content:space-between;align-items:center;color:#31533d;font-size:12px}.adjust-head span{color:#4b7654;background:#e9f2e8;padding:3px 8px;border-radius:6px}.adjust-controls{display:flex;align-items:center;gap:12px;margin:14px 0 7px}.adjust-controls input[type=range]{flex:1;min-width:0}.adjust-controls input[type=number]{width:60px;text-align:center;padding:6px}.advanced{padding:0}.advanced summary{cursor:pointer;padding:17px 20px;font-size:13px;font-weight:700;color:#31533d}.advanced summary small{float:right;margin-right:6px}.advanced>.option-grid,.advanced>small{margin:0 20px 16px}@media(max-width:900px){.option-grid{grid-template-columns:1fr}.advanced summary small{float:none;display:block}}
</style>

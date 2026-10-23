<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api } from './api'
import FishOptionsForm from './FishOptions.vue'
import MediaPreview from './MediaPreview.vue'
import FeedbackModal from './FeedbackModal.vue'
import { defaultFishOptions, type FishOptions, type LocalizedContent, type ProjectDocument } from './types'
const confirmAction = (message: string) => window.confirm(message)
interface PreviewAsset { id: string; kind: string; metadata: Record<string, any> }
interface PreviewJob { job_id: string; provider?: string; language_code?: string | null; status: string; progress: number; error: string | null; result: { assets?: string[] } | null; preview?: boolean }
const props = defineProps<{ local?: LocalizedContent; document: ProjectDocument | null; changed: boolean; assets?: PreviewAsset[]; jobs?: PreviewJob[] }>()
const emit = defineEmits<{ changed: []; save: []; generate: [extra: Record<string,unknown>]; 'save-generate': [dialogueId: string]; refresh: []; tab: [value: 'create'|'connect'] }>()
interface Profile { profile_id: string; revision: string; name: string; provider?: string; reference_id: string; fish_options: FishOptions }
const profiles = ref<Profile[]>([]), key = ref(''), registered = ref(false), authentication = ref('unverified')
const showKey = ref(false)
const changingKey = ref(false)
const voiceSource = ref<'default'|'catalog'>('default')
const tab = ref<'create'|'connect'>('create'), loaded = ref(false)
const dialogueView = ref<'scene'|'character'>('scene')
const characterQuery = ref(''), selectedCharacter = ref('')
const error = ref(''), message = ref(''), busy = ref(false), name = ref(''), referenceId = ref(''), editing = ref('')
const options = ref(defaultFishOptions()), previewText = ref('달빛이 비추는 숲속에서 작은 토끼가 반짝이는 문을 발견했어요.')
const title = ref(''), language = ref(''), own = ref(true), page = ref(1), total = ref(0), searched = ref(false)
const results = ref<{id:string;name:string;languages:string[]}[]>([])
const fishProfiles = computed(() => profiles.value.filter(p => p.provider === 'fish-audio'))
const latestPreviewJob = computed(() => props.jobs?.filter(job => job.provider === 'fish-audio' && job.preview && job.language_code === props.local?.language_code).at(-1))
function previewAsset(profile: Profile) {
  return props.assets?.find(asset => asset.kind === 'production_preview' &&
    asset.metadata.provider === 'fish-audio' &&
    asset.metadata.profile_id === profile.profile_id &&
    asset.metadata.profile_revision === profile.revision &&
    asset.metadata.language_code === props.local?.language_code &&
    !asset.metadata.trial)
}
function profileDescription(profile: Profile) {
  const options = profile.fish_options
  return [options.emotion !== 'neutral' ? options.emotion : '', options.style, options.instruction]
    .filter(Boolean).join(' · ') || '추가 연기 지시 없음'
}
function profileBindings(profile: Profile) {
  return props.local?.voice_bindings
    .filter(binding => binding.fish_profile_id === profile.profile_id)
    .map(binding => `${props.local?.language_code} · ${props.document?.characters.find(character => character.character_id === binding.speaker_id)?.name ?? binding.speaker_id}`) ?? []
}
const preview = computed(() => prompt(options.value, previewText.value))
function prompt(value: FishOptions, text: string) { return [...[value.emotion,value.style,value.instruction].filter(c=>c && c!=='neutral').map(c=>`[${c.replace(/[\[\]]/g,'')}]`),text].join(' ') }
function selectTab(value: 'create'|'connect') { tab.value=value;emit('tab',value) }
async function refresh() {
  const state = await api<{registered:boolean;authentication:string}>('/fish/key')
  registered.value=state.registered;authentication.value=state.authentication
  profiles.value=await api<Profile[]>('/voices')
  loaded.value=true
}
async function act(action:()=>Promise<void>) {
  if(busy.value) return
  busy.value=true;error.value='';message.value=''
  try { await action() } catch(e) { error.value=e instanceof Error?e.message:String(e) }
  finally { busy.value=false }
}
async function search() {
  try {
    const data=await api<{items:typeof results.value;total:number}>(`/fish/models?${new URLSearchParams({title:title.value,language:language.value,own:String(own.value),page:String(page.value)})}`)
    results.value=data.items;total.value=data.total
    searched.value=true
  } finally { await refresh() }
}
function edit(profile:Profile) { editing.value=profile.profile_id;name.value=profile.name;referenceId.value=profile.reference_id;voiceSource.value=profile.reference_id?'catalog':'default';options.value={...profile.fish_options} }
function selectVoice(voice:{id:string;name:string}) { referenceId.value=voice.id;if(!name.value)name.value=voice.name;searched.value=false }
function reset() {
  editing.value='';name.value='';referenceId.value='';voiceSource.value='default'
  options.value=defaultFishOptions();previewText.value=''
  title.value='';language.value='';own.value=true;page.value=1;total.value=0;searched.value=false;results.value=[]
}
async function saveProfile() {
  if (!name.value.trim()) throw new Error('저장할 이름을 입력하세요.')
  const chosenId = voiceSource.value==='catalog' ? referenceId.value.trim() : ''
  if (voiceSource.value==='catalog' && !chosenId) throw new Error('Fish 목소리를 검색 결과에서 선택하거나 ID를 입력하세요. ID 없이 쓰려면 ‘목소리 지정 안 함’을 선택하세요.')
  if (chosenId && !/^[a-zA-Z0-9_-]{1,128}$/.test(chosenId)) throw new Error('Fish 목소리 ID에는 이름을 적을 수 없습니다. 검색 결과에서 목소리를 선택하세요.')
  const text=previewText.value.trim()
  const saved=await api<Profile>(editing.value?`/fish/voices/${editing.value}`:'/fish/voices',editing.value?'PUT':'POST',{name:name.value.trim(),reference_id:chosenId,fish_options:options.value})
  await refresh()
  emit('refresh')
  reset()
  if (props.document && props.local && !props.changed && registered.value && text) {
    emit('generate',{provider:'fish-audio',profile_id:saved.profile_id,preview_text:text})
    message.value='프로필을 저장하고 미리듣기 생성을 시작했습니다.'
  } else {
    message.value=!registered.value?'프로필을 저장했습니다. 미리듣기를 생성하려면 Fish Audio API Key를 등록하세요.':!props.document||!props.local?'프로필을 저장했습니다. 미리듣기를 생성하려면 프로젝트를 선택하세요.':props.changed?'프로필을 저장했습니다. 프로젝트의 변경 사항을 먼저 저장한 뒤 미리듣기를 생성할 수 있습니다.':'프로필을 저장했습니다. 미리듣기 대사를 입력한 뒤 저장하면 음성을 생성합니다.'
  }
}
function setOverride(line: LocalizedContent['scenes'][number]['dialogues'][number], enabled:boolean) {
  const binding=props.local?.voice_bindings.find(b=>b.speaker_id===line.speaker_id)
  const profile=fishProfiles.value.find(p=>p.profile_id===binding?.fish_profile_id)
  line.fish_options=enabled?{...(profile?.fish_options ?? defaultFishOptions()),emotion:line.emotion==='neutral'?(profile?.fish_options.emotion??'neutral'):line.emotion,speed:line.speed}:null
  emit('changed')
}
function linePrompt(line: LocalizedContent['scenes'][number]['dialogues'][number]) {
  const binding=props.local?.voice_bindings.find(b=>b.speaker_id===line.speaker_id)
  const profile=fishProfiles.value.find(p=>p.profile_id===binding?.fish_profile_id)
  const values={...(line.fish_options??profile?.fish_options??defaultFishOptions())}
  if (!line.fish_options) {
    if(line.emotion && line.emotion!=='neutral') values.emotion=line.emotion
    if(line.speed!==1) values.speed=line.speed
  }
  return prompt(values,line.spoken_text||line.dialogue)
}
type Lines = LocalizedContent['scenes'][number]['dialogues']
const allLines = computed<Lines>(()=>props.local?.scenes.flatMap(scene=>scene.dialogues)??[])
const matchingCharacters = computed(() => props.document?.characters.filter(character => character.name.toLocaleLowerCase().includes(characterQuery.value.trim().toLocaleLowerCase()) || character.character_id.toLocaleLowerCase().includes(characterQuery.value.trim().toLocaleLowerCase())) ?? [])
const dialogueGroups = computed(() => {
  if (!props.local) return []
  if (dialogueView.value === 'scene') return props.local.scenes
  if (!selectedCharacter.value) return []
  return props.local.scenes.map(scene => ({ ...scene, dialogues: scene.dialogues.filter(line => line.speaker_id === selectedCharacter.value) })).filter(scene => scene.dialogues.length)
})
function profileForLine(line: Lines[number]) {
  const id = props.local?.voice_bindings.find(binding => binding.speaker_id === line.speaker_id)?.fish_profile_id
  return fishProfiles.value.some(profile => profile.profile_id === id)
}
function generationBlocker(lines: Lines): string {
  if(!loaded.value) return 'Fish 설정을 읽는 중입니다.'
  if(!props.local || !props.document) return '프로젝트를 먼저 선택하세요.'
  if(props.local.speech_provider!=='fish-audio') return '음성 생성 엔진을 Fish Audio로 선택하고 저장하세요.'
  if(props.changed) return '변경한 엔진·목소리 연결·대사를 먼저 저장하세요.'
  if(!registered.value) return '목소리 만들기 화면에서 API Key를 먼저 등록하세요.'
  if(!lines.length) return '이 장면에 생성할 대사가 없습니다. 장면 편집에서 대사를 추가하세요.'
  const missing=[...new Set(lines.filter(line=>{
    const id=props.local?.voice_bindings.find(binding=>binding.speaker_id===line.speaker_id)?.fish_profile_id
    return !fishProfiles.value.some(profile=>profile.profile_id===id)
  }).map(line=>props.document?.characters.find(character=>character.character_id===line.speaker_id)?.name??line.speaker_id))]
  return missing.length?`목소리가 연결되지 않았습니다: ${missing.join(', ')}`:''
}
onMounted(()=>void act(refresh))
</script>
<template>
  <section class="fish-panel">
    <header><h2>Fish Audio · 목소리와 연기 설정</h2><p>s2.1-pro-free · 무료 개발 모델 / 공정 사용 제한 적용</p><p>생성할 대사가 Fish Audio로 전송됩니다. 무료 일일·월간 할당량은 공개 문서에서 확인되지 않았으며 응답 시간 보장이 없습니다.</p></header>
    <FeedbackModal v-if="error" :text="error" error @close="error=''"/><p v-if="message" role="status">{{message}}</p>
    <div class="fish-steps" role="tablist" aria-label="Fish Audio 음성 관리 단계"><button type="button" role="tab" :aria-selected="tab==='create'" :class="{active:tab==='create'}" @click="selectTab('create')">1. 목소리 만들기 <small>{{fishProfiles.length}}개 저장됨</small></button><button type="button" role="tab" :aria-selected="tab==='connect'" :class="{active:tab==='connect'}" @click="selectTab('connect')">2. 등장인물에 연결 <small v-if="document">{{local?.voice_bindings.filter(binding=>binding.fish_profile_id).length??0}} / {{document.characters.length}}명</small></button></div>
    <template v-if="tab==='create'">
    <fieldset :disabled="busy"><legend>Fish Audio API Key</legend><p>{{registered?'저장된 키 사용 중':'API Key 미등록'}} · {{authentication==='verified'?'인증 확인됨':authentication==='error'?'인증 오류':'인증 확인 전'}}</p><p v-if="registered">음성 생성에는 저장된 키가 자동으로 사용됩니다. 다시 입력할 필요가 없습니다.</p><button v-if="registered && !changingKey" type="button" @click="changingKey=true">키 변경</button><template v-if="!registered || changingKey"><label>{{registered?'새 API Key':'API Key'}}<input v-model="key" :type="showKey?'text':'password'" autocomplete="off" spellcheck="false" placeholder="Fish Audio API Key 입력"/></label><label><span><input v-model="showKey" type="checkbox"/> 입력한 키 표시</span></label><div class="actions"><button type="button" :disabled="!key.trim()" @click="act(async()=>{const replacing=registered;await api('/fish/key','PUT',{key});key='';showKey=false;changingKey=false;await refresh();message=replacing?'새 API Key로 교체 저장했습니다.':'API Key를 저장했습니다.'})">{{registered?'새 키로 교체 저장':'키 저장'}}</button><button v-if="registered" type="button" @click="key='';showKey=false;changingKey=false">취소</button></div></template><div class="actions"><button type="button" :disabled="!registered" @click="act(async()=>{await api('/fish/models?own=true');await refresh();message='API 인증을 확인했습니다. TTS 사용 가능 여부는 생성 시 확인됩니다.'})">인증 확인</button><button type="button" :disabled="!registered" @click="act(async()=>{if(confirmAction('저장된 Fish API Key를 삭제할까요?')){await api('/fish/key','DELETE');key='';showKey=false;changingKey=false;await refresh();message='저장된 API Key를 삭제했습니다.'}})">키 삭제</button></div></fieldset>
    <div class="fish-create-layout"><form class="fish-create-form" novalidate @submit.prevent="act(saveProfile)"><fieldset class="create-fieldset" :disabled="busy">
      <section class="create-card card bg-base-100"><h3>보이스 소스 선택</h3><p class="section-hint">사용할 음성 원본을 선택하고 목소리 설정의 이름을 지정합니다.</p>
      <div class="source-grid"><label class="source-choice" :class="{selected:voiceSource==='default'}"><input v-model="voiceSource" type="radio" value="default"/><span><strong>목소리 지정 안 함</strong><small>ID 없이 Fish 기본 음성으로 생성</small></span></label><label class="source-choice" :class="{selected:voiceSource==='catalog'}"><input v-model="voiceSource" type="radio" value="catalog"/><span><strong>Fish에 저장된 목소리 사용</strong><small>내 Fish Audio 계정에서 목소리를 찾아 선택</small></span></label></div>
      <label class="profile-name">설정 이름<input v-model="name" maxlength="100" placeholder="예: Lulu — 토끼 루루"/></label>
      <p v-if="voiceSource==='default'" class="source-note">이름과 연기 지시를 저장합니다. 새 Fish 목소리가 만들어지는 것은 아니며, 음성 생성 시 목소리 ID 없이 요청합니다.</p>
      <div v-else class="voice-id-search"><label>Fish 목소리 ID<input v-model="referenceId" maxlength="128" placeholder="검색 결과에서 목소리를 선택하세요"/></label><div class="actions"><input v-model="title" maxlength="100" aria-label="Fish 목소리 이름 검색" placeholder="목소리 이름 검색"/><button type="button" :disabled="!registered" @click="act(async()=>{page=1;await search()})">목소리 검색</button></div><div class="actions"><label><span><input v-model="own" type="checkbox"/> 내 Fish 목소리만</span></label><label>언어<select v-model="language"><option value="">모든 언어</option><option value="ko">한국어</option><option value="en">영어</option><option value="es">스페인어</option><option value="ja">일본어</option><option value="zh">중국어</option></select></label></div><p v-if="searched && !results.length">Fish 계정에 해당하는 목소리가 없습니다. 다른 목소리를 찾으려면 ‘내 Fish 목소리만’을 해제하세요.</p><ul v-if="searched" class="voice-search-results"><li v-for="voice in results" :key="voice.id"><button type="button" @click="selectVoice(voice)">{{voice.name}} · {{voice.languages.join(', ') || '언어 정보 없음'}}</button></li></ul><div v-if="searched && total>20" class="actions"><button type="button" :disabled="page<=1" @click="act(async()=>{page--;await search()})">이전</button><span>{{page}} 페이지 · {{total}}개</span><button type="button" :disabled="page*20>=total" @click="act(async()=>{page++;await search()})">다음</button></div></div>
      </section>
      <FishOptionsForm v-model="options"/>
      <section class="create-card preview-card card bg-base-100"><div class="preview-heading"><div><h3>미리 들을 대사</h3><p class="section-hint">선택한 목소리와 연기 지시를 실제 문장으로 확인해 보세요.</p></div><button type="button" @click="previewText=''">내용 비우기</button></div><textarea v-model="previewText" maxlength="1000" aria-label="미리 들을 대사" placeholder="미리 들어볼 대사를 입력하세요"/><details><summary>Fish에 전달할 내용</summary><pre>{{preview}}</pre><p>속도 {{options.speed}}배 · 음량 {{options.volume}} dB · {{options.format}} / {{options.sample_rate}} Hz</p></details><div class="preview-output"><p v-if="latestPreviewJob?.status==='queued'||latestPreviewJob?.status==='running'" role="status">미리듣기 생성 중 · {{Math.round(latestPreviewJob.progress*100)}}%</p><div v-else-if="latestPreviewJob?.status==='completed'" v-for="id in latestPreviewJob.result?.assets ?? []" :key="id"><MediaPreview v-if="props.assets?.some(asset=>asset.id===id)" :id="id" kind="audio"/></div><p v-else>설정을 저장하면 이곳에서 생성된 음성을 들을 수 있습니다.</p></div><div class="preview-actions"><span>목소리 설정은 저장 후 등장인물에 연결할 수 있습니다.</span><button class="btn btn-primary" type="submit">{{editing?'수정 저장':'저장하고 미리듣기 생성'}}</button></div></section>
    </fieldset></form>
    <fieldset class="fish-saved-profiles" :disabled="busy"><legend>저장된 Fish 프로필</legend><p v-if="!fishProfiles.length">아직 저장된 프로필이 없습니다.</p><article v-for="voice in fishProfiles" :key="voice.profile_id" class="fish-voice-card"><div class="fish-profile-header"><div><strong>{{voice.name}}</strong><span>Fish Audio</span><p>{{profileDescription(voice)}}</p></div><div class="actions"><button type="button" @click="edit(voice)">수정</button><button type="button" @click="act(async()=>{if(confirmAction('이 Fish 프로필을 삭제할까요?')){await api(`/voices/${voice.profile_id}?confirm=true`,'DELETE');if(editing===voice.profile_id)reset();await refresh();emit('refresh')}})">삭제</button></div></div><p class="muted">{{voice.reference_id?`Fish 목소리 ID: ${voice.reference_id}`:'목소리 ID 미지정'}}</p><p v-for="binding in profileBindings(voice)" :key="binding"><span class="fish-profile-binding">{{binding}}</span></p><p v-if="!profileBindings(voice).length" class="muted">현재 언어의 등장인물에 연결되지 않았습니다.</p><MediaPreview v-if="previewAsset(voice)" :id="previewAsset(voice)!.id" kind="audio"/><p v-else class="muted">현재 언어의 미리듣기가 아직 없습니다.</p></article></fieldset></div>
    </template>
    <p v-if="tab==='connect' && (!local || !document)">프로젝트를 먼저 선택하세요.</p>
    <template v-if="tab==='connect' && local && document">
      <fieldset><legend>등장인물 연결 · {{local.language_code}}</legend><label v-for="binding in local.voice_bindings" :key="binding.speaker_id">{{document.characters.find(c=>c.character_id===binding.speaker_id)?.name}}<select v-model="binding.fish_profile_id" @change="emit('changed')"><option :value="null">목소리 선택</option><option v-for="voice in fishProfiles" :key="voice.profile_id" :value="voice.profile_id">{{voice.name}}</option></select></label><div class="actions"><button type="button" :disabled="!changed" @click="emit('save')">프로젝트 설정 저장</button><button type="button" :disabled="busy||!!generationBlocker(allLines)" :title="generationBlocker(allLines)" @click="emit('generate',{})">현재 언어 전체 생성</button></div><p v-if="generationBlocker(allLines)" class="blocked-reason" role="status">{{generationBlocker(allLines)}}</p></fieldset>
      <fieldset><legend>대사별 연기 조정</legend><p>기본은 캐릭터 설정을 사용합니다. 개별 설정을 켜면 기존 대사의 감정·속도를 가져옵니다.</p>
        <div class="dialogue-view-switch" role="tablist" aria-label="Fish 대사 보기 방식"><button type="button" role="tab" :aria-selected="dialogueView==='scene'" :class="{active:dialogueView==='scene'}" @click="dialogueView='scene'">씬별 보기</button><button type="button" role="tab" :aria-selected="dialogueView==='character'" :class="{active:dialogueView==='character'}" @click="dialogueView='character'">등장인물별 보기</button></div>
        <div v-if="dialogueView==='character'" class="character-filter"><label>등장인물 검색<input v-model="characterQuery" type="search" placeholder="이름 검색"/></label><label>등장인물 선택<select v-model="selectedCharacter"><option value="">등장인물을 선택하세요</option><option v-for="character in matchingCharacters" :key="character.character_id" :value="character.character_id">{{character.name}}</option></select></label></div>
        <p v-if="dialogueView==='character' && !selectedCharacter">등장인물을 선택하면 모든 씬의 해당 대사를 모아 볼 수 있습니다.</p><p v-else-if="dialogueView==='character' && !dialogueGroups.length">이 등장인물의 대사가 없습니다.</p>
        <details v-for="scene in dialogueGroups" :key="scene.scene_id" :open="dialogueView==='character'"><summary>{{scene.scene_id}} · {{scene.dialogues.length}}개 대사</summary>
          <article v-for="line in scene.dialogues" :key="line.dialogue_id"><strong>{{document.characters.find(c=>c.character_id===line.speaker_id)?.name}}</strong><p>{{line.dialogue}}</p><label>발음용 문구 (비우면 원문 사용)<textarea v-model="line.spoken_text" maxlength="10000" @input="emit('changed')"/></label><label><span><input type="checkbox" :checked="!!line.fish_options" @change="setOverride(line,($event.target as HTMLInputElement).checked)"/> 이 대사에 개별 감정·말투·속도 적용</span></label><FishOptionsForm v-if="line.fish_options" v-model="line.fish_options" @update:model-value="emit('changed')"/><details><summary>Fish에 전달할 내용</summary><pre>{{linePrompt(line)}}</pre></details><div class="actions"><button type="button" :disabled="busy||!!generationBlocker([line])" :title="generationBlocker([line])" @click="emit('generate',{dialogue_id:line.dialogue_id})">대사 생성</button><button type="button" :disabled="busy||!registered||!profileForLine(line)" @click="emit('save-generate',line.dialogue_id)">{{props.changed?'저장 후 이 대사 재생성':'재생성'}}</button></div></article>
          <button v-if="dialogueView==='scene'" type="button" :disabled="busy||!!generationBlocker(scene.dialogues)" :title="generationBlocker(scene.dialogues)" @click="emit('generate',{scene_id:scene.scene_id})">이 장면 생성</button><p v-if="dialogueView==='scene' && generationBlocker(scene.dialogues)" class="blocked-reason" role="status">{{generationBlocker(scene.dialogues)}}</p>
        </details>
      </fieldset>
    </template>
  </section>
</template>
<style scoped>
.fish-steps{display:grid;grid-template-columns:1fr 1fr;gap:10px;background:#f6f8f3;padding:10px;border-radius:10px}.fish-steps button{text-align:left;padding:15px;font-weight:700}.fish-steps button.active{background:#e5eddf;border-color:#a9bba3;color:#315c49}.fish-steps small{display:block;font-size:11px;font-weight:400;margin-top:4px}.blocked-reason{color:#8b4e15;background:#fff6e9;padding:10px;border-radius:6px}.fish-panel{background:#fff;padding:24px;border:1px solid #dce4d8;border-radius:14px;margin:18px 0}header p,fieldset>p{font-size:13px;color:#667565}fieldset{border:1px solid #dce4d8;border-radius:10px;margin:18px 0;padding:18px}legend{font-weight:700;color:#315c49}label{display:flex;flex-direction:column;gap:7px;margin:10px 0}.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}.actions{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:12px 0}input,select,textarea{padding:9px;border:1px solid #cbd5cb;border-radius:6px}input[type=checkbox]{width:auto}textarea{min-height:70px}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f2f6ef;padding:14px}article{border-top:1px solid #dce4d8;padding:18px 0}summary{cursor:pointer;padding:12px 0}.error{color:#a12b2b}button{cursor:pointer}button:disabled{opacity:.5;cursor:default}@media(max-width:650px){.fish-steps,.grid{grid-template-columns:1fr}.fish-panel{padding:12px}}
.fish-voice-card .muted{color:#667565;font-size:13px}.fish-profile-header{display:flex;justify-content:space-between;align-items:flex-start;gap:16px}.fish-profile-header>div:first-child{flex:1}.fish-profile-header span{margin-left:8px;color:#667565;font-size:13px}.fish-profile-header p{margin:8px 0}.fish-profile-binding{display:inline-block;padding:8px 12px;border:1px solid #dce4d8;border-radius:8px}.fish-voice-card audio{width:min(100%,620px)}
.dialogue-view-switch{display:inline-flex;gap:6px;padding:5px;background:#edf4ec;border-radius:10px}.dialogue-view-switch button{border:1px solid transparent;border-radius:7px;padding:8px 14px;background:transparent}.dialogue-view-switch button.active{background:#fff;border-color:#bfd3bd;color:#315c49;font-weight:700}.character-filter{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:14px 0}
.fish-create-layout{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(290px,.85fr);align-items:start;gap:16px;margin-top:12px}.fish-create-layout>*{min-width:0}.fish-create-layout .fish-create-form{margin:0}.fish-create-layout .fish-saved-profiles{position:sticky;top:16px;max-height:calc(100vh - 32px);overflow:auto;margin:0}.fish-create-layout .fish-profile-header{flex-direction:column;gap:5px}.fish-create-layout .fish-profile-header .actions{margin:4px 0}.fish-create-layout .fish-voice-card{overflow-wrap:anywhere}@media(max-width:980px){.fish-create-layout{grid-template-columns:1fr}.fish-create-layout .fish-saved-profiles{position:static;max-height:none}}
.fish-create-layout .fish-voice-card{position:relative}.fish-create-layout .fish-profile-header{display:block}.fish-create-layout .fish-profile-header>div:first-child{padding-right:104px;min-width:0}.fish-create-layout .fish-profile-header .actions{position:absolute;top:12px;right:0;display:flex;gap:5px;flex-wrap:nowrap;margin:0}.fish-create-layout .fish-profile-header .actions button{min-height:28px;padding:4px 8px;font-size:11px;white-space:nowrap}
.fish-create-form{margin:18px 0}.create-fieldset{border:0;padding:0;margin:0;min-width:0}.create-card{border:1px solid #dce7dc;border-radius:12px;padding:20px;background:#fff;box-shadow:0 2px 10px #234b2f08}.create-card h3{margin:0;color:#254d38;font-size:15px;font-weight:750}.section-hint{margin:4px 0 18px;color:#748576;font-size:12px}.source-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.source-choice{display:flex;flex-direction:row;align-items:center;gap:10px;padding:14px;border:1px solid #e1e9df;border-radius:9px;cursor:pointer;margin:0;background:#fafcf9}.source-choice.selected{border-color:#81aa87;background:#f0f7ef;box-shadow:0 0 0 1px #81aa87 inset}.source-choice input{accent-color:#4c8059}.source-choice span{display:grid;gap:3px}.source-choice strong{font-size:12px;color:#2b4a36}.source-choice small{font-size:11px;color:#738578}.profile-name{max-width:100%;margin-top:16px}.source-note{background:#f4f8f2;border-radius:8px;padding:12px}.voice-id-search{background:#f7faf6;border:1px solid #e6eee5;border-radius:9px;padding:15px;margin-top:16px}.voice-id-search>label:first-child{margin-top:0}.voice-id-search .actions{display:flex;gap:9px}.voice-id-search .actions>input{flex:1;min-width:180px}.voice-id-search .actions>button{background:#264936;color:#fff;border-color:#264936}.voice-id-search ul{max-height:220px;overflow:auto;padding-left:20px}.preview-card{margin-top:12px}.preview-heading,.preview-actions{display:flex;justify-content:space-between;align-items:center;gap:14px}.preview-heading button{font-size:12px}.preview-card>textarea{display:block;width:100%;min-height:110px;resize:vertical}.preview-card>details{font-size:12px}.preview-output{margin-top:14px;padding:14px 18px;min-height:56px;border-radius:9px;background:#213a2b;color:#e8f2e9}.preview-output p{margin:0;color:inherit;font-size:12px}.preview-output :deep(audio){width:100%}.preview-actions{margin-top:14px}.preview-actions span{font-size:11px;color:#798879}.preview-actions button{min-width:160px;background:#427550;border-color:#427550;color:#fff}@media(max-width:650px){.source-grid,.character-filter{grid-template-columns:1fr}.preview-heading,.preview-actions{align-items:stretch;flex-direction:column}.create-card{padding:15px}}
</style>

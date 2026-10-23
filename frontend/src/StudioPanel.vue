<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, upload } from './api'
import MediaPreview from './MediaPreview.vue'
import FeedbackModal from './FeedbackModal.vue'
import ConfirmModal from './ConfirmModal.vue'
import FishPanel from './FishPanel.vue'
import type { ProjectDocument, ProjectRecord } from './types'
interface Asset { id: string; kind: string; relative_path: string; metadata: Record<string, any> }
type VoiceKind = 'clone' | 'preset' | 'design'
interface Voice { profile_id: string; revision: string; name: string; kind?: VoiceKind; reference_asset_id: string | null; reference_text: string; reference_language: string; preset_speaker?: string | null; voice_description?: string }
interface VoiceDraft { name: string; kind: VoiceKind; reference_asset_id: string; reference_text: string; reference_language: string; preset_speaker: string; voice_description: string }
interface Job { job_id: string; kind: string; provider?: string; language_code?: string | null; status: string; progress: number; error: string | null; result: any; name?: string | null; preview?: boolean }
interface SpeechStatus { total: number; ready: number; assets: Record<string,string> }
const props = defineProps<{ page: string; record: ProjectRecord | null; initialLanguage?: string }>()
const emit = defineEmits<{ refresh: []; language: [value: string]; dirty: [value: boolean] }>()
const draft = ref<ProjectDocument | null>(null), language = ref('ko-KR'), sceneIndex = ref(0)
const voices = ref<Voice[]>([]), assets = ref<Asset[]>([]), jobs = ref<Job[]>([])
const seenFishFailures = new Set<string>()
let jobsLoaded = false
const voiceTab = ref<'create' | 'connect'>('create')
const sceneTab = ref<'images' | 'dialogue'>('images')
const dialogueView = ref<'scene' | 'character'>('scene')
const characterQuery = ref('')
const selectedCharacter = ref('')
const musicTab = ref<'create' | 'place'>('create')
const speechStatus = ref<SpeechStatus | null>(null)
const sampleJobs = ref<Record<string,string>>({})
const sampleErrors = ref<Record<string,string>>({})
const status = ref<any>(null), error = ref(''), message = ref(''), busy = ref(false), changed = ref(false)
watch(changed, value => emit('dirty', value))
const imageUploadFailures = ref<{ name: string; reason: string }[]>([])
const imageUploadProgress = ref('')
const imageToDelete = ref<Asset | null>(null)
const dragOverSceneId = ref('')
const local = computed(() => draft.value?.localized_content.find(l => l.language_code === language.value))
watch(() => props.initialLanguage, value => { if (value && value !== language.value) language.value = value }, { immediate: true })
watch(language, value => emit('language', value))
const scene = computed(() => draft.value?.scenes[sceneIndex.value])
const sceneText = computed(() => local.value?.scenes.find(s => s.scene_id === scene.value?.scene_id))
type SubtitleChoice = 'none' | 'cozy' | 'highlight' | 'sidecar'
const subtitleChoice = computed<SubtitleChoice>({
  get() {
    const output = draft.value?.output_settings
    return output?.subtitles === 'none' ? 'none' : output?.subtitles === 'sidecar' ? 'sidecar' : output?.subtitle_style === 'highlight' ? 'highlight' : 'cozy'
  },
  set(value) {
    if (!draft.value) return
    draft.value.output_settings.subtitles = value === 'none' ? 'none' : value === 'sidecar' ? 'sidecar' : 'burn_in'
    if (value === 'cozy' || value === 'highlight') draft.value.output_settings.subtitle_style = value
    changed.value = true
  }
})
function firstSubtitleChunk(text: string, limit = 42) {
  const sentence = text.replace(/\s+/g, ' ').match(/[^.!?。！？]+[.!?。！？]*/)?.[0]?.trim() ?? text
  if (sentence.length <= limit) return sentence
  const boundary = sentence.lastIndexOf(' ', limit)
  return sentence.slice(0, boundary >= limit / 2 ? boundary : limit).trim()
}
const previewSubtitle = computed(() => firstSubtitleChunk(sceneText.value?.dialogues.find(line => line.subtitle.trim())?.subtitle ?? '달빛 아래에서 이야기가 시작됩니다.', videoFormat.value === 'shorts' ? 24 : 42))
const matchingCharacters = computed(() => draft.value?.characters.filter(character => character.name.toLocaleLowerCase().includes(characterQuery.value.trim().toLocaleLowerCase()) || character.character_id.toLocaleLowerCase().includes(characterQuery.value.trim().toLocaleLowerCase())) ?? [])
const dialogueGroups = computed(() => {
  if (!local.value) return []
  if (dialogueView.value === 'scene') return sceneText.value ? [sceneText.value] : []
  if (!selectedCharacter.value) return []
  return local.value.scenes.map(item => ({ ...item, dialogues: item.dialogues.filter(line => line.speaker_id === selectedCharacter.value) })).filter(item => item.dialogues.length)
})
const sceneAsset = computed(() => {
  const projectId = draft.value?.project_id
  const imagePath = scene.value?.image_path
  return projectId && imagePath
    ? assets.value.find(asset => asset.kind === 'image' && asset.relative_path.replaceAll('\\','/') === `projects/${projectId}/${imagePath}`)
    : undefined
})
function imageAssetForScene(sceneId: string) {
  const projectId = draft.value?.project_id
  const imagePath = draft.value?.scenes.find(item => item.scene_id === sceneId)?.image_path
  return projectId && imagePath ? assets.value.find(asset => asset.kind === 'image' && asset.relative_path.replaceAll('\\','/') === `projects/${projectId}/${imagePath}`) : undefined
}
function sceneHasImage(imagePath: string) {
  const projectId=draft.value?.project_id
  return !!projectId && assets.value.some(asset => asset.kind==='image' && asset.relative_path.replaceAll('\\','/')===`projects/${projectId}/${imagePath}`)
}
function imageInUse(asset: Asset) {
  const prefix = `projects/${draft.value?.project_id}/`
  const path = asset.relative_path.replaceAll('\\', '/')
  return draft.value?.scenes.some(item => `${prefix}${item.image_path.replaceAll('\\', '/')}` === path) ?? false
}
const savedVoice = (id: string | null) => voices.value.find(voice => voice.profile_id === id)
const previewAsset = (id: string | null) => {
  const voice = savedVoice(id)
  return voice ? assets.value.find(asset => asset.kind === 'production_preview' && asset.metadata.profile_id === id && asset.metadata.profile_revision === voice.revision && asset.metadata.language_code === language.value && !asset.metadata.trial) : undefined
}
const sourcePreviewAsset = (id: string | null) => {
  const voice = savedVoice(id)
  return voice ? assets.value.find(asset => asset.kind === 'preview' && asset.metadata.profile_id === id && asset.metadata.profile_revision === voice.revision && asset.metadata.language_code === language.value && !asset.metadata.trial) : undefined
}
const blankProfile = (): VoiceDraft => ({ name: '', kind: 'preset', reference_asset_id: '', reference_text: '', reference_language: 'ko-KR', preset_speaker: 'Sohee', voice_description: '' })
const profile = ref<VoiceDraft>(blankProfile())
const profileForm = ref<HTMLFormElement | null>(null)
const presetSpeakers = ['Sohee','Vivian','Serena','Uncle_Fu','Dylan','Eric','Ryan','Aiden','Ono_Anna']
const editingProfile = ref('')
const recording = ref(false), recorded = ref<Blob | null>(null)
let recorder: MediaRecorder | null = null, stream: MediaStream | null = null
const musicScope = ref('shared'), musicSeconds = ref(30), musicSeed = ref(1042)
const musicName = ref('')
const musicEditor = ref<HTMLElement | null>(null)
const editingMusicAssetId = ref('')
const musicEditSnapshot = ref('')
const musicJobs = computed(() => jobs.value.filter(job => job.kind === 'music' || job.kind === 'music_batch'))
const activeMusicJobs = computed(() => musicJobs.value.filter(job => job.status === 'queued' || job.status === 'running'))
const failedMusicJobs = computed(() => musicJobs.value.filter(job => job.status === 'failed' || job.status === 'cancelled'))
const musicAssets = computed(() => assets.value.filter(asset => asset.kind === 'music'))
const renderJobs = computed(() => jobs.value.filter(job => job.kind === 'render' && job.language_code === language.value))
const latestRenderJob = computed(() => renderJobs.value[0])
const speechJobs = computed(() => jobs.value.filter(job => job.kind === 'speech' && job.language_code === language.value && !job.preview))
const currentSpeechAsset = (dialogueId: string) => speechStatus.value?.assets[dialogueId]
const availableMusicAssets = computed(() => musicAssets.value.filter(asset => !asset.metadata.language_code || asset.metadata.language_code === language.value))
const musicAsset = (id: string | null | undefined) => availableMusicAssets.value.find(asset => asset.id === id)
function sceneMusicChoice(item: { music_asset_id?: string | null; music_disabled?: boolean }) {
  return item.music_disabled ? '__none__' : item.music_asset_id || '__global__'
}
function setSceneMusicChoice(item: { music_asset_id?: string | null; music_disabled?: boolean }, choice: string) {
  item.music_disabled = choice === '__none__'
  item.music_asset_id = choice === '__none__' || choice === '__global__' ? null : choice
  changed.value = true
}
const musicJson = ref(''), musicBatchScope = ref<'scenes' | 'video'>('scenes')
const includeMusic = ref(true), gain = ref(-18), exportDirectory = ref('')
const videoFormat = ref<'landscape' | 'shorts'>('landscape')
const musicSpec = computed(() => {
  if (!draft.value) return null
  if (musicScope.value === 'language') return local.value?.music_override ?? null
  if (musicScope.value === 'scene') return scene.value?.music ?? null
  return draft.value.music
})
const musicEditState = computed(() => JSON.stringify({
  name: musicName.value.trim(), scope: musicScope.value,
  language: musicScope.value === 'language' ? language.value : null,
  sceneId: musicScope.value === 'scene' ? scene.value?.scene_id : null,
  prompt: musicSpec.value?.music_prompt ?? '', seconds: Number(musicSeconds.value), seed: Number(musicSeed.value),
}))
const musicEditChanged = computed(() => !!editingMusicAssetId.value && musicEditState.value !== musicEditSnapshot.value)
const askConfirm = (text: string) => window.confirm(text)
watch(() => props.record, record => {
  draft.value = record ? structuredClone(JSON.parse(JSON.stringify(record.document))) : null
  draft.value?.localized_content.forEach(item=>{item.speech_provider ??= 'local-qwen'})
  if (draft.value) {
    draft.value.output_settings.subtitle_style ??= 'cozy'
    draft.value.output_settings.subtitle_font ??= 'Malgun Gothic'
    draft.value.output_settings.subtitle_size ??= 38
    draft.value.output_settings.subtitle_margin_v ??= 90
  }
  if (!draft.value?.localized_content.some(l => l.language_code === language.value)) language.value = draft.value?.source_language ?? 'ko-KR'
  sceneIndex.value = Math.min(sceneIndex.value, Math.max(0, (draft.value?.scenes.length ?? 1)-1))
  changed.value = false
  editingMusicAssetId.value = ''
  musicEditSnapshot.value = ''
  void refresh()
}, { immediate: true })
watch(musicScope, () => {
  if (!draft.value) return
  if (musicScope.value === 'language' && local.value && !local.value.music_override) { local.value.music_override = { ...draft.value.music }; changed.value = true }
  if (musicScope.value === 'scene' && scene.value && !scene.value.music) { scene.value.music = { ...draft.value.music }; changed.value = true }
})
async function act(task: () => Promise<void>) {
  if (busy.value) return
  busy.value=true; error.value=''; message.value=''
  try { await task() } catch (e) { error.value=e instanceof Error ? e.message : String(e) }
  finally { busy.value=false }
}
async function refresh() {
  try {
    voices.value=(await api<(Voice & {provider?:string})[]>('/voices')).filter(voice=>voice.provider!=='fish-audio')
    if (props.record) {
      const pid=props.record.document.project_id
      const values=await Promise.all([api<Asset[]>(`/projects/${pid}/assets`),api<Job[]>(`/projects/${pid}/jobs`),api<SpeechStatus>(`/projects/${pid}/speech-status/${language.value}`)])
      assets.value=values[0];jobs.value=values[1];speechStatus.value=values[2]
      for (const job of jobs.value.filter(item => item.provider==='fish-audio' && item.status==='failed')) {
        if (jobsLoaded && !seenFishFailures.has(job.job_id)) error.value=job.error || 'Fish Audio 음성 생성에 실패했습니다.'
        seenFishFailures.add(job.job_id)
      }
      jobsLoaded=true
      for (const [profileId, jobId] of Object.entries(sampleJobs.value)) {
        const job = jobs.value.find(item => item.job_id === jobId)
        if (job?.status === 'completed' || job?.status === 'failed' || job?.status === 'cancelled') {
          if (job.status !== 'completed') sampleErrors.value[profileId] = job.error || '샘플 생성에 실패했습니다.'
          delete sampleJobs.value[profileId]
        }
      }
    }
  } catch (e) { error.value=String(e) }
}
async function loadStatus() { status.value=await api('/studio/status') }
async function save() {
  if (!draft.value || !props.record) return
  await api(`/projects/${draft.value.project_id}`, 'PUT', { revision:props.record.revision, document:draft.value })
  changed.value=false;emit('refresh');message.value='저장했습니다.'
}
async function saveAndRegenerate(dialogueId: string) {
  if (changed.value) await save()
  await submit('speech', { dialogue_id: dialogueId, force: true })
}
function removeLine(sceneId: string, dialogueId: string) {
  const lines = local.value?.scenes.find(item => item.scene_id === sceneId)?.dialogues
  const index = lines?.findIndex(item => item.dialogue_id === dialogueId) ?? -1
  if (lines && index >= 0) { lines.splice(index, 1); changed.value = true }
}
async function deleteSpeechJob(job: Job) {
  if (!draft.value || !askConfirm('실패한 음성 작업 기록을 삭제할까요?')) return
  await act(async () => {
    await api(`/projects/${draft.value!.project_id}/jobs/${job.job_id}`, 'DELETE')
    await refresh()
    message.value='실패한 음성 작업 기록을 삭제했습니다.'
  })
}
function addScene() {
  if (!draft.value) return
  const id=`scene-${crypto.randomUUID().slice(0,8)}`
  draft.value.scenes.push({ scene_id:id, order:draft.value.scenes.length+1, image_path:`images/${id}.png`, motion:'zoom_in', transition_ms:500, music:null })
  draft.value.localized_content.forEach(l=>l.scenes.push({scene_id:id,dialogues:[]}))
  sceneIndex.value=draft.value.scenes.length-1;changed.value=true
}
function moveScene(direction:number) {
  if (!draft.value) return
  const index=sceneIndex.value, next=index+direction
  if (next<0 || next>=draft.value.scenes.length) return
  const [item]=draft.value.scenes.splice(index,1);draft.value.scenes.splice(next,0,item)
  draft.value.scenes.forEach((s,i)=>s.order=i+1);sceneIndex.value=next;changed.value=true
}
function removeScene() {
  if (!draft.value || !scene.value || !confirm('모든 언어에서 이 장면을 제거할까요? 기존 생성 파일은 보존합니다.')) return
  const id=scene.value.scene_id
  draft.value.scenes=draft.value.scenes.filter(s=>s.scene_id!==id)
  draft.value.scenes.forEach((s,i)=>s.order=i+1)
  draft.value.localized_content.forEach(l=>l.scenes=l.scenes.filter(s=>s.scene_id!==id))
  sceneIndex.value=0;changed.value=true
}
function addLine() {
  if (!sceneText.value || !draft.value) return
  sceneText.value.dialogues.push({dialogue_id:`line-${crypto.randomUUID().slice(0,8)}`,speaker_id:draft.value.characters[0].character_id,dialogue:'새 대사',subtitle:'새 대사',spoken_text:null,emotion:'neutral',speed:1,pause_after_ms:300,subtitle_offset_ms:0});changed.value=true
}
function addCharacter() {
  const name=prompt('캐릭터 이름')?.trim()
  if (!name || !draft.value) return
  const id=`character-${crypto.randomUUID().slice(0,8)}`
  draft.value.characters.push({character_id:id,name,role:'character'})
  draft.value.localized_content.forEach(l=>l.voice_bindings.push({speaker_id:id,voice_profile_id:null}));changed.value=true
}
async function uploadImages(files: File[]) {
  if (!files.length || !draft.value || busy.value) return
  await act(async()=> {
    imageUploadFailures.value = []
    let uploaded = 0
    try {
      for (const [index, file] of files.entries()) {
        imageUploadProgress.value = `${index + 1} / ${files.length} · ${file.name}`
        if (!file.size || file.size > 20 * 1024 * 1024) {
          imageUploadFailures.value.push({ name: file.name, reason: file.size ? '파일당 20MiB 이하만 업로드할 수 있습니다.' : '빈 파일입니다.' })
          continue
        }
        try {
          const form = new FormData()
          form.append('file', file, file.name)
          const asset = await upload<Asset>(`/projects/${draft.value!.project_id}/image-library`, form)
          assets.value.unshift(asset)
          uploaded++
        } catch (cause) {
          imageUploadFailures.value.push({ name: file.name, reason: cause instanceof Error ? cause.message : '업로드에 실패했습니다.' })
        }
      }
    } finally {
      imageUploadProgress.value = ''
      await refresh()
    }
    message.value=`이미지 ${uploaded}장 업로드 완료${imageUploadFailures.value.length ? `, ${imageUploadFailures.value.length}장 실패` : ''}.`
  })
}
function deleteLibraryImage(asset: Asset) {
  if (!draft.value || imageInUse(asset)) return
  imageToDelete.value = asset
}
async function confirmLibraryImageDeletion() {
  const asset = imageToDelete.value
  if (!asset || !draft.value || imageInUse(asset)) return
  imageToDelete.value = null
  await act(async()=> {
    await api(`/projects/${draft.value!.project_id}/image-library/${asset.id}`, 'DELETE')
    assets.value = assets.value.filter(item => item.id !== asset.id)
    message.value='사용하지 않는 이미지를 삭제했습니다.'
  })
}
async function selectImages(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  await uploadImages(files)
}
function startImageDrag(event: DragEvent, assetId: string) {
  event.dataTransfer?.setData('application/x-fairytale-image', assetId)
  if (event.dataTransfer) event.dataTransfer.effectAllowed='copy'
}
function assignImageToScene(assetId: string, sceneId: string) {
  const projectId = draft.value?.project_id
  const asset = assets.value.find(item => item.id === assetId && item.kind === 'image')
  const targetScene = draft.value?.scenes.find(item => item.scene_id === sceneId)
  const projectPrefix = projectId ? `projects/${projectId}/` : ''
  const normalizedPath=asset?.relative_path.replaceAll('\\','/')
  if (!asset || !targetScene || !projectPrefix || !normalizedPath?.startsWith(projectPrefix)) {
    error.value='이미지를 이 씬에 배치하지 못했습니다.'
    return
  }
  targetScene.image_path=normalizedPath.slice(projectPrefix.length)
  sceneIndex.value=draft.value!.scenes.findIndex(item=>item.scene_id===sceneId)
  changed.value=true
  error.value=''
  message.value=`${sceneId} 씬에 이미지를 배치했습니다. 원고·설정 저장을 눌러 저장하세요.`
}
function dropImageOnScene(event: DragEvent, sceneId: string) {
  dragOverSceneId.value=''
  const assetId=event.dataTransfer?.getData('application/x-fairytale-image')
  if (assetId) assignImageToScene(assetId,sceneId)
}
function dropOnImageLibrary(event: DragEvent) {
  const files=Array.from(event.dataTransfer?.files ?? [])
  if (files.length) void uploadImages(files)
}
async function referenceUpload(file:Blob,name:string) {
  const form=new FormData();form.append('file',file,name)
  const asset=await upload<Asset>('/voices/reference',form);profile.value.reference_asset_id=asset.id;message.value='참조 음성을 등록했습니다.'
}
async function selectReference(event:Event) {
  const file=(event.target as HTMLInputElement).files?.[0]
  if(file) await act(()=>referenceUpload(file,file.name))
}
async function record() {
  await act(async()=> {
    if(recording.value) {recorder?.stop();recording.value=false;return}
    stream=await navigator.mediaDevices.getUserMedia({audio:true})
    recorder=new MediaRecorder(stream);const chunks:Blob[]=[]
    recorder.ondataavailable=e=>chunks.push(e.data)
    recorder.onstop=()=> {recorded.value=new Blob(chunks,{type:recorder?.mimeType || 'audio/webm'});stream?.getTracks().forEach(t=>t.stop())}
    recorder.start();recording.value=true
  })
}
async function saveProfile() {
  const body = { ...profile.value, reference_asset_id: profile.value.kind === 'clone' ? profile.value.reference_asset_id || null : null,
    reference_text: profile.value.kind === 'clone' ? profile.value.reference_text : '',
    preset_speaker: profile.value.kind === 'preset' ? profile.value.preset_speaker : null,
    voice_description: profile.value.kind === 'design' ? profile.value.voice_description : '' }
  const saved = await api<Voice>(editingProfile.value?`/voices/${editingProfile.value}`:'/voices',editingProfile.value?'PUT':'POST',body)
  editingProfile.value='';profile.value=blankProfile();await refresh();message.value='음성 프로필을 저장했습니다.'
  if (draft.value) await ensureSample(saved.profile_id)
}
function editProfile(voice: Voice) {
  editingProfile.value=voice.profile_id
  profile.value={name:voice.name,kind:voice.kind ?? 'clone',reference_asset_id:voice.reference_asset_id ?? '',reference_text:voice.reference_text ?? '',reference_language:voice.reference_language ?? 'ko-KR',preset_speaker:voice.preset_speaker ?? 'Sohee',voice_description:voice.voice_description ?? ''}
  void nextTick(() => {
    profileForm.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    profileForm.value?.querySelector<HTMLInputElement>('input')?.focus({ preventScroll: true })
  })
}
function cancelProfileEdit() {
  editingProfile.value=''
  profile.value=blankProfile()
}
async function submit(kind:string, extra:Record<string,unknown>={}) {
  if (!draft.value) throw new Error('프로젝트를 먼저 선택하세요.')
  if (changed.value) throw new Error('변경 내용을 먼저 저장하세요.')
  const result = await api<{job_id:string}>(`/projects/${draft.value.project_id}/jobs`,'POST',{kind,language_code:language.value,provider:kind==='music'?'local-ace':local.value?.speech_provider??'local-qwen',...extra})
  message.value=kind==='music'?`음악 생성 요청을 접수했습니다. 작업 번호: ${result.job_id.slice(0,8)}. 아래에서 진행 상태를 확인하세요.`:kind==='render'?`영상 제작을 요청했습니다. 작업 번호: ${result.job_id.slice(0,8)}. 영상 제작 작업에서 진행 상태와 오류를 확인하세요.`:'대사 음성 생성 작업을 시작했습니다. 진행 상태를 대사·자막·음성 화면에서 확인하세요.'
  await refresh()
}
function musicJobError(job: Job) {
  const detail = job.error || '실패 이유를 확인할 수 없습니다.'
  if (detail.includes('Main model not found') || detail.includes('offline_connect')) return '이 작업은 기본 모델 구성이 빠져 있을 때 실패했습니다. 설치된 모델로 다시 시도할 수 있습니다.'
  if (detail.includes('ACE-Step') && detail.includes('acestep-v15-turbo')) return 'ACE-Step 모델 파일이 설치되지 않았습니다. 모델 설치 후 다시 시도하세요.'
  return detail.split(/\r?\n/).filter(Boolean).pop() || detail
}
async function deleteMusic(asset: Asset) {
  if (!draft.value || !askConfirm('이 음악을 로컬 저장소에서도 삭제할까요? 삭제한 음악은 다시 생성해야 합니다.')) return
  await act(async () => {
    await api(`/projects/${draft.value!.project_id}/music/${asset.id}`, 'DELETE')
    await refresh()
    message.value='음악 파일을 삭제했습니다.'
  })
}
async function retryMusic(job: Job) {
  await act(async () => {
    const result = await api<{job_id:string}>(`/jobs/${job.job_id}/retry`, 'POST')
    await refresh()
    message.value=`음악 생성을 다시 요청했습니다. 작업 번호: ${result.job_id.slice(0,8)}.`
  })
}
async function deleteMusicJob(job: Job) {
  if (!draft.value || !askConfirm('실패·취소 작업 기록과 사용하지 않는 임시 음악 파일을 삭제할까요?')) return
  await act(async () => {
    await api(`/projects/${draft.value!.project_id}/jobs/${job.job_id}`, 'DELETE')
    await refresh()
    message.value='작업 기록을 삭제했습니다.'
  })
}
async function createMusicBatch() {
  if (!draft.value) return
  let raw: unknown
  try { raw=JSON.parse(musicJson.value) } catch { throw new Error('올바른 JSON 배열을 입력하세요.') }
  if (!Array.isArray(raw) || !raw.length || raw.length > 100) throw new Error('음악 JSON은 1~100개 항목의 배열이어야 합니다.')
  const ordered=[...draft.value.scenes].sort((a,b)=>a.order-b.order)
  if (musicBatchScope.value==='scenes' && raw.length!==ordered.length) throw new Error(`장면별 음악은 장면 ${ordered.length}개와 JSON 항목 수가 같아야 합니다.`)
  if (musicBatchScope.value==='video' && raw.length!==1) throw new Error('영상 전체 음악은 JSON 항목 한 개만 입력하세요.')
  const items=raw.map((entry, index) => {
    if (!entry || typeof entry!=='object' || Array.isArray(entry)) throw new Error(`${index+1}번째 항목이 객체가 아닙니다.`)
    const item=entry as Record<string,unknown>
    const title=typeof item.title==='string' ? item.title.trim() : ''
    const description=typeof item.description==='string' ? item.description.trim() : ''
    const duration=Number(item.duration)
    if (!title || title.length>100 || !description || description.length>2000 || !Number.isFinite(duration) || duration<10 || duration>120) throw new Error(`${index+1}번째 음악의 제목·설명·길이를 확인하세요. 길이는 10~120초입니다.`)
    return {music_name:title,prompt:description,seconds:duration,seed:Math.floor(Math.random()*2147483647),scene_id:musicBatchScope.value==='scenes'?ordered[index].scene_id:null,whole_video:musicBatchScope.value==='video'}
  })
  if (changed.value) throw new Error('프로젝트 변경 사항을 먼저 저장하세요.')
  const result=await api<{job_id:string}>(`/projects/${draft.value.project_id}/jobs`,'POST',{kind:'music_batch',provider:'local-ace',language_code:null,items})
  await refresh()
  message.value=`음악 ${items.length}곡을 JSON 순서대로 생성합니다. 완성되면 아래 배치 화면에서 곡을 선택하세요. 작업 ${result.job_id.slice(0,8)}`
}
async function createMusic() {
  if (!musicName.value.trim()) throw new Error('음악 이름을 입력하세요.')
  if (editingMusicAssetId.value && !musicEditChanged.value) throw new Error('설정을 수정한 뒤 다시 만들 수 있습니다.')
  if (changed.value) await save()
  await submit('music', {music_name:musicName.value.trim(),language_code:musicScope.value==='language'?language.value:null,scene_id:musicScope.value==='scene'?scene.value?.scene_id:null,seconds:musicSeconds.value,seed:musicSeed.value})
  musicName.value = ''
  editingMusicAssetId.value = ''
  musicEditSnapshot.value = ''
}
async function editMusic(asset: Asset) {
  musicName.value = asset.metadata.name || ''
  musicScope.value = asset.metadata.scene_id ? 'scene' : asset.metadata.language_code ? 'language' : 'shared'
  if (asset.metadata.language_code) language.value = asset.metadata.language_code
  if (asset.metadata.scene_id) sceneIndex.value = Math.max(0, draft.value?.scenes.findIndex(item=>item.scene_id===asset.metadata.scene_id) ?? 0)
  await nextTick()
  if (musicSpec.value) { musicSpec.value.music_prompt = asset.metadata.music_prompt || asset.metadata.prompt || ''; changed.value = true }
  musicSeconds.value = asset.metadata.duration || 30
  musicSeed.value = asset.metadata.seed ?? 1042
  editingMusicAssetId.value = asset.id
  musicEditSnapshot.value = musicEditState.value
  musicTab.value = 'create'
  await nextTick()
  musicEditor.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}
async function ensureSample(profileId: string) {
  if (!draft.value || !savedVoice(profileId) || previewAsset(profileId) || sampleJobs.value[profileId]) return
  delete sampleErrors.value[profileId]
  const text = language.value === 'en-US' ? 'Hello, let us begin our story.' : language.value === 'es-ES' ? 'Hola, vamos a empezar nuestro cuento.' : '안녕하세요. 우리 이야기를 시작해 볼까요?'
  try {
    const result = await api<{job_id:string}>(`/projects/${draft.value.project_id}/jobs`, 'POST', {kind:'speech',language_code:language.value,provider:'local-qwen',preview_text:text,profile_id:profileId})
    sampleJobs.value[profileId] = result.job_id
    message.value='목소리 샘플을 준비합니다. 첫 생성에는 시간이 걸릴 수 있습니다.'
    await refresh()
  } catch (cause) { sampleErrors.value[profileId] = cause instanceof Error ? cause.message : '샘플 생성 요청에 실패했습니다.' }
}
function sampleJob(profileId: string) {
  const jobId = sampleJobs.value[profileId]
  return jobId ? jobs.value.find(job => job.job_id === jobId) : undefined
}
function sampleProgress(profileId: string) {
  return Math.round(Math.min(1, Math.max(0, sampleJob(profileId)?.progress ?? 0)) * 100)
}
function selectBinding(profileId: string | null) {
  changed.value = true
  if (profileId) void ensureSample(profileId)
}
async function speechUpload(event:Event,id:string) {
  const file=(event.target as HTMLInputElement).files?.[0]
  if (!file || !draft.value) return
  if(changed.value){error.value='먼저 원고를 저장하세요.';return}
  await act(async()=>{const form=new FormData();form.append('file',file);form.append('language_code',language.value);form.append('dialogue_id',id);await upload(`/projects/${draft.value!.project_id}/speech-upload`,form);await refresh()})
}
let interval:ReturnType<typeof setInterval>
onMounted(()=> {void act(loadStatus);interval=setInterval(()=>void refresh(),2500)})
onUnmounted(()=>{clearInterval(interval);stream?.getTracks().forEach(t=>t.stop())})
</script>

<template>
  <section class="studio-panel">
    <ConfirmModal v-if="imageToDelete" title="이미지를 삭제할까요?" :text="`이미지 ‘${imageToDelete.metadata.original_name || imageToDelete.relative_path.split(/[\\/]/).pop()}’를 보관함과 로컬 저장소에서 삭제합니다.`" :busy="busy" @cancel="imageToDelete=null" @confirm="confirmLibraryImageDeletion" />
    <FeedbackModal v-if="error || message" :text="error || message" :error="!!error" @close="error='';message=''" />
    <div v-if="draft && page !== 'settings'" class="panel studio-toolbar"><strong>{{ local?.title }}</strong><select v-model="language" aria-label="작업 언어"><option v-for="l in draft.localized_content" :key="l.language_code" :value="l.language_code">{{ l.language_code }}</option></select><button class="primary" :disabled="busy || !changed" @click="act(save)">원고·설정 저장</button><span v-if="changed">저장 전 변경 있음</span></div>
    <p v-if="!draft && page !== 'settings' && page !== 'voices'" class="panel">프로젝트 화면에서 작업할 동화를 먼저 선택하세요.</p>

    <div v-if="local && (page==='voices'||page==='scenes')" class="panel"><label>음성 생성 엔진<select v-model="local.speech_provider" @change="changed=true"><option value="local-qwen">로컬 음성 생성 (Qwen3-TTS)</option><option value="fish-audio">Fish Audio</option></select></label><p v-if="changed" class="muted">엔진과 캐릭터 연결 변경을 저장한 후 생성하세요.</p><button :disabled="busy||!changed" @click="act(save)">프로젝트 설정 저장</button></div>

    <template v-if="page === 'scenes' && draft">
      <div class="panel voice-steps" role="tablist" aria-label="장면 편집 단계"><button type="button" role="tab" :aria-selected="sceneTab==='images'" :class="{active:sceneTab==='images'}" @click="sceneTab='images'">1. 이미지 업로드·배치 <small>{{draft.scenes.filter(s=>sceneHasImage(s.image_path)).length}} / {{draft.scenes.length}}장</small></button><button type="button" role="tab" :aria-selected="sceneTab==='dialogue'" :class="{active:sceneTab==='dialogue'}" @click="sceneTab='dialogue'">2. 대사·자막·음성 <small>{{speechStatus?.ready ?? 0}} / {{speechStatus?.total ?? 0}}개 준비</small></button></div>
      <div v-if="sceneTab==='images'" class="scene-workspace">
        <div class="scene-editor-column">
          <div class="panel">
            <div class="actions"><button @click="addScene">＋ 장면 추가</button><button @click="addCharacter">＋ 캐릭터 추가</button><button @click="moveScene(-1)">장면 앞으로</button><button @click="moveScene(1)">장면 뒤로</button><button @click="removeScene">장면 삭제</button></div>
            <p class="muted">씬을 선택한 뒤 오른쪽 보관함의 이미지를 끌어다 놓으세요.</p>
            <div class="language-tabs"><button v-for="(s,i) in draft.scenes" :key="s.scene_id" :class="['scene-drop-tab',{active:sceneIndex===i,'drag-over':dragOverSceneId===s.scene_id}]" @click="sceneIndex=i" @dragover.prevent="dragOverSceneId=s.scene_id" @dragleave="dragOverSceneId=''" @drop.prevent="dropImageOnScene($event,s.scene_id)">{{ i+1 }}. {{ s.scene_id }}<small v-if="sceneHasImage(s.image_path)">이미지 있음</small></button></div>
            <template v-if="scene"><div class="scene-image-drop" :class="{'drag-over':dragOverSceneId===scene.scene_id}" @dragover.prevent="dragOverSceneId=scene.scene_id" @dragleave="dragOverSceneId=''" @drop.prevent="dropImageOnScene($event,scene.scene_id)"><MediaPreview v-if="sceneAsset" :id="sceneAsset.id" kind="image"/><p v-else>이미지가 배치되지 않았습니다.</p><small>이미지를 이 영역에 놓아 {{ scene.scene_id }} 씬에 배치</small></div><div class="editor-grid"><label>이미지 움직임<select v-model="scene.motion" @change="changed=true"><option value="none">고정</option><option value="zoom_in">확대</option><option value="zoom_out">축소</option><option value="pan_left">왼쪽 이동</option><option value="pan_right">오른쪽 이동</option></select></label><label>장면 전환 (ms, 영상에서는 최대 1000)<input v-model.number="scene.transition_ms" type="number" min="0" max="1000" @input="changed=true"/></label></div></template>
          </div>
        </div>
        <aside class="panel image-library" @dragover.prevent @drop.prevent="dropOnImageLibrary">
          <h2>이미지 보관함</h2>
          <p class="muted">파일 탐색기에서 여러 장을 선택하거나 이곳에 끌어다 놓으세요. PNG/JPEG/WebP, 각 파일 최대 20MiB.</p>
          <label class="image-library-upload">이미지 여러 장 업로드<input type="file" accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp" multiple :disabled="busy" @change="selectImages"/></label>
          <div v-if="imageUploadProgress" class="muted" role="status">업로드 중: {{imageUploadProgress}}</div>
          <div v-if="imageUploadFailures.length" class="message error" role="alert"><strong>업로드하지 못한 파일</strong><p v-for="(failure,index) in imageUploadFailures" :key="`${failure.name}-${index}`">{{failure.name}}: {{failure.reason}}</p></div>
          <p class="muted">업로드된 파일은 로컬에 보관됩니다. 사용하지 않는 이미지는 아래에서 삭제할 수 있습니다.</p>
          <p v-if="!assets.some(asset=>asset.kind==='image')" class="muted">아직 업로드된 이미지가 없습니다.</p>
          <div v-for="asset in assets.filter(item=>item.kind==='image')" :key="asset.id" class="image-library-item"><button type="button" class="image-library-card" draggable="true" :title="`드래그해서 ${scene?.scene_id ?? '씬'}에 배치하거나 눌러 배치`" @dragstart="startImageDrag($event,asset.id)" @click="scene && assignImageToScene(asset.id,scene.scene_id)"><MediaPreview :id="asset.id" kind="image"/><span>{{asset.metadata.original_name || asset.relative_path.replaceAll('\\','/').split('/').pop()}}</span><small>{{imageInUse(asset)?'씬에서 사용 중':'씬에 배치'}}</small></button><button v-if="asset.metadata.library" type="button" class="image-library-delete" :disabled="busy||imageInUse(asset)" :title="imageInUse(asset)?'씬에서 사용 중인 이미지는 삭제할 수 없습니다.':'사용하지 않는 이미지 삭제'" @click="deleteLibraryImage(asset)">삭제</button></div>
        </aside>
      </div>
      <div v-if="sceneTab==='dialogue'" class="panel">
        <h2>대사·자막·동화 음성 · {{language}}</h2><p v-if="local?.speech_provider==='fish-audio'" class="muted">Fish 감정·말투·속도는 음성 관리 → 대사별 연기 조정에서 설정하세요.</p>
        <p class="muted">목소리 미리듣기와 실제 대사 음성은 다릅니다. 현재 원고에 맞는 음성을 생성해야 영상에 넣을 수 있습니다.</p>
        <div class="dialogue-view-switch" role="tablist" aria-label="대사 보기 방식"><button type="button" :class="{active:dialogueView==='scene'}" :aria-selected="dialogueView==='scene'" role="tab" @click="dialogueView='scene'">씬별 보기</button><button type="button" :class="{active:dialogueView==='character'}" :aria-selected="dialogueView==='character'" role="tab" @click="dialogueView='character'">등장인물별 보기</button></div>
        <div v-if="dialogueView==='scene'" class="language-tabs"><button v-for="(s,i) in draft.scenes" :key="s.scene_id" :class="{active:sceneIndex===i}" @click="sceneIndex=i">{{i+1}}. {{s.scene_id}}</button></div>
        <div v-else class="character-filter"><label>등장인물 검색<input v-model="characterQuery" type="search" placeholder="등장인물 이름 검색"/></label><label>등장인물 선택<select v-model="selectedCharacter"><option value="">등장인물을 선택하세요</option><option v-for="character in matchingCharacters" :key="character.character_id" :value="character.character_id">{{character.name}}</option></select></label></div>
        <p>현재 원고 음성 {{speechStatus?.ready ?? 0}} / {{speechStatus?.total ?? 0}}개 준비됨</p>
        <div class="actions"><button class="primary" :disabled="busy||changed||!speechStatus?.total" @click="act(()=>submit('speech'))">현재 언어 전체 대사 음성 생성</button><button v-if="scene" :disabled="busy||changed" @click="act(()=>submit('speech',{scene_id:scene?.scene_id}))">선택 장면 음성 생성</button></div>
        <p v-if="changed" class="muted">원고 변경 사항을 먼저 저장하세요.</p>
        <article v-for="job in speechJobs.filter(j=>j.status==='queued'||j.status==='running'||j.status==='failed')" :key="job.job_id" class="music-job"><strong>음성 작업 {{job.job_id.slice(0,8)}}</strong><span>{{job.status==='queued'?'대기 중':job.status==='running'?'생성 중':'실패'}} · {{Math.round(job.progress*100)}}%</span><progress v-if="job.status!=='failed'" :value="job.progress" max="1"/><p v-if="job.error" class="message error">{{job.error}}</p><button v-if="job.status==='failed'" type="button" :disabled="busy" @click="deleteSpeechJob(job)">확인 후 기록 삭제</button></article>
      </div>
      <div v-if="sceneTab==='dialogue' && local" class="panel">
        <div v-if="dialogueView==='scene'" class="actions"><button @click="addLine">＋ 대사 추가</button><button :disabled="busy||changed" @click="act(()=>submit('speech',{scene_id:scene?.scene_id}))">이 장면 음성 생성</button></div>
        <p v-if="dialogueView==='character' && !selectedCharacter" class="muted">위에서 등장인물을 검색하고 선택하면 해당 인물의 대사를 모든 씬에서 모아 볼 수 있습니다.</p>
        <p v-else-if="dialogueView==='character' && !dialogueGroups.length" class="muted">이 등장인물의 대사가 없습니다.</p>
        <section v-for="group in dialogueGroups" :key="group.scene_id" class="dialogue-group">
          <h3 v-if="dialogueView==='character'">{{draft.scenes.findIndex(item=>item.scene_id===group.scene_id)+1}}. {{group.scene_id}} <small>{{group.dialogues.length}}개 대사</small></h3>
          <article v-for="line in group.dialogues" :key="line.dialogue_id" class="line-editor">
            <div class="editor-grid"><label>화자<select v-model="line.speaker_id" @change="changed=true"><option v-for="c in draft.characters" :key="c.character_id" :value="c.character_id">{{ c.name }}</option></select></label><label v-if="local.speech_provider!=='fish-audio'">속도<input v-model.number="line.speed" type="number" min="0.5" max="2" step="0.05" @input="changed=true"/></label></div>
            <label>대사<textarea v-model="line.dialogue" @input="changed=true"/></label><label>자막<textarea v-model="line.subtitle" @input="changed=true"/></label>
            <div class="editor-grid"><label v-if="local.speech_provider!=='fish-audio'">감정 (Qwen Base는 직접 적용 미지원)<input v-model="line.emotion" @input="changed=true"/></label><label>자막 타이밍 보정 ms<input v-model.number="line.subtitle_offset_ms" type="number" min="-5000" max="5000" @input="changed=true"/></label></div>
            <label>대사 뒤 쉼 ms<input v-model.number="line.pause_after_ms" type="number" min="0" max="10000" @input="changed=true"/></label>
            <div class="actions"><button :disabled="busy" @click="act(()=>saveAndRegenerate(line.dialogue_id))">{{changed?'변경 저장 후 이 대사 재생성':'이 대사 재생성'}}</button><button @click="removeLine(group.scene_id,line.dialogue_id)">대사 삭제</button></div>
            <label>직접 녹음한 대사 연결 (선택)<input type="file" accept=".wav,.mp3" @change="speechUpload($event,line.dialogue_id)"/></label><MediaPreview v-if="currentSpeechAsset(line.dialogue_id)" :id="currentSpeechAsset(line.dialogue_id)!" kind="audio"/>
          </article>
        </section>
      </div>
    </template>

    <template v-if="page==='voices'">
      <FishPanel v-if="!local || local.speech_provider==='fish-audio'" :local="local" :document="draft" :changed="changed" :assets="assets" :jobs="jobs" @changed="changed=true" @save="act(save)" @generate="extra=>act(()=>submit('speech',extra))" @save-generate="id=>act(()=>saveAndRegenerate(id))" @refresh="refresh"/>
    </template>
    <template v-if="page === 'voices' && (!local || local.speech_provider!=='fish-audio')">
      <div class="panel voice-steps" role="tablist" aria-label="음성 관리 단계"><button type="button" role="tab" :aria-selected="voiceTab==='create'" :class="{active:voiceTab==='create'}" @click="voiceTab='create'">1. 목소리 만들기 <small>{{ voices.length }}개 저장됨</small></button><button type="button" role="tab" :aria-selected="voiceTab==='connect'" :class="{active:voiceTab==='connect'}" @click="voiceTab='connect'">2. 등장인물에 연결 <small v-if="draft">{{local?.voice_bindings.filter(b=>b.voice_profile_id).length ?? 0}} / {{draft.characters.length}}명</small></button></div>
      <div v-if="voiceTab==='create'" class="local-voice-layout"><form ref="profileForm" class="panel" @submit.prevent="act(saveProfile)"><h2>{{ editingProfile?'음성 프로필 수정':'캐릭터 목소리 만들기' }}</h2><label>프로필 이름<input v-model="profile.name" required maxlength="100" placeholder="예: 루루"/></label><label>목소리 방식<select v-model="profile.kind"><option value="preset">CustomVoice · 준비된 목소리</option><option value="design">VoiceDesign · 설명으로 만들기</option><option value="clone">Base · 내 녹음 복제</option></select></label>
        <template v-if="profile.kind==='preset'"><label>준비된 목소리<select v-model="profile.preset_speaker"><option v-for="speaker in presetSpeakers" :key="speaker" :value="speaker">{{speaker}}</option></select></label><p class="muted">한국어 기본 목소리는 Sohee입니다. 다른 목소리의 한국어 발음은 생성 후 확인하세요.</p></template>
        <template v-else-if="profile.kind==='design'"><label>목소리 설명<input v-model="profile.voice_description" required maxlength="500" placeholder="예: 밝고 장난기 있는 어린 토끼의 높은 목소리"/></label><p class="muted">설명에 따라 새 음성을 만듭니다. 대사마다 음색이 조금 달라질 수 있습니다.</p></template>
        <template v-else><div class="actions"><button type="button" :disabled="busy" @click="record">{{recording?'녹음 정지':'마이크 녹음'}}</button><button v-if="recorded" type="button" @click="act(()=>referenceUpload(recorded!,'recording.webm'))">녹음 등록</button></div><label>참조 음성 파일 (최대 5분)<input type="file" accept=".wav,.mp3,.webm,.ogg,.m4a" @change="selectReference"/></label><MediaPreview v-if="profile.reference_asset_id" :id="profile.reference_asset_id" kind="audio"/><label>참조 음성의 언어<select v-model="profile.reference_language"><option>ko-KR</option><option>en-US</option><option>es-ES</option></select></label><label>녹음 내용 그대로 입력<textarea v-model="profile.reference_text" required maxlength="5000"/></label></template>
        <div class="actions"><button class="primary" :disabled="busy||(profile.kind==='clone'&&!profile.reference_asset_id)">{{ editingProfile?'수정 저장':'프로필 저장' }}</button><button v-if="editingProfile" type="button" :disabled="busy" @click="cancelProfileEdit">수정 취소</button></div></form>
      <div class="panel local-saved-profiles"><h2>저장된 로컬 프로필</h2><p v-if="!voices.length" class="muted">먼저 목소리 프로필을 저장하세요.</p><article v-for="voice in voices" :key="voice.profile_id" class="saved-voice-card"><div class="saved-voice-header"><div class="saved-voice-info"><strong>{{ voice.name }}</strong><span>{{ voice.kind==='design'?'VoiceDesign':voice.kind==='preset'?'CustomVoice':'복제' }}</span><p v-if="voice.kind==='preset'">{{voice.preset_speaker}}</p><p v-if="voice.kind==='design'">{{voice.voice_description}}</p><button v-if="status" class="default-narrator-button" @click="act(async()=>{status.engines.default_narrators['ko-KR']=voice.profile_id;await api('/studio/engines','PUT',status.engines);message='ko-KR 기본 내레이터를 저장했습니다.'})">ko-KR 기본 내레이터</button></div><div class="saved-voice-actions"><button @click="editProfile(voice)">수정</button><button @click="act(async()=>{if(askConfirm('이 목소리 프로필을 삭제할까요? 연결된 프로젝트에서는 먼저 연결을 해제해야 합니다.')){await api(`/voices/${voice.profile_id}?confirm=true`,'DELETE');await refresh()}})">삭제</button></div></div><div class="saved-voice-preview"><MediaPreview v-if="previewAsset(voice.profile_id)" :id="previewAsset(voice.profile_id)!.id" kind="audio"/><div v-else-if="sampleJobs[voice.profile_id]" class="sample-progress"><p>{{sampleJob(voice.profile_id)?.status==='queued'?'샘플 생성 대기 중':'샘플 생성 중'}} · {{sampleProgress(voice.profile_id)}}%</p><progress :value="sampleProgress(voice.profile_id)" max="100" :aria-label="`${voice.name} 샘플 생성 진행률`"></progress></div><p v-else-if="sampleErrors[voice.profile_id]" class="message error">{{sampleErrors[voice.profile_id]}} <button @click="void ensureSample(voice.profile_id)">다시 준비</button></p><p v-else class="muted">{{draft?'미리듣기를 준비하려면 눌러주세요.':'프로젝트를 선택하면 샘플을 만들 수 있습니다.'}} <button v-if="draft" @click="void ensureSample(voice.profile_id)">미리듣기 준비</button></p></div></article></div></div>
      <div v-if="voiceTab==='connect' && !draft" class="panel">프로젝트 화면에서 동화를 먼저 선택하세요.</div>
      <div v-if="voiceTab==='connect' && local && draft" class="panel"><h2>{{language}} · 등장인물 목소리 연결</h2><p class="muted">저장된 원본 음성을 모든 대사의 기준으로 고정합니다. Base 미리듣기는 실제 대사 생성 결과의 예시입니다.</p><div v-if="!voices.length" class="voice-empty">저장된 프로필이 없습니다. <button @click="voiceTab='create'">목소리 만들기로 이동</button></div><article v-for="binding in local.voice_bindings" :key="binding.speaker_id" class="voice-binding"><div class="voice-binding-head"><strong>{{draft.characters.find(c=>c.character_id===binding.speaker_id)?.name}}</strong><small>{{binding.speaker_id==='narrator'?'내레이션':'등장인물'}}</small></div><label>사용할 목소리<select v-model="binding.voice_profile_id" @change="selectBinding(binding.voice_profile_id)"><option :value="null">목소리 선택</option><option v-for="voice in voices" :key="voice.profile_id" :value="voice.profile_id">{{voice.name}} · {{voice.kind==='design'?'VoiceDesign':voice.kind==='preset'?'CustomVoice':'복제'}}</option></select></label><div v-if="binding.voice_profile_id" class="voice-listen"><span>{{savedVoice(binding.voice_profile_id)?.kind==='preset'?savedVoice(binding.voice_profile_id)?.preset_speaker:savedVoice(binding.voice_profile_id)?.voice_description || '참조 음성 복제'}}</span><div v-if="previewAsset(binding.voice_profile_id)"><p class="muted">대사 생성 예시 · Base</p><MediaPreview :id="previewAsset(binding.voice_profile_id)!.id" kind="audio"/><p v-if="sourcePreviewAsset(binding.voice_profile_id)" class="muted">대사의 기준 음성 · 원본</p><MediaPreview v-if="sourcePreviewAsset(binding.voice_profile_id)" :id="sourcePreviewAsset(binding.voice_profile_id)!.id" kind="audio"/></div><p v-else-if="sampleJobs[binding.voice_profile_id]" class="muted">첫 샘플 생성 중입니다. 완료되면 재생 버튼이 나타납니다.</p><p v-else-if="sampleErrors[binding.voice_profile_id]" class="message error">{{sampleErrors[binding.voice_profile_id]}} <button @click="void ensureSample(binding.voice_profile_id!)">다시 준비</button></p><p v-else class="muted">실제 대사 목소리 미리듣기가 없습니다. <button @click="void ensureSample(binding.voice_profile_id!)">미리듣기 준비</button></p></div></article><div class="voice-connect-actions"><button class="primary" :disabled="busy||!changed" @click="act(save)">목소리 연결 저장</button><button :disabled="busy||changed||!local.voice_bindings.every(b=>b.voice_profile_id)" @click="act(()=>submit('speech'))">현재 언어 전체 음성 생성</button></div><p v-if="changed" class="muted">연결 변경이 저장되지 않았습니다.</p></div>
    </template>

    <template v-if="page === 'music' && draft">
      <div class="panel voice-steps" role="tablist" aria-label="배경음악 단계"><button type="button" role="tab" :aria-selected="musicTab==='create'" :class="{active:musicTab==='create'}" @click="musicTab='create'">1. 음악 만들기·보관함 <small>{{musicAssets.length}}곡</small></button><button type="button" role="tab" :aria-selected="musicTab==='place'" :class="{active:musicTab==='place'}" @click="musicTab='place'">2. 장면에 음악 배치</button></div>
      <div v-if="musicTab==='create'" class="music-create-layout">
      <div class="music-create-forms">
      <div ref="musicEditor" class="panel music-create">
        <h2>배경음악 만들기</h2>
        <p v-if="editingMusicAssetId" class="muted">저장된 음악의 설정을 편집 중입니다. 값을 바꾸면 이 설정으로 다시 만들 수 있습니다.</p>
        <label>음악 이름<input v-model="musicName" maxlength="100" placeholder="예: 루루의 포근한 잠자리 음악"/></label>
        <label>음악 범위<select v-model="musicScope"><option value="shared">모든 언어 공유</option><option value="language">현재 언어 전용</option><option v-if="draft.scenes.length" value="scene">선택 장면 공유</option></select></label>
        <label v-if="musicScope==='scene'">장면<select v-model.number="sceneIndex"><option v-for="(s,i) in draft.scenes" :key="s.scene_id" :value="i">{{s.scene_id}}</option></select></label>
        <label v-if="musicSpec">음악 설명<textarea v-model="musicSpec.music_prompt" @input="changed=true" placeholder="분위기, 악기, 빠르기를 적어주세요."/></label>
        <div class="editor-grid"><label>길이 (초)<input v-model.number="musicSeconds" type="number" min="10" max="120"/></label><label>Seed<input v-model.number="musicSeed" type="number" min="0" max="2147483647"/></label></div>
        <div class="actions"><button @click="musicSeed=Math.floor(Math.random()*2147483647)">새 seed</button><button v-if="!editingMusicAssetId || musicEditChanged" class="primary" :disabled="busy||!musicName.trim()||!status?.music_files_present" @click="act(createMusic)">{{editingMusicAssetId?'이 설정으로 다시 만들기':'음악 만들기'}}</button></div>
        <p v-if="!status?.music_files_present" class="message error">ACE-Step 모델 구성이 아직 준비되지 않았습니다.</p>
        <p class="muted">음악 설정을 저장하고 생성 작업을 시작합니다. CPU에서는 시간이 오래 걸릴 수 있습니다.</p>
      </div>
      <div class="panel music-batch">
        <h2>JSON으로 음악 순서대로 만들기</h2>
        <label>적용 범위<select v-model="musicBatchScope"><option value="scenes">장면별 음악 — 장면 순서대로</option><option value="video">영상 전체 음악 한 곡</option></select></label>
        <label>음악 JSON<textarea v-model="musicJson" rows="9" placeholder='[{"title":"씬 1 음악","duration":15,"description":"피아노와 오르골 연주곡"}]'/></label>
        <p class="muted">장면별은 장면 수와 항목 수가 같아야 합니다. 영상 전체는 한 항목만 입력하세요. 제목·설명·길이를 확인한 뒤 차례대로 생성합니다.</p>
        <button class="primary" :disabled="busy||!musicJson.trim()||!status?.music_files_present" @click="act(createMusicBatch)">JSON 음악 만들기</button>
      </div>
      </div>
      <aside class="panel music-library">
        <h2>저장된 음악</h2>
        <p v-if="!musicAssets.length && !activeMusicJobs.length" class="muted">아직 완성된 음악이 없습니다.</p>
        <article v-for="job in activeMusicJobs" :key="job.job_id" class="saved-voice-card music-job">
          <div class="saved-voice-header"><div class="saved-voice-info"><strong>{{job.name || '새 배경음악'}}</strong><span>{{job.status==='queued'?'대기 중':'생성 중'}} {{Math.round(job.progress*100)}}%</span><p class="muted">작업 {{job.job_id.slice(0,8)}} · 완료되면 아래에 재생기가 나타납니다.</p></div><div class="saved-voice-actions"><button :disabled="busy" @click="act(async()=>{await api(`/jobs/${job.job_id}/cancel`,'POST');message='취소를 요청했습니다.';await refresh()})">취소</button></div></div>
        </article>
        <article v-for="asset in musicAssets" :key="asset.id" class="saved-voice-card music-asset">
          <div class="saved-voice-header"><div class="saved-voice-info"><strong>{{asset.metadata.name || asset.metadata.prompt || '배경음악'}}</strong><span>{{asset.metadata.language_code||'모든 언어 공유'}}</span><p>{{asset.metadata.prompt}}</p><small>{{asset.metadata.scene_id||'프로젝트 전체'}} · {{Math.round(asset.metadata.duration || 0)}}초 · seed {{asset.metadata.seed}}</small></div><div class="saved-voice-actions"><button v-if="editingMusicAssetId===asset.id && musicEditChanged" :disabled="busy||!musicName.trim()||!status?.music_files_present" @click="act(createMusic)">이 설정으로 다시 만들기</button><button v-else :disabled="busy" @click="editMusic(asset)">수정</button><button :disabled="busy" @click="deleteMusic(asset)">삭제</button></div></div>
          <div class="saved-voice-preview"><MediaPreview :id="asset.id" kind="audio"/><p class="path">{{asset.relative_path}}</p></div>
        </article>
        <details v-if="failedMusicJobs.length" class="music-history"><summary>실패·취소된 작업 {{failedMusicJobs.length}}건 보기</summary><article v-for="job in failedMusicJobs" :key="job.job_id" class="music-job"><strong>{{job.name || '배경음악'}} · {{job.job_id.slice(0,8)}}</strong><span>{{job.status==='failed'?'실패':'취소됨'}}</span><p v-if="job.status==='failed'" class="message error">{{musicJobError(job)}}</p><button :disabled="busy||!status?.music_files_present" @click="retryMusic(job)">다시 시도</button> <button :disabled="busy" @click="deleteMusicJob(job)">기록 삭제</button></article></details>
      </aside>
      </div>
      <div v-if="local && musicTab==='place'" class="panel music-placement">
        <h2>음악 배치 · {{language}}</h2>
        <p class="muted">저장된 음악을 미리 듣고 선택하세요. 한 장면에서는 한 곡만 재생됩니다. 장면 음악이 있으면 영상 전체 음악 대신 그 곡을 사용합니다.</p>
        <label>영상 전체 기본 음악<select v-model="local.music_asset_id" @change="changed=true"><option :value="null">선택 안 함</option><option v-for="asset in availableMusicAssets" :key="asset.id" :value="asset.id">{{asset.metadata.name || asset.metadata.prompt || asset.id.slice(0,8)}}</option></select></label>
        <MediaPreview v-if="musicAsset(local.music_asset_id)" :id="musicAsset(local.music_asset_id)!.id" kind="audio"/>
        <article v-for="s in [...draft.scenes].sort((a,b)=>a.order-b.order)" :key="s.scene_id" class="music-placement-scene">
          <strong>장면 {{s.order}} · {{s.scene_id}}</strong>
          <template v-if="local.scenes.find(item=>item.scene_id===s.scene_id)">
            <label>이 장면의 음악<select :value="sceneMusicChoice(local.scenes.find(item=>item.scene_id===s.scene_id)!)" @change="setSceneMusicChoice(local.scenes.find(item=>item.scene_id===s.scene_id)!, ($event.target as HTMLSelectElement).value)"><option value="__global__">영상 전체 기본 음악 사용</option><option value="__none__">음악 없음</option><option v-for="asset in availableMusicAssets" :key="asset.id" :value="asset.id">{{asset.metadata.name || asset.metadata.prompt || asset.id.slice(0,8)}}</option></select></label>
            <MediaPreview v-if="musicAsset(local.scenes.find(item=>item.scene_id===s.scene_id)?.music_asset_id)" :id="musicAsset(local.scenes.find(item=>item.scene_id===s.scene_id)?.music_asset_id)!.id" kind="audio"/>
          </template>
        </article>
        <button class="primary" :disabled="busy||!changed" @click="act(save)">음악 배치 저장</button>
      </div>
    </template>

    <template v-if="page === 'video' && draft">
      <div class="panel render-readiness"><h2>제작 준비 상태 · {{language}}</h2><p>현재 원고 대사 음성 {{speechStatus?.ready ?? 0}} / {{speechStatus?.total ?? 0}}개 준비됨 · 장면 이미지 {{draft.scenes.filter(s=>sceneHasImage(s.image_path)).length}} / {{draft.scenes.length}}장 배치됨</p><p v-if="speechStatus && speechStatus.ready<speechStatus.total" class="muted">동화 대사용 음성이 부족합니다. 장면 편집 → 대사·자막·음성에서 먼저 생성하세요.</p><p class="muted">영상 제작 순서: 장면 이미지 + 대사 음성 + 배치한 음악 + 자막을 합성한 뒤 장면을 이어 MP4로 저장합니다.</p></div>
      <div class="video-production-layout">
        <div class="video-preview-column">
          <section class="panel"><div class="video-section-heading"><div><h2>장면과 자막 미리보기</h2><p class="muted">영상 비율과 자막 스타일을 선택하면 아래 모습이 바로 바뀝니다.</p></div><span>{{videoFormat==='shorts'?'1080 × 1920 · 9:16':'1920 × 1080 · 16:9'}}</span></div>
            <div :class="['subtitle-preview-frame',{portrait:videoFormat==='shorts'}]"><MediaPreview v-if="sceneAsset" :id="sceneAsset.id" kind="image"/><div v-else class="subtitle-preview-empty">장면 이미지를 배치하면 여기에 표시됩니다.</div><div v-if="subtitleChoice==='cozy'||subtitleChoice==='highlight'" :class="['subtitle-preview-text',subtitleChoice]" :style="{fontSize:`${Math.max(12,Math.round((draft.output_settings.subtitle_size ?? 38)*(videoFormat==='shorts' ? 0.42 : 0.38)))}px`,bottom:`${((draft.output_settings.subtitle_margin_v ?? 90)/(videoFormat==='shorts'?1920:1080))*100}%`,fontFamily:`'${draft.output_settings.subtitle_font ?? 'Malgun Gothic'}',sans-serif`}">{{previewSubtitle}}</div><div class="preview-scene-label">{{sceneIndex+1}} / {{draft.scenes.length}} · {{scene?.scene_id}}</div></div>
            <p class="muted">이 화면은 자막 모양을 보여주는 즉시 미리보기입니다. 실제 영상은 아래 제작 버튼으로 생성합니다.</p>
            <div class="video-scene-strip"><button v-for="(item,index) in draft.scenes" :key="item.scene_id" type="button" :class="{active:sceneIndex===index}" @click="sceneIndex=index"><MediaPreview v-if="imageAssetForScene(item.scene_id)" :id="imageAssetForScene(item.scene_id)!.id" kind="image"/><span v-else>{{index+1}}</span><small>{{index+1}}장면</small></button></div>
          </section>
          <section class="panel"><h2>자막 스타일 고르기</h2><p class="muted">라디오를 누르면 위 장면에서 자막 모양을 바로 확인할 수 있습니다.</p><div class="subtitle-style-grid">
            <label :class="['subtitle-style-card',{active:subtitleChoice==='none'}]"><input type="radio" name="subtitle-style" :checked="subtitleChoice==='none'" @change="subtitleChoice='none'"/><strong>자막 없음</strong><small>영상에 자막을 표시하지 않아요.</small></label>
            <label :class="['subtitle-style-card',{active:subtitleChoice==='cozy'}]"><input type="radio" name="subtitle-style" :checked="subtitleChoice==='cozy'" @change="subtitleChoice='cozy'"/><strong>포근한 기본 자막</strong><small>흰 글씨와 진한 테두리로 읽기 편하게</small></label>
            <label :class="['subtitle-style-card',{active:subtitleChoice==='highlight'}]"><input type="radio" name="subtitle-style" :checked="subtitleChoice==='highlight'" @change="subtitleChoice='highlight'"/><strong>반짝이는 강조 자막</strong><small>노란 글씨와 진한 테두리로 눈에 띄게</small></label>
            <label :class="['subtitle-style-card',{active:subtitleChoice==='sidecar'}]"><input type="radio" name="subtitle-style" :checked="subtitleChoice==='sidecar'" @change="subtitleChoice='sidecar'"/><strong>SRT 별도 파일</strong><small>영상에는 넣지 않고 자막 파일로 저장</small></label>
          </div><div v-if="subtitleChoice==='cozy'||subtitleChoice==='highlight'" class="subtitle-adjustments"><label>글꼴<select v-model="draft.output_settings.subtitle_font" @change="changed=true"><option value="Malgun Gothic">맑은 고딕</option><option value="Noto Sans CJK KR">Noto Sans CJK KR</option><option value="Arial">Arial</option></select></label><label>글자 크기 · {{draft.output_settings.subtitle_size}}px<input v-model.number="draft.output_settings.subtitle_size" type="range" min="24" max="64" step="2" @input="changed=true"/></label><label>아래쪽 여백 · {{draft.output_settings.subtitle_margin_v}}px<input v-model.number="draft.output_settings.subtitle_margin_v" type="range" min="40" max="250" step="10" @input="changed=true"/></label></div><div v-if="changed" class="actions"><button type="button" class="primary" :disabled="busy" @click="act(save)">자막 설정 저장</button><span class="muted">저장한 뒤 영상 제작을 시작할 수 있습니다.</span></div></section>
        </div>
        <aside class="panel video-build-panel"><h2>동화 영상 완성하기</h2><p class="muted">현재 언어 {{language}} · 장면 {{draft.scenes.length}}개</p><div class="video-readiness"><strong>{{speechStatus?.ready ?? 0}} / {{speechStatus?.total ?? 0}}개 음성 준비</strong><span>장면 이미지 {{draft.scenes.filter(item=>sceneHasImage(item.image_path)).length}} / {{draft.scenes.length}}장</span></div><div class="video-music-choice" role="group" aria-label="영상 비율"><label :class="{active:videoFormat==='landscape'}"><input v-model="videoFormat" type="radio" value="landscape"/><span><strong>가로형 영상 · 16:9</strong><small>1920 × 1080 · 기존 영상 형식</small></span></label><label :class="{active:videoFormat==='shorts'}"><input v-model="videoFormat" type="radio" value="shorts"/><span><strong>쇼츠형 영상 · 9:16</strong><small>1080 × 1920 · 원본 그림 전체 표시</small></span></label></div><div class="video-music-choice" role="group" aria-label="배경음악 포함 여부"><label :class="{active:includeMusic}"><input v-model="includeMusic" type="radio" :value="true"/><span><strong>배경음악 포함</strong><small>장면에 배치한 음악을 음성과 함께 사용</small></span></label><label :class="{active:!includeMusic}"><input v-model="includeMusic" type="radio" :value="false"/><span><strong>음악 없이 제작</strong><small>대사 음성만 넣고 배경음악은 제외</small></span></label></div><label v-if="includeMusic">BGM 음량 dB<input v-model.number="gain" type="number" min="-40" max="0"/></label><p class="muted">출력: {{videoFormat==='shorts'?'세로형 1080 × 1920':'가로형 1920 × 1080'}} · 30fps · MP4 (H.264 / AAC)</p><button class="primary video-build-button" :disabled="busy||changed" @click="act(()=>submit('render',{video_format:videoFormat,include_music:includeMusic,music_gain_db:gain}))">{{videoFormat==='shorts'?'쇼츠형':'가로형'}} {{includeMusic?'배경음악 포함':'배경음악 없이'}} MP4 만들기</button><button v-if="scene" :disabled="busy||changed" @click="act(()=>submit('render',{scene_id:scene?.scene_id,video_format:videoFormat,include_music:includeMusic,music_gain_db:gain}))">선택 장면만 미리보기 영상 생성</button><div v-if="latestRenderJob && latestRenderJob.status!=='completed'" class="video-job-status"><strong>{{latestRenderJob.status==='queued'?'제작 대기 중':latestRenderJob.status==='running'?'영상 제작 중':latestRenderJob.status==='failed'?'제작 실패':'제작 취소됨'}} · {{Math.round(latestRenderJob.progress*100)}}%</strong><progress v-if="latestRenderJob.status==='queued'||latestRenderJob.status==='running'" :value="latestRenderJob.progress" max="1"/><button v-if="latestRenderJob.error" type="button" @click="error=latestRenderJob.error">오류 상세 보기</button><button v-if="latestRenderJob.status==='queued'||latestRenderJob.status==='running'" :disabled="busy" @click="act(async()=>{await api(`/jobs/${latestRenderJob!.job_id}/cancel`,'POST');await refresh()})">취소</button><button v-else :disabled="busy||changed" @click="act(async()=>{await api(`/jobs/${latestRenderJob!.job_id}/retry`,'POST');await refresh()})">다시 시도</button></div><p class="muted">자막 설정을 바꾸면 저장 후 최종 영상에 적용됩니다.</p></aside>
      </div>
      <section v-if="assets.some(asset=>asset.kind==='video'&&asset.metadata.language_code===language)" class="panel"><h2>완성된 영상</h2><article v-for="asset in assets.filter(a=>a.kind==='video'&&a.metadata.language_code===language)" :key="asset.id" class="video-result"><strong>{{asset.metadata.video_format==='shorts'?'쇼츠형 · 9:16':'가로형 · 16:9'}}</strong><MediaPreview :id="asset.id" kind="video"/><p class="path">{{asset.relative_path}}</p><label>다른 위치로 내보내기 (기존 폴더 절대 경로)<input v-model="exportDirectory"/></label><button @click="act(async()=>{const result=await api<any>(`/assets/${asset.id}/export`,'POST',{directory:exportDirectory});message=result.path})">MP4 복사 (덮어쓰기 안 함)</button></article></section>
      <div v-if="jobs.find(j=>j.kind==='render'&&j.result?.timeline)" class="panel"><h2>최근 렌더 타임라인</h2><p v-for="line in jobs.find(j=>j.kind==='render'&&j.result?.timeline)?.result.timeline" :key="line.dialogue_id">{{line.start.toFixed(2)}}–{{line.end.toFixed(2)}}초 · {{line.subtitle}}</p></div>
    </template>

    <template v-if="page === 'settings' && status">
      <form class="panel" @submit.prevent="act(async()=>{await api('/studio/engines','PUT',status.engines);message='엔진 설정을 저장했습니다.'})"><h2>로컬 AI 실행 설정</h2><p>{{status.hardware.device}}</p><label>Qwen Python 실행 파일<input v-model="status.engines.speech_python"/></label><label>ACE-Step Python 실행 파일<input v-model="status.engines.music_python"/></label><label>Base 복제 모델 폴더<input v-model="status.engines.tts_model"/></label><p>{{status.tts_files_present?'설정 파일 있음 (실행은 미검증)':'모델 파일 없음'}}</p><label>CustomVoice 0.6B 모델 폴더<input v-model="status.engines.tts_custom_model"/></label><p>{{status.custom_files_present?'설정 파일 있음 (실행은 미검증)':'모델 파일 없음'}}</p><label>VoiceDesign 1.7B 모델 폴더<input v-model="status.engines.tts_design_model"/></label><p>{{status.design_files_present?'설정 파일 있음 (실행은 미검증)':'모델 파일 없음'}}</p><label>ACE-Step 체크포인트 폴더<input v-model="status.engines.music_model"/></label><p>{{status.music_files_present?'모델 폴더 있음 (실행은 미검증)':'모델 폴더 없음'}}</p><label>추론 장치<select v-model="status.engines.device"><option value="cpu">CPU (느림)</option></select></label><button class="primary" :disabled="busy">엔진 설정 저장</button></form>
    </template>

  </section>
</template>

<style scoped>
.music-job,.music-asset{border-top:1px solid #e1e5dc;padding:16px 0}
.music-create-layout{display:grid;grid-template-columns:minmax(0,1.45fr) minmax(280px,.85fr);gap:18px;align-items:start}.music-create-forms{min-width:0}.music-library{position:sticky;top:16px;max-height:calc(100vh - 32px);overflow:auto}.music-library h2{margin-top:0}
.music-placement>.muted{margin:8px 0 18px}
.music-placement-scene{border-top:1px solid #e1e5dc;padding:15px 0}
.music-placement-scene strong{display:block;margin-bottom:8px}
.music-placement :deep(audio){width:100%;margin:10px 0}
.music-job strong{margin-right:12px}
.music-job .message{margin:10px 0}
.music-asset :deep(audio){display:block;width:100%;margin:12px 0}
.music-asset .path{overflow-wrap:anywhere;font-size:12px;color:#73816b}
.video-production-layout{display:grid;grid-template-columns:minmax(0,1.45fr) minmax(290px,.85fr);gap:18px;align-items:start}.video-preview-column{min-width:0}.video-section-heading{display:flex;justify-content:space-between;gap:10px;align-items:start}.video-section-heading>span{font-size:11px;color:#6c8974}.subtitle-preview-frame{position:relative;aspect-ratio:16/9;overflow:hidden;border-radius:12px;background:linear-gradient(135deg,#355a65,#d1ddbb);display:flex;align-items:center;justify-content:center;margin:16px 0;color:#fff}.subtitle-preview-frame :deep(.scene-image){position:absolute;inset:0;width:100%;height:100%;max-height:none;object-fit:cover}.subtitle-preview-empty{padding:20px;text-align:center;font-size:12px;color:#edf7ed}.subtitle-preview-frame:after{content:'';position:absolute;inset:45% 0 0;background:linear-gradient(transparent,#0b1c1d70);pointer-events:none}.subtitle-preview-text{position:absolute;z-index:1;bottom:9%;left:8%;right:8%;text-align:center;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.4;font-size:clamp(14px,2vw,25px);font-family:'Malgun Gothic',sans-serif}.subtitle-preview-text.cozy{font-weight:600;color:#fff;text-shadow:-2px -2px #202020,2px -2px #202020,-2px 2px #202020,2px 2px #202020,0 3px 6px #111}.subtitle-preview-text.highlight{font-weight:800;color:#ffd700;text-shadow:-3px -3px #202020,3px -3px #202020,-3px 3px #202020,3px 3px #202020,0 4px 8px #111}.preview-scene-label{position:absolute;z-index:1;top:10px;left:12px;padding:4px 8px;border-radius:6px;background:#172d30aa;font-size:10px}.video-scene-strip{display:flex;gap:8px;overflow-x:auto;padding:6px 0}.video-scene-strip button{flex:0 0 82px;min-width:0;padding:4px;border:2px solid transparent;border-radius:8px;background:#f4f8f4}.video-scene-strip button.active{border-color:#45936a}.video-scene-strip :deep(.scene-image){width:100%;height:48px;object-fit:cover;border-radius:4px}.video-scene-strip button>span{display:block;height:48px;padding:14px;background:#e4eee4}.video-scene-strip small{display:block;font-size:10px}.subtitle-style-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px;margin-top:15px}.subtitle-style-card{display:grid;grid-template-columns:auto 1fr;gap:4px 8px;align-items:start;margin:0;padding:14px;border:1px solid #e1e9e1;border-radius:10px;background:#f7faf7;cursor:pointer}.subtitle-style-card.active{border-color:#4b986d;background:#e6f5e9}.subtitle-style-card input{grid-row:span 2;margin:2px 0 0;accent-color:#367e53}.subtitle-style-card strong{font-size:12px}.subtitle-style-card small{font-size:11px;color:#738573}.video-build-panel{position:sticky;top:16px;display:grid;gap:12px}.video-readiness{display:grid;gap:4px;padding:14px;border-radius:10px;background:#e6f8ed;color:#246646;font-size:12px}.video-build-button{width:100%;min-height:46px;font-weight:750}.video-result{border-top:1px solid #e1e8e1;padding:16px 0}.video-result :deep(video){width:100%;max-width:720px}@media(max-width:980px){.video-production-layout{grid-template-columns:1fr}.video-build-panel{position:static}}@media(max-width:600px){.subtitle-style-grid{grid-template-columns:1fr}}
.subtitle-adjustments{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:16px}.subtitle-adjustments label{min-width:0}.subtitle-adjustments input[type=range]{width:100%;accent-color:#367e53}.video-job-status{display:grid;gap:8px;padding:12px;border:1px solid #dce8dc;border-radius:9px;background:#f6faf5;font-size:12px}.video-job-status progress{width:100%;accent-color:#367e53}.video-job-status button{justify-self:start}@media(max-width:700px){.subtitle-adjustments{grid-template-columns:1fr}}
.video-music-choice{display:grid;gap:8px}.video-music-choice label{display:flex;flex-direction:row;align-items:flex-start;gap:9px;margin:0;padding:12px;border:1px solid #dce8dc;border-radius:9px;background:#f7faf7;cursor:pointer}.video-music-choice label.active{border-color:#4a9567;background:#e9f6ec}.video-music-choice input{margin:2px 0 0;accent-color:#367e53}.video-music-choice span{display:grid;gap:3px}.video-music-choice strong{font-size:12px}.video-music-choice small{font-size:11px;color:#6d8774}
.subtitle-preview-frame.portrait{aspect-ratio:9/16;max-width:340px;margin:16px auto;background:#172d30}.subtitle-preview-frame.portrait :deep(.scene-image){object-fit:contain}.subtitle-preview-frame.portrait .subtitle-preview-text{left:7%;right:7%}
.scene-workspace{display:grid;grid-template-columns:minmax(0,1fr) minmax(280px,340px);gap:20px;align-items:start}
.scene-editor-column{min-width:0}
.scene-drop-tab{display:flex;align-items:center;gap:8px}
.scene-drop-tab small{font-size:11px;color:#73816b}
.scene-drop-tab.drag-over,.scene-image-drop.drag-over{border-color:#315c49;background:#e5eddf}
.scene-image-drop{min-height:180px;margin:20px 0;padding:20px;border:2px dashed #c5d0c4;border-radius:12px;text-align:center;transition:background .15s,border-color .15s}
.scene-image-drop p{margin:24px 0 6px}
.scene-image-drop small{color:#73816b}
.scene-image-drop :deep(.scene-image){max-height:380px;margin:0 auto 12px}
.image-library{position:sticky;top:16px;max-height:calc(100vh - 32px);overflow:auto}
.image-library h2{margin-top:0}
.image-library-upload{display:block;padding:14px;border:1px dashed #9eaf9f;border-radius:10px;text-align:center;cursor:pointer;color:#315c49}
.image-library-upload input{display:block;width:100%;margin-top:8px}
.image-library-item{display:flex;align-items:center;gap:6px;margin-top:12px}
.image-library-card{display:grid;grid-template-columns:88px minmax(0,1fr);gap:2px 12px;flex:1;min-width:0;padding:10px;text-align:left;align-items:center}
.image-library-delete{flex:none}
.image-library-card :deep(.scene-image){grid-row:span 2;width:88px;height:68px;object-fit:cover;margin:0;border-radius:7px}
.image-library-card span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.image-library-card small{color:#73816b}
.saved-voice-card{padding:22px 0;border-top:1px solid #ddd}
.saved-voice-header{display:flex;justify-content:space-between;align-items:flex-start;gap:24px}
.saved-voice-info strong{font-size:16px;color:#315c49}
.saved-voice-info>span{margin-left:8px;color:#73816b;font-size:12px}
.saved-voice-info p{margin:8px 0 0}
.default-narrator-button{margin-top:14px}
.saved-voice-preview{min-width:0;margin-top:18px}
.saved-voice-preview :deep(audio){width:100%;margin:0}
.saved-voice-preview .muted{margin:0}
.saved-voice-preview .muted button{margin-left:8px}
.sample-progress p{margin:0 0 8px;color:#73816b;font-size:13px}
.sample-progress progress{display:block;width:100%;height:10px;accent-color:#315c49}
.saved-voice-actions{display:flex;justify-content:flex-end;gap:14px;flex-wrap:wrap}
.saved-voice-actions button{white-space:nowrap}
.voice-steps{display:grid;grid-template-columns:1fr 1fr;gap:10px;padding:13px}
.voice-steps button{text-align:left;font-weight:700;padding:15px 18px}
.voice-steps button.active{background:#e5eddf;border-color:#a9bba3;color:#315c49}
.voice-steps small{display:block;font-size:11px;font-weight:400;margin-top:3px;color:#728172}
.voice-binding{border-top:1px solid #e6e9e1;padding:22px 0;display:grid;grid-template-columns:minmax(120px,180px) minmax(200px,1fr) minmax(260px,1.4fr);gap:20px;align-items:start}
.voice-binding:first-of-type{margin-top:20px}
.voice-binding-head strong{display:block;font-size:16px;color:#315c49}
.voice-binding-head small{color:#8b978b}
.voice-listen{background:#f3f6f0;border:1px solid #e1e8db;border-radius:10px;padding:13px;display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.voice-listen span{font-size:12px;flex:1;min-width:110px;overflow-wrap:anywhere}
.voice-listen .muted{width:100%}
.voice-listen :deep(audio){width:100%;height:38px}
.voice-connect-actions{display:flex;gap:10px;flex-wrap:wrap;margin-top:20px}
.voice-empty{padding:20px 0}
.local-voice-layout{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(300px,.85fr);align-items:start;gap:16px}.local-voice-layout>*{min-width:0}.local-saved-profiles{position:sticky;top:16px;max-height:calc(100vh - 32px);overflow:auto}.local-saved-profiles .saved-voice-header{flex-direction:column;gap:8px}.local-saved-profiles .saved-voice-actions{justify-content:flex-start}.local-saved-profiles .saved-voice-card{overflow-wrap:anywhere}@media(max-width:980px){.local-voice-layout{grid-template-columns:1fr}.local-saved-profiles{position:static;max-height:none}}
.local-saved-profiles .saved-voice-card{position:relative}.local-saved-profiles .saved-voice-header{display:block}.local-saved-profiles .saved-voice-info{padding-right:100px;min-width:0}.local-saved-profiles .saved-voice-actions{position:absolute;top:16px;right:0;display:flex;gap:5px;flex-wrap:nowrap}.local-saved-profiles .saved-voice-actions button{min-height:28px;padding:4px 8px;font-size:11px}
.dialogue-view-switch{display:inline-flex;gap:6px;padding:5px;margin:14px 0;background:#edf4ec;border-radius:10px}.dialogue-view-switch button{border:1px solid transparent;border-radius:7px;padding:8px 14px;background:transparent}.dialogue-view-switch button.active{background:#fff;border-color:#bfd3bd;color:#315c49;font-weight:700}.character-filter{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:12px 0}.dialogue-group{border-top:1px solid #e4ece2;margin-top:16px;padding-top:10px}.dialogue-group h3{font-size:15px;color:#315c49}.dialogue-group h3 small{font-weight:400;color:#738573;margin-left:8px}.music-job>button{margin-top:10px}
@media(max-width:900px){.scene-workspace{grid-template-columns:1fr}.image-library{position:static;max-height:none}}
@media(max-width:980px){.music-create-layout{grid-template-columns:1fr}.music-library{position:static;max-height:none}}
@media(max-width:700px){.saved-voice-header{gap:12px}.saved-voice-actions{gap:8px}.voice-steps,.voice-binding,.character-filter{grid-template-columns:1fr}.voice-listen{grid-column:auto}}
</style>

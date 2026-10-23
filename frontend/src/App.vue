<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api, connect } from './api'
import StudioPanel from './StudioPanel.vue'
import FeedbackModal from './FeedbackModal.vue'
import type { ProjectRecord, ProjectSummary, Provider, SettingsResponse, StorageSettings } from './types'

type Page = 'projects' | 'overview' | 'voices' | 'scenes' | 'music' | 'video' | 'settings'
const navigation: { id: Page; label: string; icon: string }[] = [
  { id: 'projects', label: '프로젝트 목록', icon: '▦' }, { id: 'overview', label: '작업실 홈', icon: '⌂' },
  { id: 'scenes', label: '원고·장면', icon: '▧' }, { id: 'voices', label: '목소리·음성', icon: '◉' },
  { id: 'music', label: '배경음악', icon: '♫' }, { id: 'video', label: '영상 제작', icon: '▷' },
  { id: 'settings', label: '설정', icon: '⚙' },
]
const workspaceNavigation = navigation.filter(item => !['projects','settings'].includes(item.id))
const languages = [{ code: 'ko-KR', label: '한국어' }, { code: 'en-US', label: 'English' }, { code: 'es-ES', label: 'Español' }]
const languageName = (code: string) => languages.find(item => item.code === code)?.label ?? code
const page = ref<Page>('projects')
const projects = ref<ProjectSummary[]>([])
const selected = ref<ProjectRecord | null>(null)
const activeLanguage = ref('ko-KR')
const localized = computed(() => selected.value?.document.localized_content.find(item => item.language_code === activeLanguage.value))
const workspacePage = computed(() => !!selected.value && workspaceNavigation.some(item => item.id === page.value))
const dialogueCount = computed(() => localized.value?.scenes.reduce((total, scene) => total + scene.dialogues.length, 0) ?? 0)
const connectedVoices = computed(() => localized.value?.voice_bindings.filter(binding => localized.value?.speech_provider === 'fish-audio' ? binding.fish_profile_id : binding.voice_profile_id).length ?? 0)
const providers = ref<Provider[]>([])
const settings = ref<StorageSettings>({ data_root: '', model_root: '' })
const activeSettings = ref<StorageSettings | null>(null)
const ready = ref(false)
const busy = ref(false)
const dirty = ref(false)
const studioDirty = ref(false)
const error = ref('')
const notice = ref('')
const query = ref('')
const filteredProjects = computed(() => projects.value.filter(item => item.title.toLowerCase().includes(query.value.toLowerCase())))
const createOpen = ref(false)
const newTitle = ref('')
const newSource = ref('ko-KR')
const newLanguage = ref('en-US')
const newLanguageTitle = ref('')
const fileInput = ref<HTMLInputElement | null>(null)
const availableLanguages = computed(() => languages.filter(item => !selected.value?.document.localized_content.some(content => content.language_code === item.code)))

async function action(work: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = ''; notice.value = ''
  try { await work() } catch (cause) { error.value = cause instanceof Error ? cause.message : '작업에 실패했습니다.' }
  finally { busy.value = false }
}
async function refreshProjects() { projects.value = await api<ProjectSummary[]>('/projects') }
async function refreshSelected() {
  if (selected.value) selected.value = await api<ProjectRecord>(`/projects/${selected.value.document.project_id}`)
  await refreshProjects()
}
function accept(record: ProjectRecord, language?: string) {
  selected.value = record
  activeLanguage.value = language ?? record.document.source_language
  dirty.value = false
  studioDirty.value = false
  newLanguage.value = availableLanguages.value[0]?.code ?? ''
}
function mayDiscard() { return !(dirty.value || studioDirty.value) || window.confirm('저장하지 않은 변경을 버리고 이동할까요?') }
function goTo(destination: Page) {
  if (page.value === destination || !mayDiscard()) return
  page.value = destination
  studioDirty.value = false
}
async function initialize() {
  await action(async () => {
    await connect()
    const [list, config, engines] = await Promise.all([api<ProjectSummary[]>('/projects'), api<SettingsResponse>('/settings'), api<Provider[]>('/providers')])
    projects.value = list; activeSettings.value = config.active; settings.value = { ...(config.next_start ?? config.active) }; providers.value = engines
    ready.value = true
  })
}
async function openProject(id: string) {
  if (!mayDiscard()) return
  await action(async () => { accept(await api<ProjectRecord>(`/projects/${id}`)); page.value = 'overview' })
}
async function createProject() {
  if (!newTitle.value.trim() || !mayDiscard()) return
  await action(async () => {
    const record = await api<ProjectRecord>('/projects', 'POST', { title: newTitle.value.trim(), source_language: newSource.value })
    accept(record); page.value = 'overview'; createOpen.value = false; newTitle.value = ''
    notice.value = '새 프로젝트를 저장했습니다.'
    await refreshProjects()
  })
}
async function importJson(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || !mayDiscard()) return
  await action(async () => {
    if (!file.name.toLowerCase().endsWith('.json')) throw new Error('JSON 파일을 선택하세요.')
    if (file.size > 4 * 1024 * 1024) throw new Error('JSON 파일은 4MiB 이하여야 합니다.')
    let document: unknown
    try { document = JSON.parse((await file.text()).replace(/^\uFEFF/, '')) } catch { throw new Error('올바른 UTF-8 JSON 파일이 아닙니다.') }
    accept(await api<ProjectRecord>('/projects/import', 'POST', document)); page.value = 'overview'
    notice.value = '원고를 가져왔습니다. 이미지 파일 가져오기는 2단계에서 연결됩니다.'
    await refreshProjects()
  })
}
async function saveProject() {
  const record = selected.value
  if (!record) return
  await action(async () => {
    accept(await api<ProjectRecord>(`/projects/${record.document.project_id}`, 'PUT', { revision: record.revision, document: record.document }), activeLanguage.value)
    notice.value = '변경 내용을 저장했습니다.'
    await refreshProjects()
  })
}
async function addLanguage() {
  const record = selected.value
  if (!record || !newLanguage.value || !newLanguageTitle.value.trim()) return
  if (dirty.value) { error.value = '현재 변경 내용을 먼저 저장하세요.'; return }
  await action(async () => {
    accept(await api<ProjectRecord>(`/projects/${record.document.project_id}/languages`, 'POST', { revision: record.revision, language_code: newLanguage.value, title: newLanguageTitle.value.trim() }), newLanguage.value)
    newLanguageTitle.value = ''; notice.value = '빈 언어 버전을 추가했습니다. 번역 원고는 별도로 준비해주세요.'
    await refreshProjects()
  })
}
function exportJson() {
  if (!selected.value) return
  const url = URL.createObjectURL(new Blob([JSON.stringify(selected.value.document, null, 2)], { type: 'application/json' }))
  const anchor = document.createElement('a'); anchor.href = url; anchor.download = `${selected.value.document.project_id}.json`; anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
async function saveSettings() {
  await action(async () => {
    const result = await api<{ message: string }>('/settings', 'PUT', settings.value)
    notice.value = result.message
  })
}
window.addEventListener('beforeunload', event => { if (dirty.value) { event.preventDefault(); event.returnValue = '' } })
onMounted(initialize)
</script>

<template>
  <div class="app-shell min-h-screen bg-base-200 text-base-content">
    <aside class="sidebar bg-base-100">
      <a class="brand" href="#" @click.prevent="goTo('projects')"><span class="brand-mark">☾</span><span>달빛 공방<small>FAIRYTALE STUDIO</small></span></a>
      <p class="nav-caption">나의 제작 공간</p>
      <nav aria-label="주 메뉴">
        <button v-for="item in navigation.filter(item => item.id === 'projects' || item.id === 'settings')" :key="item.id" :class="['nav-item', { active: page === item.id }]" :aria-current="page === item.id ? 'page' : undefined" @click="goTo(item.id)"><span aria-hidden="true">{{ item.icon }}</span>{{ item.label }}</button>
      </nav>
      <div v-if="selected" class="workspace-nav">
        <div class="workspace-nav-title"><small>현재 프로젝트</small><strong>{{ selected.document.localized_content.find(item => item.language_code === selected?.document.source_language)?.title || selected.document.project_id }}</strong><button type="button" @click="goTo('projects')">프로젝트 바꾸기 ↗</button></div>
        <p class="nav-caption">프로젝트 작업실</p>
        <nav aria-label="프로젝트 작업 메뉴"><button v-for="item in workspaceNavigation" :key="item.id" :class="['nav-item', { active: page === item.id }]" :aria-current="page === item.id ? 'page' : undefined" @click="goTo(item.id)"><span aria-hidden="true">{{item.icon}}</span>{{item.label}}</button></nav>
      </div>
      <div class="local-note"><span class="status-dot"></span>내 PC에 안전하게 저장<p>원고와 결과물은 로컬에서 관리됩니다.</p><small>다국어 동화 제작 작업 공간</small></div>
    </aside>

    <main>
      <header class="topbar bg-base-100"><span><button type="button" class="breadcrumb-button" @click="goTo('projects')">프로젝트 목록</button><span v-if="workspacePage && selected" class="slash"> / </span><button v-if="workspacePage && selected" type="button" class="breadcrumb-button" @click="goTo('overview')">{{selected.document.localized_content.find(item => item.language_code === activeLanguage)?.title || selected.document.project_id}}</button><span class="slash"> / </span>{{ navigation.find(item => item.id === page)?.label }}</span><span :class="['connection', { offline: !ready }]">{{ ready ? '● 로컬 서버 연결됨' : '○ 서버 연결 대기' }}</span></header>
      <div class="page-content">
        <FeedbackModal v-if="error || notice" :text="error || notice" :error="!!error" @close="error='';notice=''" />
        <div v-if="busy" class="working" role="status">처리 중입니다…</div>
        <div v-if="!ready" class="empty-state panel"><span class="empty-icon">☾</span><h1>작업 공간에 연결하기</h1><p>로컬 FastAPI 서버를 실행한 후 연결해주세요.</p><button class="primary" :disabled="busy" @click="initialize">다시 연결</button></div>

        <template v-else-if="page === 'projects'">
          <section class="page-heading"><div><p class="eyebrow">YOUR STORY STARTS HERE</p><h1>이야기를 담는 공간</h1><p>하나의 이야기, 여러 언어. 새로운 동화 제작을 시작하세요.</p></div><div class="actions"><button :disabled="busy" @click="fileInput?.click()">↑ JSON 가져오기</button><button class="primary" :disabled="busy" @click="createOpen = !createOpen">＋ 새 프로젝트</button></div></section>
          <input ref="fileInput" class="hidden" type="file" accept=".json,application/json" aria-label="원고 JSON 선택" @change="importJson" />
          <form v-if="createOpen" class="panel create-form" @submit.prevent="createProject"><label>동화 제목<input v-model="newTitle" maxlength="200" required placeholder="어떤 이야기를 들려주실 건가요?" /></label><label>원본 언어<select v-model="newSource"><option v-for="language in languages" :key="language.code" :value="language.code">{{ language.label }}</option></select></label><button class="primary" :disabled="busy || !newTitle.trim()">프로젝트 만들기</button><button type="button" @click="createOpen = false">취소</button></form>
          <div class="stats"><div><span>전체 프로젝트</span><strong>{{ projects.length.toString().padStart(2, '0') }}</strong></div><div><span>작업 중인 언어 버전</span><strong>{{ projects.reduce((sum, item) => sum + item.languages.length, 0).toString().padStart(2, '0') }}</strong></div><div class="stat-note"><span class="moon">☾</span><p>오늘의 작은 이야기가<br /><b>누군가의 큰 상상이 되도록.</b></p></div></div>
          <div class="section-heading"><h2>나의 프로젝트 <span>{{ projects.length }}</span></h2><input v-model="query" class="search" type="search" aria-label="프로젝트 검색" placeholder="제목으로 검색" /></div>
          <div v-if="!projects.length" class="panel empty-state"><span class="empty-icon">▤</span><h2>첫 번째 동화를 준비해볼까요?</h2><p>새 프로젝트를 만들거나 준비한 다국어 원고 JSON을 가져오세요.<br />삽화와 음성은 다음 제작 단계에서 연결합니다.</p><button class="primary" @click="createOpen = true">첫 프로젝트 만들기</button></div>
          <p v-else-if="!filteredProjects.length" class="muted">검색 결과가 없습니다.</p>
          <div v-else class="project-grid"><button v-for="project in filteredProjects" :key="project.project_id" :disabled="busy" :class="['project-card', { selected: selected?.document.project_id === project.project_id }]" @click="openProject(project.project_id)"><div class="card-art" aria-hidden="true"><span>☾</span><i>✧</i><b>✦</b><small>FAIRYTALE / {{ project.scene_count }} SCENES</small></div><div class="card-body"><span class="badge">원고 준비</span><h3>{{ project.title }}</h3><div class="language-badges"><span v-for="language in project.languages" :key="language">{{ languageName(language) }}</span></div><footer><span>{{ new Date(project.updated_at).toLocaleDateString('ko-KR') }}</span><span>프로젝트 열기 ↗</span></footer></div></button></div>
        </template>
        <template v-else-if="page === 'overview' && selected && localized">
          <section class="page-heading workspace-heading"><div><p class="eyebrow">PROJECT WORKSPACE</p><h1>{{localized.title}}</h1><p>이 프로젝트의 원고와 제작 과정을 한곳에서 관리하세요.</p></div><button type="button" @click="goTo('projects')">← 프로젝트 목록</button></section>
          <div class="language-tabs" role="group" aria-label="작업 언어"><button v-for="item in selected.document.localized_content" :key="item.language_code" :class="{active:activeLanguage===item.language_code}" @click="activeLanguage=item.language_code">{{languageName(item.language_code)}} <small v-if="item.language_code===selected.document.source_language">원본</small></button></div>
          <div class="workspace-summary"><div><small>장면</small><strong>{{selected.document.scenes.length}}개</strong><button type="button" @click="goTo('scenes')">장면 편집 →</button></div><div><small>현재 언어 대사</small><strong>{{dialogueCount}}개</strong><button type="button" @click="goTo('scenes')">대사 편집 →</button></div><div><small>목소리 연결</small><strong>{{connectedVoices}} / {{selected.document.characters.length}}명</strong><button type="button" @click="goTo('voices')">음성 작업 →</button></div></div>
          <div class="workspace-next panel"><div><h2>이어서 작업하기</h2><p>{{!dialogueCount?'장면과 대사를 작성해 주세요.':connectedVoices<selected.document.characters.length?'등장인물의 목소리를 연결해 주세요.':'음성을 확인하고 영상 제작으로 이어가세요.'}}</p></div><button class="primary" type="button" @click="goTo(!dialogueCount?'scenes':connectedVoices<selected.document.characters.length?'voices':'video')">다음 작업 열기 →</button></div>
          <section v-if="selected && localized" class="panel detail">
            <div class="section-heading"><div><h2>프로젝트 정보</h2></div><div class="actions"><span v-if="dirty" class="unsaved">저장 전 변경 있음</span><button :disabled="busy" @click="exportJson">JSON 내보내기</button><button class="primary" :disabled="busy || !dirty" @click="saveProject">변경 저장</button></div></div>
            <div class="editor-grid"><label>언어별 제목<input v-model="localized.title" maxlength="200" @input="dirty = true" /></label><label>언어별 설명<textarea v-model="localized.description" rows="3" maxlength="5000" @input="dirty = true"></textarea></label></div>
            <div class="project-meta"><span>공유 장면 <b>{{ selected.document.scenes.length }}개</b></span><span>출력 <b>1080p · 30fps</b></span><span>음악 <b>{{ localized.music_override ? '언어별 설정' : '공유 BGM' }}</b></span></div>
            <form v-if="availableLanguages.length" class="add-language" @submit.prevent="addLanguage"><label>언어 추가<select v-model="newLanguage"><option v-for="item in availableLanguages" :key="item.code" :value="item.code">{{ item.label }}</option></select></label><label>새 언어의 제목<input v-model="newLanguageTitle" required maxlength="200" placeholder="번역된 동화 제목" /></label><button :disabled="busy || dirty || !newLanguageTitle.trim()">＋ 언어 버전 추가</button></form>
            <p class="path"><strong>프로젝트 저장 위치</strong><code>{{ selected.project_path }}</code></p>
            <details v-if="selected.warnings.length" class="warnings"><summary>제작 전 확인할 항목 {{ selected.warnings.length }}개</summary><ul><li v-for="(warning, index) in selected.warnings" :key="index">{{ warning }}</li></ul></details>
            <details class="source-preview"><summary>현재 언어의 원고 확인</summary><div v-if="!localized.scenes.length" class="muted">등록된 장면이 없습니다. 장면이 포함된 JSON을 가져와주세요.</div><article v-for="scene in localized.scenes" :key="scene.scene_id"><h3>{{ scene.scene_id }}</h3><p v-if="!scene.dialogues.length" class="muted">이 언어의 원고가 아직 없습니다.</p><p v-for="line in scene.dialogues" :key="line.dialogue_id"><span class="speaker">{{ line.speaker_id }}</span>{{ line.dialogue }}</p></article></details>
          </section>
        </template>

        <template v-else-if="page === 'settings'">
          <section class="page-heading"><div><p class="eyebrow">LOCAL WORKSPACE</p><h1>작업 환경 설정</h1><p>프로젝트 데이터와 AI 모델의 저장 위치를 관리합니다.</p></div></section>
          <form class="panel settings-form" @submit.prevent="saveSettings"><h2>저장 위치</h2><label>프로젝트 데이터 폴더<input v-model="settings.data_root" required placeholder="C:\Users\사용자명\Documents\FairyTale" /></label><label>AI 모델 폴더<input v-model="settings.model_root" required placeholder="D:\FairyTaleModels" /></label><p class="muted">로컬 드라이브의 절대 경로를 입력하세요. 변경은 서버 재시작 후 적용됩니다. 기존 파일을 자동 이동하지 않으므로, 다른 데이터 폴더를 선택하면 그 폴더의 프로젝트 목록이 표시됩니다.</p><p class="path"><strong>현재 사용 중인 데이터 폴더</strong><code>{{ activeSettings?.data_root }}</code><strong>현재 사용 중인 모델 폴더</strong><code>{{ activeSettings?.model_root }}</code></p><button class="primary" :disabled="busy">다음 실행에 적용할 경로 저장</button></form>
          <StudioPanel page="settings" :record="selected" @refresh="refreshSelected" />
        </template>

        <template v-else-if="selected">
          <section class="page-heading workspace-heading"><div><p class="eyebrow">{{localized?.title}} / {{languageName(activeLanguage)}}</p><h1>{{ navigation.find(item => item.id === page)?.label }}</h1><p>이 프로젝트의 장면과 소리를 제작합니다.</p></div><button type="button" @click="goTo('overview')">작업실 홈으로 →</button></section>
          <StudioPanel :page="page" :record="selected" :initial-language="activeLanguage" @language="activeLanguage=$event" @dirty="studioDirty=$event" @refresh="refreshSelected" />
        </template>
        <div v-else class="panel empty-state"><h2>프로젝트를 먼저 열어 주세요.</h2><button class="primary" @click="page='projects'">프로젝트 목록 보기</button></div>
      </div>
    </main>
  </div>
</template>

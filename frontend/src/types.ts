export interface Music { music_prompt: string; mood_tags: string[]; instrumental: true; seed: number }
export interface FishOptions { emotion: string; style: string; instruction: string; speed: number; volume: number; normalize_loudness: boolean; temperature: number; top_p: number; format: 'wav' | 'pcm' | 'mp3' | 'opus'; sample_rate: 8000 | 16000 | 24000 | 32000 | 44100 | 48000 }
export const defaultFishOptions = (): FishOptions => ({emotion:'neutral',style:'',instruction:'',speed:1,volume:0,normalize_loudness:true,temperature:0.7,top_p:0.7,format:'wav',sample_rate:44100})
export interface Dialogue { fish_options?: FishOptions | null; dialogue_id: string; speaker_id: string; dialogue: string; subtitle: string; spoken_text: string | null; emotion: string; speed: number; pause_after_ms: number; subtitle_offset_ms?: number }
export interface LocalizedContent {
  language_code: string; title: string; description: string
  speech_provider?: 'local-qwen' | 'fish-audio'
  voice_bindings: { speaker_id: string; voice_profile_id: string | null; fish_profile_id?: string | null }[]
  scenes: { scene_id: string; dialogues: Dialogue[]; music_asset_id?: string | null; music_disabled?: boolean }[]
  music_override: Music | null
  music_asset_id?: string | null
}
export interface ProjectDocument {
  schema_version: '2.0'; project_id: string; source_language: string; target_languages: string[]
  characters: { character_id: string; name: string; role: 'narrator' | 'character' }[]
  scenes: { scene_id: string; order: number; image_path: string; motion: string; transition_ms: number; music: Music | null }[]
  music: Music; localized_content: LocalizedContent[]
  output_settings: { width: 1920; height: 1080; fps: 30; video_codec: 'h264'; audio_codec: 'aac'; container: 'mp4'; subtitles: 'burn_in' | 'sidecar' | 'none'; subtitle_style?: 'cozy' | 'highlight'; subtitle_font?: 'Malgun Gothic' | 'Noto Sans CJK KR' | 'Arial'; subtitle_size?: number; subtitle_margin_v?: number }
}
export interface ProjectRecord { document: ProjectDocument; revision: number; updated_at: string; project_path: string; warnings: string[] }
export interface ProjectSummary { project_id: string; title: string; languages: string[]; scene_count: number; revision: number; updated_at: string }
export interface StorageSettings { data_root: string; model_root: string }
export interface SettingsResponse { active: StorageSettings; next_start: StorageSettings | null }
export interface Provider { id: string; name: string; kind: string; status: string; note: string }

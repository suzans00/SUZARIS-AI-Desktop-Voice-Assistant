export type CoreState = 'idle' | 'listening' | 'thinking' | 'speaking' | 'error'
export type View = 'home' | 'conversations' | 'files' | 'planner' | 'activity' | 'system' | 'settings'

export interface Settings {
  provider: 'anthropic' | 'gemini' | 'openai_compatible'
  model: string
  openai_base_url: string
  user_name: string
  wake_word_enabled: boolean
  stt_model: string
  stt_language: string
  tts_engine: 'local' | 'sapi' | 'edge' | 'off'
  tts_voice: string
  tts_rate: number
  barge_in: boolean
  follow_up_seconds: number
  index_roots: string[]
  index_contents: boolean
  theme: 'light' | 'dark' | 'system'
  weather_location: string
  units: 'metric' | 'imperial'
  hotkey: string
  launch_at_startup: boolean
  pinned_apps: string[]
}

export interface AiStatus {
  ready: boolean
  provider: string
  model: string
  problem: string
  has_key: Record<string, boolean>
}
export interface VoiceStatus {
  stt: 'off' | 'loading' | 'ready' | 'error'
  tts: 'off' | 'loading' | 'ready' | 'error'
  detail: string
  progress: number | null
}
export interface IndexStatus { files: number; documents: number; scanning: boolean; last_full: number | null }
export interface FileItem {
  path: string
  name: string
  folder: string
  is_dir: boolean
  size: number
  modified: number
  snippet: string
}
export interface FileResults { query: string; items: FileItem[] }
export interface Confirm { id: number; title: string; detail: string; danger: boolean; seconds: number }
export interface Activity {
  id: number
  tool: string
  title: string
  detail: string
  status: 'done' | 'failed' | 'declined'
  created: number
}
export interface Command { id: number; text: string; source: string; created: number }
export interface Note { id: number; body: string; updated: number }
export interface Reminder { id: number; body: string; due: number }
export interface Memory { id: number; fact: string }
export interface Conversation { id: number; title: string; updated: number; turns: number }
export interface Turn { id: number; source: string; user_text: string; assistant_text: string; created: number }
export interface Snapshot {
  cpu: number
  ram: number
  ram_used: number
  ram_total: number
  disk: number
  disk_free: number
  disk_total: number
  down: number
  up: number
  battery: { percent: number; charging: boolean; minutes_left: number | null } | null
}
export interface Details {
  computer: string
  system: string
  processor: string
  cores: number
  threads: number
  boot_time: number
}
export interface Hello {
  state: CoreState
  settings: Settings
  voice: VoiceStatus
  ai: AiStatus
  index: IndexStatus
  details: Details
  conversation: number | null
  confirms: Confirm[]
}
export interface ToolReply { ok: boolean; message: string; ui: ({ type: string } & Partial<FileResults>) | null }

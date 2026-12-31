import { create } from 'zustand'
import { microphone, player } from '../services/audio'
import { desktop } from '../services/bridge'
import { client } from '../services/client'
import type {
  Activity, AiStatus, Command, Confirm, CoreState, Details, FileResults, Hello, IndexStatus, Settings, Snapshot,
  ToolReply, Turn, View, VoiceStatus,
} from '../services/types'

export interface Notice { id: number; level: 'info' | 'warning'; text: string }
export interface Exchange { turn: number; user: string; answer: string; error: string; done: boolean }

interface AssistantStore {
  view: View
  online: boolean
  startupProblem: string
  core: CoreState
  micOn: boolean
  transcript: string
  exchange: Exchange | null
  settings: Settings | null
  ai: AiStatus | null
  voice: VoiceStatus | null
  index: IndexStatus | null
  details: Details | null
  snapshot: Snapshot | null
  history: { cpu: number[]; ram: number[] }
  confirms: Confirm[]
  notices: Notice[]
  files: FileResults | null
  filesForTurn: number | null
  activity: Activity[]
  commands: Command[]
  apps: string[]
  refresh: { notes: number; reminders: number }
}

export const useAssistant = create<AssistantStore>(() => ({
  view: 'home', online: false, startupProblem: '', core: 'idle', micOn: false, transcript: '', exchange: null,
  settings: null, ai: null, voice: null, index: null, details: null, snapshot: null, history: { cpu: [], ram: [] },
  confirms: [], notices: [], files: null, filesForTurn: null, activity: [], commands: [], apps: [],
  refresh: { notes: 0, reminders: 0 },
}))

const set = useAssistant.setState
const get = useAssistant.getState
let noticeId = 0

export function notify(text: string, level: Notice['level'] = 'info') {
  const id = ++noticeId
  set((s) => ({ notices: [...s.notices.filter((n) => n.text !== text), { id, level, text }].slice(-3) }))
  setTimeout(() => dismiss(id), 7000)
}
export const dismiss = (id: number) => set((s) => ({ notices: s.notices.filter((n) => n.id !== id) }))
const complain = (error: unknown) => notify(error instanceof Error ? error.message : 'That didn’t work.', 'warning')

function applyTheme(theme: Settings['theme']) {
  const dark = theme === 'dark' || (theme === 'system' && matchMedia('(prefers-color-scheme: dark)').matches)
  document.documentElement.classList.toggle('dark', dark)
  desktop?.setTheme(dark)
}
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
  const theme = get().settings?.theme
  if (theme) applyTheme(theme)
})

client.onStatus = (online) => {
  set(online ? { online, startupProblem: '' } : { online, core: 'idle', confirms: [], transcript: '' })
  if (!online) player.stop()
}

async function loadLists() {
  const [commands, activity, apps] = await Promise.all([
    client.call<Command[]>('commands.recent'), client.call<Activity[]>('activity.list'), client.call<string[]>('apps.list'),
  ])
  set({ commands, activity, apps })
}

client.listen((m) => {
  switch (m.type) {
    case 'hello': {
      const { state, conversation: _, ...rest } = m.value as Hello
      set({ core: state, ...rest })
      applyTheme(rest.settings.theme)
      loadLists().catch(complain)
      if (rest.settings.wake_word_enabled && !get().micOn) void setMic(true, true)
      break
    }
    case 'state': return set({ core: m.value, ...(m.value === 'idle' ? { transcript: '' } : {}) })
    case 'wake': return player.chime()
    case 'transcript': return set({ transcript: m.text })
    case 'turn.start':
      return set({ transcript: '', exchange: { turn: m.turn, user: m.text, answer: '', error: '', done: false } })
    case 'turn.delta':
      return set((s) => s.exchange?.turn === m.turn
        ? { exchange: { ...s.exchange!, answer: s.exchange!.answer + m.text } } : {})
    case 'turn.end': {
      set((s) => s.exchange?.turn === m.turn ? { exchange: { ...s.exchange!, error: m.error, done: true } } : {})
      client.call<Command[]>('commands.recent').then((commands) => set({ commands })).catch(() => {})
      return
    }
    case 'ui':
      if (m.item.type === 'files') set((s) => ({ files: m.item, filesForTurn: s.exchange?.turn ?? null }))
      if (m.item.type === 'refresh') bump(m.item.what)
      return
    case 'audio': return player.play(m.turn, m.data)
    case 'audio.end': return player.finish(m.turn, m.count)
    case 'audio.stop': return player.stop()
    case 'audio.duck': return player.volume(0.12)
    case 'audio.resume': return player.volume(1)
    case 'confirm':
      return set((s) => ({ confirms: [...s.confirms, m.item] }))
    case 'confirm.done': return set((s) => ({ confirms: s.confirms.filter((c) => c.id !== m.id) }))
    case 'activity': return set((s) => ({ activity: [m.item, ...s.activity].slice(0, 100) }))
    case 'notice': return notify(m.text, m.level)
    case 'ai': return set({ ai: m.status })
    case 'voice': return set({ voice: m.status })
    case 'index': return set({ index: m.status })
    case 'settings': return set({ settings: m.value }), applyTheme(m.value.theme)
    case 'reminder':
      desktop?.notify(m.late ? `Missed reminder from ${m.due}` : 'Reminder', m.text)
      notify(`${m.late ? `Missed at ${m.due}` : 'Reminder'}: ${m.text}`)
      return bump('reminders')
  }
})

const bump = (what: 'notes' | 'reminders') => set((s) => ({ refresh: { ...s.refresh, [what]: s.refresh[what] + 1 } }))

// Actions ---------------------------------------------------------------------------
export async function setMic(on: boolean, quiet = false) {
  try {
    if (on) await microphone.start()
    else {
      await microphone.stop()
      await client.call('mic.off').catch(() => {})
    }
    set({ micOn: microphone.on })
  } catch (error) {
    set({ micOn: false })
    if (quiet) return
    const name = error instanceof DOMException ? error.name : ''
    notify(name === 'NotAllowedError' ? 'Microphone access is blocked. Allow it in Windows privacy settings.'
      : name === 'NotFoundError' ? 'I can’t find a microphone. Plug one in and try again.'
        : 'The microphone couldn’t start.', 'warning')
  }
}

/** The big button: stop talking, or start listening. */
export async function pressMic() {
  const { core, voice, confirms } = get()
  if (confirms.length) return
  if (core === 'listening' || core === 'speaking' || core === 'thinking') {
    player.stop()
    return void client.call(core === 'listening' ? 'mic.off' : 'turn.cancel').catch(complain)
  }
  if (voice?.stt !== 'ready') return notify(voice?.detail || 'Speech recognition is still starting.', 'warning')
  if (!get().micOn) await setMic(true)
  if (get().micOn) await client.call('mic.activate').catch(complain)
}

export function ask(text: string) {
  if (!text.trim()) return
  set({ view: 'home' })
  client.call('turn.text', { text }).catch(complain)
}

/** Run a tool from a button. It goes through the same safety checks as a spoken request. */
export async function runTool(name: string, args: object, quiet = false): Promise<ToolReply | null> {
  try {
    const reply = await client.call<ToolReply>('tool.run', { name, args })
    if (!reply.ok && !reply.message.startsWith('The user did not approve')) notify(reply.message, 'warning')
    else if (reply.ok && !quiet) notify(reply.message)
    if (reply.ui?.type === 'refresh') bump((reply.ui as unknown as { what: 'notes' | 'reminders' }).what)
    return reply
  } catch (error) {
    complain(error)
    return null
  }
}

export async function saveSettings(changes: Partial<Settings>) {
  try {
    set({ settings: await client.call<Settings>('settings.set', { changes }) })
    if (changes.wake_word_enabled !== undefined) await setMic(changes.wake_word_enabled)
    return true
  } catch (error) {
    complain(error)
    return false
  }
}

export function answer(id: number, approved: boolean) {
  client.call('confirm.answer', { id, approved }).catch(complain)
}

export async function newConversation() {
  await client.call('conversations.new').catch(complain)
  set({ exchange: null, transcript: '', view: 'home' })
}

export async function resumeConversation(id: number) {
  try {
    const turns = await client.call<Turn[]>('conversations.open', { id })
    const last = turns.at(-1)
    set({
      view: 'home', files: null,
      exchange: last ? { turn: 0, user: last.user_text, answer: last.assistant_text, error: '', done: true } : null,
    })
  } catch (error) {
    complain(error)
  }
}

export function startAssistant() {
  desktop?.onBackend((status) => set({ startupProblem: status.state === 'failed' ? status.message : '' }))
  desktop?.onActivate(() => void pressMic())
  client.start()
  const poll = setInterval(async () => {
    if (document.hidden || !client.online) return
    try {
      const snapshot = await client.call<Snapshot>('system.snapshot')
      set((s) => ({
        snapshot,
        history: { cpu: [...s.history.cpu, snapshot.cpu].slice(-60), ram: [...s.history.ram, snapshot.ram].slice(-60) },
      }))
    } catch { /* The next reading will try again. */ }
  }, 2000)
  return () => {
    clearInterval(poll)
    client.stop()
  }
}

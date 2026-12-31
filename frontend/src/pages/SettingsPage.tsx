import { FolderPlus, X } from 'lucide-react'
import { useEffect, useId, useState, type ReactNode } from 'react'
import { Page } from '../components/Page'
import { notify, saveSettings, useAssistant } from '../hooks/useAssistant'
import { useList } from '../hooks/useList'
import { desktop } from '../services/bridge'
import { client } from '../services/client'
import { shortcutFrom } from '../services/format'
import type { Memory, Settings } from '../services/types'

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="panel mb-4 px-5 pb-2 pt-4">
      <h2 className="panel-title mb-1 text-base">{title}</h2>
      <div className="divide-y divide-line">{children}</div>
    </section>
  )
}

function Row({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,380px)] items-center gap-6 py-3">
      <div><p className="font-medium">{label}</p>{hint && <p className="text-[13px] text-soft">{hint}</p>}</div>
      <div className="flex items-center justify-end gap-2">{children}</div>
    </div>
  )
}

function Toggle({ label, on, change }: { label: string; on: boolean; change: (on: boolean) => void }) {
  return (
    <button role="switch" aria-checked={on} aria-label={label} onClick={() => change(!on)}
      className={`relative h-6 w-11 shrink-0 rounded-full transition-colors ${on ? 'bg-red' : 'bg-line-strong'}`}
      style={on ? undefined : { background: 'var(--line-strong)' }}>
      <span className={`absolute left-0.5 top-0.5 size-5 rounded-full bg-white shadow transition-transform ${on ? 'translate-x-5' : ''}`} />
    </button>
  )
}

/** A text box that saves when you leave it or press Enter. */
function Text({ label, value, save, ...rest }: { label: string; value: string; save: (v: string) => void; placeholder?: string; maxLength?: number }) {
  const [draft, setDraft] = useState(value)
  useEffect(() => setDraft(value), [value])
  const commit = () => draft.trim() !== value && save(draft.trim())
  return <input className="field" aria-label={label} value={draft} {...rest} onChange={(e) => setDraft(e.target.value)} onBlur={commit}
    onKeyDown={(e) => e.key === 'Enter' && commit()} />
}

function Pick({ label, value, options, change }: { label: string; value: string | number; options: [string | number, string][]; change: (v: string) => void }) {
  const known = options.some(([id]) => id === value)
  return (
    <select className="field" aria-label={label} value={value} onChange={(e) => change(e.target.value)}>
      {!known && <option value={value}>{value || 'Default'}</option>}
      {options.map(([id, text]) => <option key={id} value={id}>{text}</option>)}
    </select>
  )
}

function ApiKey({ provider }: { provider: Settings['provider'] }) {
  const saved = useAssistant((s) => s.ai?.has_key[provider])
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState(false)
  const id = useId()
  if (!desktop) return <Row label="API key" hint="In a browser, set it in the .env file."><span>{saved ? 'Set' : 'Not set'}</span></Row>
  async function submit(value: string) {
    setBusy(true)
    const result = await desktop!.setApiKey(provider, value)
    setBusy(false)
    setKey('')
    notify(result.message, result.ok ? 'info' : 'warning')
  }
  return (
    <Row label="API key" hint={saved ? 'A key is saved. It can be replaced or removed, but not shown.' : 'Encrypted with your Windows account and kept on this computer.'}>
      <form className="flex w-full gap-2" onSubmit={(e) => { e.preventDefault(); void submit(key) }}>
        <input id={id} type="password" autoComplete="off" className="field" aria-label="API key" value={key}
          placeholder={saved ? 'Enter a new key' : 'Paste your key'} onChange={(e) => setKey(e.target.value.trim())} />
        <button className="btn btn-main" disabled={!key || busy}>{busy ? 'Saving' : 'Save'}</button>
        {saved && !key && <button type="button" className="btn" disabled={busy} onClick={() => void submit('')}>Remove</button>}
      </form>
    </Row>
  )
}

function Hotkey({ value }: { value: string }) {
  const [recording, setRecording] = useState(false)
  useEffect(() => {
    if (!recording) return
    const press = async (event: KeyboardEvent) => {
      event.preventDefault()
      if (event.key === 'Escape') return setRecording(false)
      const shortcut = shortcutFrom(event)
      if (!shortcut) return
      setRecording(false)
      if (await desktop!.setHotkey(shortcut)) await saveSettings({ hotkey: shortcut })
      else notify('Another app already uses that shortcut. Try a different one.', 'warning')
    }
    addEventListener('keydown', press)
    return () => removeEventListener('keydown', press)
  }, [recording])
  return (
    <button className="btn tnum" disabled={!desktop} onClick={() => setRecording(!recording)}>
      {recording ? 'Press the new keys' : value.replace('Control', 'Ctrl').replaceAll('+', ' + ')}
    </button>
  )
}

export default function SettingsPage() {
  const { settings: s, index } = useAssistant()
  const memories = useList<Memory>('memories.list')
  const [voices, setVoices] = useState<Record<string, { id: string; label: string }[]>>({})
  const [testing, setTesting] = useState(false)
  const online = useAssistant((x) => x.online)
  useEffect(() => {
    if (online) client.call<typeof voices>('voice.list').then(setVoices).catch(() => {})
  }, [online])
  if (!s) return <Page title="Settings"><p className="text-soft">Settings appear once SUZARIS has started.</p></Page>
  const save = (changes: Partial<Settings>) => void saveSettings(changes)
  const voiceList = voices[s.tts_engine] ?? []

  return (
    <Page title="Settings">
      <Section title="Intelligence">
        <Row label="AI provider" hint={s.provider === 'gemini' ? 'Get a free key at aistudio.google.com/apikey. Google may use free-tier requests to improve its products.' : 'Answers questions and works out what you mean.'}>
          <Pick label="AI provider" value={s.provider} change={(v) => save({ provider: v as Settings['provider'], model: '' })}
            options={[['anthropic', 'Anthropic Claude'], ['gemini', 'Google Gemini (free tier)'], ['openai_compatible', 'OpenAI-compatible (OpenAI, Ollama, LM Studio)']]} />
        </Row>
        <ApiKey key={s.provider} provider={s.provider} />
        {s.provider === 'openai_compatible' && (
          <Row label="Server address" hint="Requests and the key above go to this address.">
            <Text label="Server address" value={s.openai_base_url} save={(v) => save({ openai_base_url: v })} placeholder="http://127.0.0.1:11434/v1" />
          </Row>
        )}
        <Row label="Model" hint={s.provider === 'anthropic' ? 'Haiku replies fastest. Opus reasons best.' : s.provider === 'gemini' ? 'If you hit a daily limit, pick another. Each has its own.' : 'The name your server uses.'}>
          {s.provider === 'anthropic'
            ? <Pick label="Model" value={s.model || 'claude-sonnet-5-6'} change={(v) => save({ model: v })}
              options={[['claude-haiku-5-5', 'Claude Haiku 5.5'], ['claude-sonnet-5-6', 'Claude Sonnet 5.6'], ['claude-opus-5-6', 'Claude Opus 5.6']]} />
            : s.provider === 'gemini'
              ? <Pick label="Model" value={s.model || 'gemini-3.8-flash'} change={(v) => save({ model: v })}
                options={[['gemini-3.8-flash', 'Gemini 3.8 Flash'], ['gemini-3.6-flash', 'Gemini 3.6 Flash'], ['gemini-3.5-flash-lite', 'Gemini 3.5 Flash-Lite']]} />
              : <Text label="Model" value={s.model} save={(v) => save({ model: v })} placeholder="Such as llama3.1" maxLength={120} />}
        </Row>
        <Row label="Connection" hint="Sends one very short message.">
          <button className="btn" disabled={testing} onClick={async () => {
            setTesting(true)
            const result = await client.call<{ ok: boolean; message: string }>('ai.test').catch((e: Error) => ({ ok: false, message: e.message }))
            setTesting(false)
            notify(result.message, result.ok ? 'info' : 'warning')
          }}>{testing ? 'Testing' : 'Test connection'}</button>
        </Row>
      </Section>

      <Section title="Voice">
        <Row label="Wake phrase" hint="Listens for “Hey SUZARIS” while the app is open. Audio is processed on this computer and never saved.">
          <Toggle label="Wake phrase" on={s.wake_word_enabled} change={(v) => save({ wake_word_enabled: v })} />
        </Row>
        <Row label="Interrupt by talking" hint="Turn this off if your speakers make SUZARIS interrupt itself.">
          <Toggle label="Interrupt by talking" on={s.barge_in} change={(v) => save({ barge_in: v })} />
        </Row>
        <Row label="Keep listening after a reply" hint="So you can follow up without the wake phrase.">
          <Pick label="Keep listening after a reply" value={s.follow_up_seconds} change={(v) => save({ follow_up_seconds: Number(v) })}
            options={[[0, 'Off'], [5, '5 seconds'], [7, '7 seconds'], [12, '12 seconds'], [20, '20 seconds']]} />
        </Row>
        <Row label="Voice engine" hint={s.tts_engine === 'edge' ? 'Reply text is sent to Microsoft to be spoken.' : s.tts_engine === 'off' ? 'Replies are shown but not spoken.' : 'Runs on this computer.'}>
          <Pick label="Voice engine" value={s.tts_engine} change={(v) => save({ tts_engine: v as Settings['tts_engine'], tts_voice: voices[v]?.[0]?.id ?? '' })}
            options={[['local', 'Neural, on this computer'], ['sapi', 'Windows voices'], ['edge', 'Microsoft online voices'], ['off', 'Off']]} />
        </Row>
        {s.tts_engine !== 'off' && (
          <>
            <Row label="Voice">
              <Pick label="Voice" value={s.tts_voice} change={(v) => save({ tts_voice: v })} options={voiceList.map((v) => [v.id, v.label])} />
              <button className="btn" onClick={() => void client.call('voice.preview').catch((e: Error) => notify(e.message, 'warning'))}>Play</button>
            </Row>
            <Row label="Speed">
              <input type="range" className="flex-1 accent-red" min={0.7} max={1.5} step={0.05} defaultValue={s.tts_rate} aria-label="Speed"
                onPointerUp={(e) => save({ tts_rate: Number(e.currentTarget.value) })} onKeyUp={(e) => save({ tts_rate: Number(e.currentTarget.value) })} />
              <span className="tnum w-12 text-right">{s.tts_rate.toFixed(2)}×</span>
            </Row>
          </>
        )}
        <Row label="Speech recognition" hint="Larger models are more accurate and slower. A new one downloads once.">
          <Pick label="Speech recognition" value={s.stt_model} change={(v) => save({ stt_model: v, stt_language: v.endsWith('.en') ? 'en' : 'auto' })}
            options={[['tiny.en', 'Tiny, English'], ['base.en', 'Base, English'], ['small.en', 'Small, English'], ['base', 'Base, any language'], ['small', 'Small, any language'], ['medium', 'Medium, any language']]} />
        </Row>
      </Section>

      <Section title="Files">
        <Row label="Where to search" hint={index?.scanning ? 'Scanning now.' : 'All drives unless you choose folders.'}>
          <div className="flex flex-1 flex-col items-end gap-1.5">
            {s.index_roots.map((root) => (
              <span key={root} className="flex max-w-full items-center gap-1"><span className="truncate" title={root}>{root}</span>
                <button className="btn-icon" aria-label={`Remove ${root}`} onClick={() => save({ index_roots: s.index_roots.filter((r) => r !== root) })}><X size={14} /></button></span>
            ))}
            <button className="btn" disabled={!desktop} onClick={async () => {
              const folder = await desktop!.pickFolder()
              if (folder && !s.index_roots.includes(folder)) save({ index_roots: [...s.index_roots, folder] })
            }}><FolderPlus size={15} />Choose a folder</button>
          </div>
        </Row>
        <Row label="Search inside documents" hint="Indexes the text of your documents. The index stays on this computer.">
          <Toggle label="Search inside documents" on={s.index_contents} change={(v) => save({ index_contents: v })} />
        </Row>
      </Section>

      <Section title="App">
        <Row label="Your name" hint="What SUZARIS calls you."><Text label="Your name" value={s.user_name} save={(v) => save({ user_name: v })} maxLength={60} /></Row>
        <Row label="Theme"><Pick label="Theme" value={s.theme} change={(v) => save({ theme: v as Settings['theme'] })} options={[['light', 'Light'], ['dark', 'Dark'], ['system', 'Match Windows']]} /></Row>
        <Row label="Weather location"><Text label="Weather location" value={s.weather_location} save={(v) => save({ weather_location: v })} placeholder="City name" maxLength={80} /></Row>
        <Row label="Units"><Pick label="Units" value={s.units} change={(v) => save({ units: v as Settings['units'] })} options={[['metric', 'Celsius, km/h'], ['imperial', 'Fahrenheit, mph']]} /></Row>
        <Row label="Shortcut to talk" hint="Works from any app. Press Esc to cancel a change."><Hotkey value={s.hotkey} /></Row>
        <Row label="Start with Windows" hint="Opens quietly in the system tray.">
          <Toggle label="Start with Windows" on={s.launch_at_startup} change={async (v) => {
            if (!desktop) return notify('This needs the desktop app.', 'warning')
            if (await desktop.setLaunchAtStartup(v)) save({ launch_at_startup: v })
            else notify('Windows didn’t accept that change.', 'warning')
          }} />
        </Row>
        <Row label="Troubleshooting"><button className="btn" disabled={!desktop} onClick={() => desktop?.openLogs()}>Open log folder</button></Row>
      </Section>

      <Section title="What SUZARIS remembers">
        {memories.items?.length ? memories.items.map((m) => (
          <div key={m.id} className="flex items-center gap-3 py-2"><p className="selectable flex-1 break-words">{m.fact}</p>
            <button className="btn-icon" aria-label={`Forget: ${m.fact}`} title="Forget" onClick={() => void client.call('memories.delete', { id: m.id }).then(memories.reload)}><X size={15} /></button></div>
        )) : <p className="py-3 text-soft">Nothing yet. Say “remember that…” to add something.</p>}
      </Section>
    </Page>
  )
}

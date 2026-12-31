import { Mic, MicOff } from 'lucide-react'
import { useEffect, useState } from 'react'
import { desktop } from '../services/bridge'
import { setMic, useAssistant } from '../hooks/useAssistant'
import type { View } from '../services/types'

const TABS: [View, string][] = [
  ['home', 'Home'], ['conversations', 'Conversations'], ['files', 'Files'], ['planner', 'Planner'],
  ['activity', 'Activity'], ['system', 'System'], ['settings', 'Settings'],
]

export function Mark({ size = 26 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <circle cx="16" cy="16" r="13.5" stroke="var(--gold)" strokeWidth="1.8" />
      <ellipse cx="16" cy="16" rx="13.5" ry="5" transform="rotate(-24 16 16)" stroke="var(--red)" strokeWidth="2.4" />
      <ellipse cx="16" cy="16" rx="4.6" ry="13.5" transform="rotate(-24 16 16)" stroke="var(--gold)" strokeWidth="1.4" />
      <circle cx="16" cy="16" r="4" fill="var(--red)" />
    </svg>
  )
}

function Clock() {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000)
    return () => clearInterval(timer)
  }, [])
  return (
    <time className="tnum wide text-[13px]" dateTime={now.toISOString()} title={now.toDateString()}>
      {now.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}
    </time>
  )
}

export function TopBar() {
  const { view, online, ai, micOn, voice, startupProblem } = useAssistant()
  const status = startupProblem ? ['Offline', 'var(--red)', startupProblem]
    : !online ? ['Starting', 'var(--gold)', 'Waiting for the backend']
      : ai?.ready ? ['Online', '#2f8f5b', `Connected to ${ai.model}`]
        : ['Local only', 'var(--gold)', ai?.problem ?? '']
  const loading = voice?.stt === 'loading'
  return (
    <header className="drag flex h-14 shrink-0 items-center gap-6 border-b border-line px-5"
      style={{ paddingRight: desktop ? 156 : 20 }}>
      <div className="flex items-center gap-2.5">
        <Mark />
        <span className="wide text-[15px] tracking-[0.08em]">SUZARIS</span>
      </div>
      <nav className="no-drag flex h-full items-stretch gap-0.5" aria-label="Main">
        {TABS.map(([id, label]) => (
          <button key={id} onClick={() => useAssistant.setState({ view: id })} aria-current={view === id ? 'page' : undefined}
            className={`relative px-2.5 text-[13px] transition-colors ${view === id ? 'font-semibold' : 'text-soft hover:text-ink'}`}>
            {label}
            {view === id && <span className="absolute inset-x-2.5 -bottom-px h-0.5 bg-red" />}
          </button>
        ))}
      </nav>
      <div className="no-drag ml-auto flex items-center gap-4 text-[13px]">
        <span className="flex items-center gap-1.5" title={status[2]} role="status">
          <span className="size-2 rounded-full" style={{ background: status[1] }} />{status[0]}
        </span>
        <button onClick={() => void setMic(!micOn)} disabled={!online} className="flex items-center gap-1.5 rounded-md hover:text-red"
          title={loading ? voice?.detail : micOn ? 'Turn the microphone off' : 'Turn the microphone on'}>
          {micOn ? <Mic size={15} className="text-cyan-ink" /> : <MicOff size={15} />}
          {loading ? 'Mic loading' : micOn ? 'Mic on' : 'Mic off'}
        </button>
        <Clock />
      </div>
    </header>
  )
}

import { AnimatePresence, motion } from 'framer-motion'
import { ArrowUp, Mic, Square, SquarePen } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import Core from '../animations/Core'
import { Waveform } from '../animations/Waveform'
import { FileList } from '../components/FileList'
import { Shortcuts } from '../components/Shortcuts'
import { ask, newConversation, pressMic, useAssistant } from '../hooks/useAssistant'
import { ago, bytes } from '../services/format'

const EXAMPLES = ['Find my latest PDF', 'What’s 18% of 2,450?', 'Remind me to stretch in 30 minutes']
const fade = { initial: { opacity: 0, y: 10 }, animate: { opacity: 1, y: 0 }, exit: { opacity: 0, y: -6 }, transition: { duration: 0.28 } }

function statusLine(s: ReturnType<typeof useAssistant.getState>) {
  if (s.startupProblem) return s.startupProblem
  if (!s.online) return 'Starting up'
  if (s.confirms.length) return 'Waiting for your answer'
  if (s.core === 'listening') return 'Listening'
  if (s.core === 'thinking') return 'Thinking'
  if (s.core === 'speaking') return 'Speaking. Talk over me or press stop to interrupt.'
  if (s.core === 'error') return 'That didn’t work'
  if (s.voice?.stt === 'loading') return 'Preparing speech recognition. The first start downloads it.'
  if (s.voice?.stt === 'error') return s.voice.detail
  if (s.voice?.tts === 'loading') return `Downloading the voice, ${Math.round((s.voice.progress ?? 0) * 100)}%`
  if (s.micOn && s.settings?.wake_word_enabled) return 'Say “Hey SUZARIS”, or press the microphone'
  return 'Press the microphone to talk'
}

export default function Home() {
  const store = useAssistant()
  const { core, exchange, transcript, files, filesForTurn, ai, online } = store
  const [text, setText] = useState('')
  const reply = useRef<HTMLDivElement>(null)
  const hearing = core === 'listening' && transcript
  const talking = Boolean(exchange || hearing)
  const said = hearing ? transcript : exchange?.user
  const showFiles = files && exchange && filesForTurn === exchange.turn && !hearing
  const busy = core !== 'idle' && core !== 'error'

  useEffect(() => {
    if (exchange && !exchange.done) reply.current?.scrollTo({ top: reply.current.scrollHeight })
  }, [exchange])

  return (
    <div className="grid h-full grid-rows-[minmax(0,1fr)_auto_auto] px-6 pb-5">
      <div className="mx-auto grid min-h-0 w-full max-w-[1500px] grid-cols-[minmax(0,1fr)_minmax(320px,min(38vw,56vh))_minmax(0,1fr)] items-center gap-7">
        {/* Left: the promise, then what you said */}
        <AnimatePresence mode="wait" initial={false}>
          {talking ? (
            <motion.div key="said" {...fade} className="selectable max-h-full overflow-y-auto text-right">
              <p className="mb-2 text-[13px] text-soft">You said</p>
              <p className={`break-words text-[clamp(18px,1.9vw,26px)] font-medium leading-snug ${hearing ? 'text-cyan-ink' : ''}`} aria-live="polite">{said}</p>
            </motion.div>
          ) : (
            <motion.div key="promise" {...fade} className="text-right">
              <h1 className="display text-[clamp(27px,3.35vw,52px)]" aria-label="Your Computer. Your Voice.">Your<br />Computer.</h1>
              <p className="ml-auto mt-4 min-h-[92px] max-w-[270px] text-soft">
                An intelligent assistant that understands, responds, and brings your computer to life.
              </p>
            </motion.div>
          )}
        </AnimatePresence>

        <div className="h-full min-h-0 py-1"><Core state={core} /></div>

        {/* Right: the voice, then the answer */}
        <AnimatePresence mode="wait" initial={false}>
          {talking ? (
            <motion.div key="answer" {...fade} ref={reply} className="selectable max-h-full overflow-y-auto py-4 pr-2">
              <p className="mb-2 flex items-center gap-2 text-[13px] text-soft">
                SUZARIS
                <button className="btn-icon -my-2" onClick={() => void newConversation()} aria-label="New conversation" title="New conversation">
                  <SquarePen size={14} />
                </button>
              </p>
              {!hearing && exchange && (
                <div className="text-[clamp(16px,1.35vw,19px)] leading-relaxed">
                  {exchange.answer
                    ? <p className="whitespace-pre-wrap break-words">{exchange.answer.trimEnd()}</p>
                    : !exchange.done && <p className="text-soft">Working on it…</p>}
                  {exchange.error && <p className="mt-2 text-red">{exchange.error}</p>}
                </div>
              )}
              {showFiles && files.items.length > 0 && (
                <div className="mt-3 border-t border-line">
                  <FileList items={files.items.slice(0, 3)} compact />
                  {files.items.length > 3 && (
                    <button className="btn btn-small mt-2" onClick={() => useAssistant.setState({ view: 'files' })}>
                      See all {files.items.length} results
                    </button>
                  )}
                </div>
              )}
            </motion.div>
          ) : (
            <motion.div key="voice" {...fade}>
              <p className="display text-[clamp(27px,3.35vw,52px)]" aria-hidden="true">Your<br />Voice.</p>
              <div className="mt-4 flex min-h-[92px] flex-col items-start gap-1">
                {online && ai && !ai.ready ? (
                  <>
                    <p className="max-w-[280px] text-soft">Everyday commands work now. {ai.problem}</p>
                    <button className="btn btn-small mt-1.5" onClick={() => useAssistant.setState({ view: 'settings' })}>Open Settings</button>
                  </>
                ) : EXAMPLES.map((example) => (
                  <button key={example} disabled={!online} onClick={() => ask(example)}
                    className="text-left text-soft underline decoration-line-strong decoration-1 underline-offset-4 hover:text-red">{example}</button>
                ))}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      {/* Voice and text input */}
      <div className="mx-auto w-full max-w-[620px]">
        <p className="mb-2 min-h-5 text-center text-[13px] text-soft" role="status">{statusLine(store)}</p>
        <div className="relative grid h-[82px] place-items-center">
          <Waveform state={core} />
          <button className="mic" data-state={core} onClick={() => void pressMic()} disabled={!online}
            aria-label={core === 'listening' ? 'Stop listening' : busy ? 'Stop' : 'Start talking'}>
            {busy ? <Square size={22} fill="currentColor" /> : <Mic size={28} strokeWidth={1.8} />}
          </button>
        </div>
        <form className="relative mt-3" onSubmit={(e) => {
          e.preventDefault()
          ask(text)
          setText('')
        }}>
          <input className="field !h-11 !rounded-full !pl-5 !pr-12" placeholder="Or type a request" aria-label="Type a request"
            value={text} maxLength={8000} onChange={(e) => setText(e.target.value)} />
          <button className="absolute right-1.5 top-1.5 grid size-8 place-items-center rounded-full bg-ink text-paper disabled:opacity-25"
            disabled={!text.trim() || !online} aria-label="Send"><ArrowUp size={17} /></button>
        </form>
      </div>

      <div className="mx-auto mt-4 grid h-[clamp(132px,20vh,190px)] w-full max-w-[1500px] grid-cols-3 gap-3">
        <Shortcuts />
        <RecentCommands />
        <SystemGlance />
      </div>
    </div>
  )
}

function RecentCommands() {
  const commands = useAssistant((s) => s.commands)
  const unique = commands.filter((c, i) => commands.findIndex((o) => o.text === c.text) === i).slice(0, 12)
  return (
    <section className="panel flex min-h-0 flex-col p-4 pb-2" aria-label="Recent commands">
      <h2 className="panel-title mb-1.5">Recent commands</h2>
      {unique.length ? (
        <ul className="min-h-0 flex-1 overflow-y-auto">
          {unique.map((c) => (
            <li key={c.id}>
              <button className="flex w-full items-baseline gap-3 py-1 text-left hover:text-red" onClick={() => ask(c.text)} title="Run this again">
                <span className="min-w-0 flex-1 truncate">{c.text}</span>
                <span className="tnum shrink-0 text-[13px] text-soft">{ago(c.created)}</span>
              </button>
            </li>
          ))}
        </ul>
      ) : <p className="text-[13px] text-soft">What you ask will be listed here, ready to run again.</p>}
    </section>
  )
}

function SystemGlance() {
  const snapshot = useAssistant((s) => s.snapshot)
  const rows: [string, number, string][] = snapshot ? [
    ['Processor', snapshot.cpu, `${Math.round(snapshot.cpu)}%`],
    ['Memory', snapshot.ram, `${bytes(snapshot.ram_used)} of ${bytes(snapshot.ram_total)}`],
    snapshot.battery ? ['Battery', snapshot.battery.percent, `${snapshot.battery.percent}%${snapshot.battery.charging ? ', charging' : ''}`]
      : ['Disk', snapshot.disk, `${bytes(snapshot.disk_free)} free`],
  ] : []
  return (
    <section className="panel flex min-h-0 flex-col p-4" aria-label="System">
      <h2 className="panel-title mb-2">System</h2>
      {rows.length ? (
        <dl className="flex flex-1 flex-col justify-evenly gap-1">
          {rows.map(([label, value, detail]) => (
            <div key={label} className="grid grid-cols-[74px_1fr] items-center gap-x-3 text-[13px]">
              <dt className="text-soft">{label}</dt>
              <dd className="flex items-center gap-3">
                <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-line">
                  <span className="block h-full rounded-full transition-[width] duration-700"
                    style={{ width: `${value}%`, background: label !== 'Battery' && value > 88 ? 'var(--red)' : 'var(--gold)' }} />
                </span>
                <span className="tnum w-[104px] text-right">{detail}</span>
              </dd>
            </div>
          ))}
        </dl>
      ) : <p className="text-[13px] text-soft">Waiting for the first reading.</p>}
    </section>
  )
}

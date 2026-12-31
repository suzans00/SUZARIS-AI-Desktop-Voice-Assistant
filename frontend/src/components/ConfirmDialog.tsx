import { AnimatePresence, motion } from 'framer-motion'
import { useEffect, useRef, useState } from 'react'
import { answer, useAssistant } from '../hooks/useAssistant'
import type { Confirm } from '../services/types'

/** Approval for anything destructive or private. The wording comes from code, never from the AI. */
export function ConfirmDialog() {
  const confirm = useAssistant((s) => s.confirms.at(-1))
  return <AnimatePresence>{confirm && <Dialog key={confirm.id} confirm={confirm} />}</AnimatePresence>
}

function Dialog({ confirm }: { confirm: Confirm }) {
  const [left, setLeft] = useState(confirm.seconds)
  const no = useRef<HTMLButtonElement>(null)
  const dialog = useRef<HTMLDivElement>(null)
  const micOn = useAssistant((s) => s.micOn)
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null
    no.current?.focus()
    const timer = setInterval(() => setLeft((s) => Math.max(0, s - 1)), 1000)
    const keys = (event: KeyboardEvent) => {
      if (event.key === 'Escape') answer(confirm.id, false)
      if (event.key === 'Tab') {
        const buttons = [...dialog.current!.querySelectorAll('button')]
        const at = buttons.indexOf(document.activeElement as HTMLButtonElement)
        event.preventDefault()
        buttons[(at + (event.shiftKey ? -1 : 1) + buttons.length) % buttons.length].focus()
      }
    }
    addEventListener('keydown', keys)
    return () => {
      clearInterval(timer)
      removeEventListener('keydown', keys)
      before?.focus()
    }
  }, [confirm.id])

  return (
    <motion.div className="fixed inset-0 z-50 grid place-items-center bg-black/40 p-6" initial={{ opacity: 0 }}
      animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.12 }}>
      <motion.div ref={dialog} role="alertdialog" aria-modal="true" aria-labelledby="confirm-title" aria-describedby="confirm-detail"
        initial={{ y: 10, scale: 0.98 }} animate={{ y: 0, scale: 1 }}
        className="panel w-full max-w-[440px] p-6 shadow-2xl shadow-black/30">
        <h2 id="confirm-title" className="wide break-words text-xl leading-snug">{confirm.title}</h2>
        <p id="confirm-detail" className="selectable mt-2 max-h-52 overflow-y-auto whitespace-pre-wrap break-words text-soft">
          {confirm.detail}
        </p>
        <div className="mt-6 flex items-center gap-2.5">
          <button ref={no} className="btn flex-1" onClick={() => answer(confirm.id, false)}>No, leave it</button>
          <button className="btn btn-main flex-1" onClick={() => answer(confirm.id, true)}>Yes, go ahead</button>
        </div>
        <p className="tnum mt-3 text-center text-[13px] text-soft">
          {micOn && 'You can also say yes or no. '}Nothing happens if you don’t answer in {left} s.
        </p>
      </motion.div>
    </motion.div>
  )
}

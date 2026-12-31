import { AnimatePresence, motion } from 'framer-motion'
import { X } from 'lucide-react'
import { dismiss, useAssistant } from '../hooks/useAssistant'

export function Notices() {
  const notices = useAssistant((s) => s.notices)
  return (
    <div className="pointer-events-none fixed right-5 top-[68px] z-40 flex w-80 flex-col gap-2" role="status" aria-live="polite">
      <AnimatePresence>
        {notices.map((n) => (
          <motion.div key={n.id} layout initial={{ opacity: 0, x: 16 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }}
            className="panel pointer-events-auto flex items-start gap-2 py-2.5 pl-3.5 pr-1.5 shadow-lg shadow-black/10"
            style={{ borderColor: n.level === 'warning' ? 'var(--red)' : 'var(--line-strong)' }}>
            <p className="selectable min-w-0 flex-1 break-words py-1 text-[13px] leading-snug">{n.text}</p>
            <button className="btn-icon" onClick={() => dismiss(n.id)} aria-label="Dismiss"><X size={14} /></button>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  )
}

import { Trash2, X } from 'lucide-react'
import { useState } from 'react'
import { Page } from '../components/Page'
import { notify, runTool, useAssistant } from '../hooks/useAssistant'
import { useList } from '../hooks/useList'
import { client } from '../services/client'
import { ago, dateTime } from '../services/format'
import type { Note, Reminder } from '../services/types'

function soon() {
  const at = new Date(Date.now() + 3600_000 - new Date().getTimezoneOffset() * 60_000)
  return at.toISOString().slice(0, 16)
}

export default function PlannerPage() {
  const refresh = useAssistant((s) => s.refresh)
  const notes = useList<Note>('notes.list', refresh.notes)
  const reminders = useList<Reminder>('reminders.list', refresh.reminders)
  const [note, setNote] = useState('')
  const [task, setTask] = useState('')
  const [at, setAt] = useState(soon)

  return (
    <Page title="Planner">
      <div className="grid grid-cols-2 items-start gap-5">
        <section className="panel p-5">
          <h2 className="panel-title mb-3 text-base">Reminders</h2>
          <form className="flex flex-col gap-2" onSubmit={async (e) => {
            e.preventDefault()
            if ((await runTool('create_reminder', { text: task, at }))?.ok) setTask('')
          }}>
            <input className="field" placeholder="Remind me to…" aria-label="Reminder" value={task} maxLength={500} onChange={(e) => setTask(e.target.value)} />
            <div className="flex gap-2">
              <input type="datetime-local" className="field" aria-label="When" value={at} onChange={(e) => setAt(e.target.value)} />
              <button className="btn btn-main" disabled={!task.trim() || !at}>Set reminder</button>
            </div>
          </form>
          <ul className="mt-4 divide-y divide-line">
            {reminders.items?.map((r) => (
              <li key={r.id} className="flex items-center gap-2 py-2">
                <div className="min-w-0 flex-1"><p className="break-words">{r.body}</p><p className="tnum text-[13px] text-soft">{dateTime(r.due)}</p></div>
                <button className="btn-icon" aria-label={`Cancel reminder: ${r.body}`} title="Cancel" onClick={() => void runTool('cancel_reminder', { id: r.id })}><X size={16} /></button>
              </li>
            ))}
          </ul>
          {reminders.items?.length === 0 && <p className="text-soft">Nothing coming up. Reminders are spoken aloud while SUZARIS is running.</p>}
        </section>

        <section className="panel p-5">
          <h2 className="panel-title mb-3 text-base">Notes</h2>
          <form className="flex flex-col gap-2" onSubmit={async (e) => {
            e.preventDefault()
            if ((await runTool('create_note', { text: note }))?.ok) setNote('')
          }}>
            <textarea className="field" rows={3} placeholder="Write a note" aria-label="New note" value={note} maxLength={10000} onChange={(e) => setNote(e.target.value)} />
            <button className="btn btn-main self-end" disabled={!note.trim()}>Save note</button>
          </form>
          <ul className="mt-4 divide-y divide-line">
            {notes.items?.map((n) => (
              <li key={`${n.id}-${n.updated}`} className="flex items-start gap-2 py-2.5">
                <div className="min-w-0 flex-1">
                  <textarea className="selectable block w-full resize-none bg-transparent [field-sizing:content]" defaultValue={n.body} aria-label="Edit note"
                    onBlur={(e) => {
                      const text = e.target.value
                      if (!text.trim()) e.target.value = n.body
                      else if (text !== n.body) client.call('notes.update', { id: n.id, text }).then(() => {
                        notify('Note updated.')
                        void notes.reload()
                      }).catch((error: Error) => notify(error.message, 'warning'))
                    }} />
                  <p className="text-[13px] text-soft">{ago(n.updated)}</p>
                </div>
                <button className="btn-icon" aria-label="Delete note" title="Delete" onClick={() => void runTool('delete_note', { id: n.id })}><Trash2 size={16} /></button>
              </li>
            ))}
          </ul>
          {notes.items?.length === 0 && <p className="mt-2 text-soft">No notes yet. You can also say “take a note that…”</p>}
        </section>
      </div>
    </Page>
  )
}

import { Check, Pencil, Plus, X } from 'lucide-react'
import { useState } from 'react'
import { runTool, saveSettings, useAssistant } from '../hooks/useAssistant'

const SUGGESTED = ['Google Chrome', 'Visual Studio Code', 'File Explorer', 'Notepad', 'Calculator', 'Settings', 'Spotify', 'Word']

export function Shortcuts() {
  const { apps, settings } = useAssistant()
  const [editing, setEditing] = useState(false)
  const [query, setQuery] = useState('')
  const pinned = settings?.pinned_apps ?? []
  const shown = (pinned.length ? pinned : SUGGESTED.filter((name) => apps.includes(name))).slice(0, 6)
  const matches = apps.filter((name) => !shown.includes(name) && name.toLowerCase().includes(query.toLowerCase())).slice(0, 30)

  return (
    <section className="panel flex min-h-0 flex-col p-4" aria-label="App shortcuts">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="panel-title">App shortcuts</h2>
        <button className="btn-icon -my-1.5" onClick={() => setEditing(!editing)} aria-label={editing ? 'Done' : 'Change shortcuts'}
          title={editing ? 'Done' : 'Change shortcuts'}>{editing ? <Check size={15} /> : <Pencil size={14} />}</button>
      </div>
      {editing && (
        <input className="field mb-2 !h-8 text-[13px]" placeholder="Search your apps" value={query} autoFocus
          onChange={(e) => setQuery(e.target.value)} aria-label="Search your apps" />
      )}
      {!shown.length && !editing && <p className="text-[13px] text-soft">Use the pencil to add the apps you open most.</p>}
      <div className="grid min-h-0 flex-1 auto-rows-[29px] grid-cols-2 gap-x-1.5 gap-y-1 overflow-y-auto">
        {shown.map((name) => (
          <button key={name} title={editing ? `Remove ${name}` : `Open ${name}`}
            className="flex items-center gap-2 rounded-lg border border-line px-2.5 text-left text-[13px] hover:border-gold"
            onClick={() => editing ? void saveSettings({ pinned_apps: shown.filter((n) => n !== name) })
              : void runTool('open_application', { name }, true)}>
            <span className="min-w-0 flex-1 truncate">{name}</span>{editing && <X size={13} className="shrink-0 text-red" />}
          </button>
        ))}
        {editing && shown.length < 6 && matches.map((name) => (
          <button key={name} title={`Add ${name}`} onClick={() => void saveSettings({ pinned_apps: [...shown, name] })}
            className="flex items-center gap-2 rounded-lg px-2.5 text-left text-[13px] text-soft hover:text-ink">
            <Plus size={13} className="shrink-0" /><span className="truncate">{name}</span>
          </button>
        ))}
      </div>
    </section>
  )
}

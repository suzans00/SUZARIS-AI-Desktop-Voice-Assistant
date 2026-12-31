import { Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Empty, Page } from '../components/Page'
import { newConversation, notify, resumeConversation } from '../hooks/useAssistant'
import { useList } from '../hooks/useList'
import { client } from '../services/client'
import { ago } from '../services/format'
import type { Conversation, Turn } from '../services/types'

export default function ConversationsPage() {
  const { items, reload } = useList<Conversation>('conversations.list')
  const [selected, setSelected] = useState<number | null>(null)
  const [turns, setTurns] = useState<Turn[]>([])
  const [removing, setRemoving] = useState(false)
  const current = items?.find((c) => c.id === selected) ?? items?.[0]

  useEffect(() => {
    setRemoving(false)
    if (current) client.call<Turn[]>('conversations.turns', { id: current.id }).then(setTurns).catch(() => setTurns([]))
  }, [current?.id])

  async function remove() {
    if (!current) return
    await client.call('conversations.delete', { id: current.id }).catch((e: Error) => notify(e.message, 'warning'))
    setSelected(null)
    setRemoving(false)
    void reload()
  }

  return (
    <Page title="Conversations" action={<button className="btn" onClick={() => void newConversation()}>New conversation</button>}>
      {items && !items.length && <Empty title="No conversations yet">Talk or type on the Home screen, and each conversation is saved here.</Empty>}
      {current && (
        <div className="grid grid-cols-[280px_minmax(0,1fr)] items-start gap-4">
          <ul className="panel max-h-[calc(100vh-190px)] overflow-y-auto p-1.5">
            {items!.map((c) => (
              <li key={c.id}>
                <button onClick={() => setSelected(c.id)} aria-current={c.id === current.id}
                  className={`w-full rounded-lg px-3 py-2 text-left ${c.id === current.id ? 'bg-line' : 'hover:bg-line/50'}`}>
                  <span className="block truncate font-medium">{c.title}</span>
                  <span className="text-[13px] text-soft">{ago(c.updated)}, {c.turns} {c.turns === 1 ? 'message' : 'messages'}</span>
                </button>
              </li>
            ))}
          </ul>
          <div className="panel max-h-[calc(100vh-190px)] overflow-y-auto p-5">
            <div className="mb-5 flex gap-2">
              <button className="btn btn-small btn-main" onClick={() => void resumeConversation(current.id)}>Continue</button>
              {removing ? (
                <>
                  <button className="btn btn-small" onClick={() => void remove()}>Delete for good</button>
                  <button className="btn btn-small" onClick={() => setRemoving(false)}>Keep it</button>
                </>
              ) : <button className="btn btn-small" onClick={() => setRemoving(true)}><Trash2 size={14} />Delete</button>}
            </div>
            <ol className="selectable flex flex-col gap-5">
              {turns.map((t) => (
                <li key={t.id}>
                  <p className="font-semibold">{t.user_text}</p>
                  <p className="mt-1 max-w-[65ch] whitespace-pre-wrap break-words">{t.assistant_text}</p>
                </li>
              ))}
            </ol>
          </div>
        </div>
      )}
    </Page>
  )
}

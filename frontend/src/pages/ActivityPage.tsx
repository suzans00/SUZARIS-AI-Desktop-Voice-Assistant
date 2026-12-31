import { Empty, Page } from '../components/Page'
import { useAssistant } from '../hooks/useAssistant'
import { client } from '../services/client'
import { ago } from '../services/format'

const STATUS = { done: ['Done', 'var(--gold-ink)'], failed: ['Failed', 'var(--red)'], declined: ['Not approved', 'var(--soft)'] }

export default function ActivityPage() {
  const activity = useAssistant((s) => s.activity)
  return (
    <Page title="Activity" action={activity.length > 0 && (
      <button className="btn" onClick={() => void client.call('activity.clear').then(() => useAssistant.setState({ activity: [] }))}>Clear activity</button>
    )}>
      <p className="-mt-3 mb-5 max-w-xl text-soft">Every action SUZARIS took on this computer, including the ones that failed or that you turned down.</p>
      {activity.length ? (
        <ul className="panel divide-y divide-line px-5">
          {activity.map((a) => (
            <li key={a.id} className="grid grid-cols-[110px_minmax(0,1fr)_90px] items-baseline gap-4 py-3">
              <span className="text-[13px] font-semibold" style={{ color: STATUS[a.status][1] }}>{STATUS[a.status][0]}</span>
              <div className="selectable min-w-0"><p className="break-words font-medium">{a.title}</p><p className="break-words text-[13px] text-soft">{a.detail}</p></div>
              <span className="tnum text-right text-[13px] text-soft">{ago(a.created)}</span>
            </li>
          ))}
        </ul>
      ) : <Empty title="Nothing yet">Actions appear here as soon as SUZARIS takes them.</Empty>}
    </Page>
  )
}

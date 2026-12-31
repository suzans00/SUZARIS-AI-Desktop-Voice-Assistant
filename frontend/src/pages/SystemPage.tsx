import { Page } from '../components/Page'
import { useAssistant } from '../hooks/useAssistant'
import { useList } from '../hooks/useList'
import { bytes, dateTime } from '../services/format'

function Trend({ label, values, detail, color }: { label: string; values: number[]; detail: string; color: string }) {
  const points = values.map((v, i) => `${(60 - values.length + i) * (100 / 59)},${38 - v * 0.36}`)
  const line = points.join(' ')
  return (
    <section className="panel overflow-hidden p-5 pb-0">
      <h2 className="panel-title">{label}</h2>
      <p className="display tnum mt-1 text-[34px]">{Math.round(values.at(-1) ?? 0)}%</p>
      <p className="tnum text-soft">{detail}</p>
      <svg viewBox="0 0 100 40" preserveAspectRatio="none" className="-mx-5 mt-3 block h-24 w-[calc(100%+40px)]" role="img"
        aria-label={`${label} over the last two minutes`}>
        <line x1="0" x2="100" y1="20" y2="20" stroke="var(--line)" vectorEffect="non-scaling-stroke" />
        {points.length > 1 && (
          <>
            <polygon points={`${points[0].split(',')[0]},40 ${line} 100,40`} fill={color} opacity="0.13" />
            <polyline points={line} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" />
          </>
        )}
      </svg>
    </section>
  )
}

export default function SystemPage() {
  const { snapshot: s, history, details: d } = useAssistant()
  const { items } = useList<{ name: string; memory: number }>('system.processes', Math.floor(history.cpu.length / 5))
  const top = items?.[0]?.memory ?? 1
  const facts: [string, string][] = d && s ? [
    ['Computer', d.computer], ['System', d.system], ['Processor', `${d.processor}, ${d.cores} cores`],
    ['Disk', `${bytes(s.disk_free)} free of ${bytes(s.disk_total)}`],
    ['Network', `${bytes(s.down)}/s down, ${bytes(s.up)}/s up`],
    ['Battery', s.battery ? `${s.battery.percent}%${s.battery.charging ? ', charging' : s.battery.minutes_left ? `, about ${Math.floor(s.battery.minutes_left / 60)} h ${s.battery.minutes_left % 60} min left` : ''}` : 'None'],
    ['On since', dateTime(d.boot_time)],
  ] : []
  return (
    <Page title="System">
      <div className="grid grid-cols-2 gap-4">
        <Trend label="Processor" values={history.cpu} detail={d ? `${d.threads} threads` : ' '} color="var(--red)" />
        <Trend label="Memory" values={history.ram} detail={s ? `${bytes(s.ram_used)} of ${bytes(s.ram_total)}` : ' '} color="var(--gold)" />
        <section className="panel p-5">
          <h2 className="panel-title mb-2">This computer</h2>
          <dl className="selectable divide-y divide-line">
            {facts.map(([label, value]) => (
              <div key={label} className="grid grid-cols-[92px_1fr] py-2"><dt className="text-soft">{label}</dt><dd className="tnum break-words">{value}</dd></div>
            ))}
          </dl>
        </section>
        <section className="panel p-5">
          <h2 className="panel-title mb-2">Using the most memory</h2>
          <ul>
            {items?.map((p) => (
              <li key={p.name} className="py-1.5">
                <div className="flex justify-between gap-3"><span className="truncate">{p.name}</span><span className="tnum shrink-0 text-soft">{bytes(p.memory)}</span></div>
                <div className="mt-1 h-1 rounded-full bg-line"><div className="h-full rounded-full bg-gold" style={{ width: `${(p.memory / top) * 100}%` }} /></div>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </Page>
  )
}

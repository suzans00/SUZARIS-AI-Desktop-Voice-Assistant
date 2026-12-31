import { Search } from 'lucide-react'
import { useState } from 'react'
import { FileList } from '../components/FileList'
import { Empty, Page } from '../components/Page'
import { runTool, useAssistant } from '../hooks/useAssistant'
import { client } from '../services/client'
import type { FileResults } from '../services/types'

const KINDS = [['', 'Anything'], ['folder', 'Folders'], ['project', 'Projects'], ['document', 'Documents'], ['pdf', 'PDFs'],
  ['spreadsheet', 'Spreadsheets'], ['image', 'Images'], ['video', 'Videos'], ['audio', 'Audio'], ['code', 'Code']]

export default function FilesPage() {
  const { files, index } = useAssistant()
  const [query, setQuery] = useState('')
  const [kind, setKind] = useState('')
  const [days, setDays] = useState('')
  const [inside, setInside] = useState(false)
  const [searching, setSearching] = useState(false)

  async function search() {
    setSearching(true)
    const reply = inside
      ? await runTool('search_file_contents', { query }, true)
      : await runTool('search_files', { query, kind, modified_within_days: days ? Number(days) : null, newest_first: !query }, true)
    setSearching(false)
    if (reply?.ok) {
      const found = reply.ui?.type === 'files' ? (reply.ui as unknown as FileResults) : { query, items: [] }
      useAssistant.setState({ files: found, filesForTurn: null })
    }
  }

  return (
    <Page title="Files" action={index && (
      <p className="tnum flex items-center gap-3 text-[13px] text-soft">
        {index.files.toLocaleString()} items indexed{index.scanning ? ', still scanning' : ''}
        <button className="btn btn-small" disabled={index.scanning} onClick={() => void client.call('index.rebuild')}>Scan again</button>
      </p>
    )}>
      <form className="mb-5 flex flex-wrap items-center gap-2.5" onSubmit={(e) => {
        e.preventDefault()
        void search()
      }}>
        <input className="field min-w-64 flex-1" placeholder={inside ? 'Words inside a document' : 'File or folder name'} autoFocus
          aria-label="Search" value={query} onChange={(e) => setQuery(e.target.value)} />
        {!inside && (
          <>
            <select className="field !w-36" value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Type">
              {KINDS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
            <select className="field !w-40" value={days} onChange={(e) => setDays(e.target.value)} aria-label="Changed">
              <option value="">Any time</option><option value="1">Last 24 hours</option><option value="7">Last 7 days</option>
              <option value="30">Last 30 days</option><option value="365">Last year</option>
            </select>
          </>
        )}
        <button className="btn btn-main" disabled={searching || (inside && !query.trim())}><Search size={15} />{searching ? 'Searching' : 'Search'}</button>
        <label className="flex w-full items-center gap-2 text-soft">
          <input type="checkbox" className="size-4 accent-red" checked={inside} onChange={(e) => setInside(e.target.checked)} />
          Search the text inside documents
        </label>
      </form>
      {files?.items.length ? (
        <div className="panel px-5 py-1.5">
          <FileList items={files.items} onDeleted={(path) =>
            useAssistant.setState({ files: { ...files, items: files.items.filter((f) => f.path !== path) } })} />
        </div>
      ) : files ? <Empty title="Nothing matched">Try fewer words, or a different type.</Empty>
        : <Empty title="Search this computer">Or just ask: “Find my latest PDF.”</Empty>}
    </Page>
  )
}

import { AppWindow, Archive, FileCode, FileText, Film, Folder, FolderOpen, Image, Music, Table, Trash2 } from 'lucide-react'
import { runTool } from '../hooks/useAssistant'
import { ago, bytes } from '../services/format'
import type { FileItem } from '../services/types'

const ICONS: [RegExp, typeof Folder][] = [
  [/\.(png|jpe?g|gif|webp|bmp|heic|svg|tiff|psd)$/i, Image], [/\.(mp4|mkv|mov|avi|webm|wmv)$/i, Film],
  [/\.(mp3|wav|flac|m4a|ogg|aac)$/i, Music], [/\.(xlsx?|csv|ods)$/i, Table], [/\.(zip|rar|7z|tar|gz)$/i, Archive],
  [/\.(exe|msi|lnk)$/i, AppWindow], [/\.(py|[jt]sx?|java|c|cpp|cs|go|rs|rb|php|html|css|sql|ipynb)$/i, FileCode],
]

export function FileList({ items, compact = false, onDeleted }: {
  items: FileItem[]; compact?: boolean; onDeleted?: (path: string) => void
}) {
  return (
    <ul className="divide-y divide-line">
      {items.map((file) => {
        const Icon = file.is_dir ? Folder : ICONS.find(([pattern]) => pattern.test(file.name))?.[1] ?? FileText
        return (
          <li key={file.path} className={`group flex items-center gap-3 ${compact ? 'py-1.5' : 'py-2.5'}`}>
            <Icon size={18} className={`shrink-0 ${file.is_dir ? 'text-gold' : 'text-soft'}`} />
            <div className="min-w-0 flex-1">
              <button className="block max-w-full truncate text-left font-medium hover:text-red" title={`Open ${file.path}`}
                onClick={() => void runTool('open_path', { path: file.path }, true)}>{file.name}</button>
              <p className="truncate text-[13px] text-soft" title={file.folder}>{file.folder}</p>
              {file.snippet && !compact && <p className="mt-0.5 line-clamp-2 text-[13px]">{file.snippet}</p>}
            </div>
            {!compact && (
              <span className="tnum w-36 shrink-0 text-right text-[13px] text-soft">
                {file.is_dir ? 'Folder' : bytes(file.size)}, {ago(file.modified).toLowerCase()}
              </span>
            )}
            <button className="btn-icon" title="Show in folder" aria-label={`Show ${file.name} in its folder`}
              onClick={() => void runTool('show_in_folder', { path: file.path }, true)}><FolderOpen size={16} /></button>
            {onDeleted && (
              <button className="btn-icon" title="Move to Recycle Bin" aria-label={`Move ${file.name} to the Recycle Bin`}
                onClick={async () => (await runTool('delete_item', { path: file.path }))?.ok && onDeleted(file.path)}>
                <Trash2 size={16} />
              </button>
            )}
          </li>
        )
      })}
    </ul>
  )
}

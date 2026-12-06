import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useVirtualizer } from '@tanstack/react-virtual'
import {
  ChevronDown,
  ChevronUp,
  File,
  FileArchive,
  FileImage,
  FileMusic,
  FileText,
  FileVideoCamera,
  Folder,
} from 'lucide-react'
import { icon_group } from '../lib/file_browser'
import type { BrowserEntry, BrowserView as BrowserViewKind, SortDirection, SortKey } from '../lib/file_browser'
import {
  column_count,
  column_entries,
  date_label,
  list_column_width,
  row_height,
  rows_per_column,
  size_label,
  type_label,
} from '../lib/file_browser_view'
import './FileBrowserView.css'

export interface FileBrowserViewProps {
  entries: BrowserEntry[]
  view: BrowserViewKind
  sort_key: SortKey
  sort_direction: SortDirection
  on_sort: (key: SortKey) => void
  marked_path: string | null
  is_dimmed: (entry: BrowserEntry) => boolean
  on_mark: (entry: BrowserEntry) => void
  on_open: (entry: BrowserEntry) => void
  message: string | null
}

function EntryIcon({ entry }: { entry: BrowserEntry }) {
  const props = { size: 16, strokeWidth: 1.75, 'aria-hidden': true as const }
  switch (icon_group(entry)) {
    case 'folder': return <Folder {...props} className="file-browser-icon-folder" />
    case 'video': return <FileVideoCamera {...props} />
    case 'audio': return <FileMusic {...props} />
    case 'image': return <FileImage {...props} />
    case 'document': return <FileText {...props} />
    case 'archive': return <FileArchive {...props} />
    default: return <File {...props} />
  }
}

function EntryOption({
  entry,
  marked_path,
  is_dimmed,
  on_mark,
  on_open,
  children,
}: {
  entry: BrowserEntry
  marked_path: string | null
  is_dimmed: boolean
  on_mark: (entry: BrowserEntry) => void
  on_open: (entry: BrowserEntry) => void
  children: ReactNode
}) {
  const marked = entry.path === marked_path
  const class_name = [
    'file-browser-entry',
    marked ? 'is-marked' : '',
    is_dimmed ? 'is-dimmed' : '',
  ].filter(Boolean).join(' ')
  return (
    <div
      role="option"
      aria-selected={marked}
      aria-disabled={is_dimmed || undefined}
      className={class_name}
      title={entry.name}
      onClick={is_dimmed ? undefined : () => on_mark(entry)}
      onDoubleClick={is_dimmed ? undefined : () => on_open(entry)}
    >
      {children}
    </div>
  )
}

export function FileBrowserView({
  entries,
  view,
  sort_key,
  sort_direction,
  on_sort,
  marked_path,
  is_dimmed,
  on_mark,
  on_open,
  message,
}: FileBrowserViewProps) {
  const details_scroll_ref = useRef<HTMLDivElement>(null)
  const list_scroll_ref = useRef<HTMLDivElement>(null)
  const [list_height, set_list_height] = useState(0)
  const rows = rows_per_column(list_height)
  const columns = column_count(entries.length, rows)
  const details_virtualizer = useVirtualizer<HTMLDivElement, HTMLDivElement>({
    count: view === 'details' ? entries.length : 0,
    getScrollElement: () => details_scroll_ref.current,
    estimateSize: () => row_height,
    overscan: 10,
  })
  const list_virtualizer = useVirtualizer<HTMLDivElement, HTMLDivElement>({
    count: view === 'list' ? columns : 0,
    getScrollElement: () => list_scroll_ref.current,
    estimateSize: () => list_column_width,
    horizontal: true,
    overscan: 3,
  })

  useEffect(() => {
    if (view !== 'list') return
    const element = list_scroll_ref.current
    if (!element) return
    set_list_height(element.clientHeight)
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(([entry]) => set_list_height(entry.contentRect.height))
    observer.observe(element)
    return () => observer.disconnect()
  }, [view, message])

  if (message !== null) {
    return <div className="file-browser-view" role="listbox"><div className="file-browser-message" role="status">{message}</div></div>
  }

  if (view === 'list') {
    return (
      <div className="file-browser-view" role="listbox">
        <div className="file-browser-list-scroll" ref={list_scroll_ref}>
          <div className="file-browser-list-canvas" style={{ width: `${list_virtualizer.getTotalSize()}px` }}>
            {list_virtualizer.getVirtualItems().map((column) => (
              <div
                className="file-browser-list-column"
                key={column.key}
                style={{ width: `${list_column_width}px`, transform: `translateX(${column.start}px)` }}
              >
                {column_entries(entries, column.index, rows).map((entry) => (
                  <EntryOption
                    key={entry.path}
                    entry={entry}
                    marked_path={marked_path}
                    is_dimmed={is_dimmed(entry)}
                    on_mark={on_mark}
                    on_open={on_open}
                  >
                    <EntryIcon entry={entry} />
                    <span className="file-browser-entry-name">{entry.name}</span>
                  </EntryOption>
                ))}
              </div>
            ))}
          </div>
        </div>
      </div>
    )
  }

  const sort_button = (key: SortKey, label: string) => {
    const active = sort_key === key
    return (
      <button className="file-browser-sort" type="button" aria-pressed={active} onClick={() => on_sort(key)}>
        <span>{label}</span>
        {active && (sort_direction === 'asc'
          ? <ChevronUp size={14} strokeWidth={1.75} aria-hidden="true" />
          : <ChevronDown size={14} strokeWidth={1.75} aria-hidden="true" />)}
      </button>
    )
  }

  return (
    <div className="file-browser-view" role="listbox">
      <div className="file-browser-details-scroll" ref={details_scroll_ref}>
        <div className="file-browser-details-header">
          {sort_button('name', 'Name')}
          {sort_button('modified_at', 'Änderungsdatum')}
          {sort_button('ext', 'Typ')}
          {sort_button('size', 'Größe')}
        </div>
        <div className="file-browser-details-canvas" style={{ height: `${details_virtualizer.getTotalSize()}px` }}>
          {details_virtualizer.getVirtualItems().map((row) => {
            const entry = entries[row.index]
            return (
              <div
                className="file-browser-details-row"
                key={entry.path}
                style={{ transform: `translateY(${row.start}px)` }}
              >
                <EntryOption
                  entry={entry}
                  marked_path={marked_path}
                  is_dimmed={is_dimmed(entry)}
                  on_mark={on_mark}
                  on_open={on_open}
                >
                  <span className="file-browser-details-name">
                    <EntryIcon entry={entry} />
                    <span className="file-browser-entry-name">{entry.name}</span>
                  </span>
                  <span className="file-browser-details-cell">{date_label(entry)}</span>
                  <span className="file-browser-details-cell">{type_label(entry)}</span>
                  <span className="file-browser-details-cell file-browser-details-size">{size_label(entry)}</span>
                </EntryOption>
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}

import { useEffect, useId, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { File } from 'lucide-react'
import type { BrowserEntry, BrowserMode, BrowserSource, FileServer, PathSource } from '../lib/file_browser'
import { is_selectable, local_path_segments, path_input_source, path_segments, suggestion_parent, suggestions } from '../lib/file_browser'
import { completion_text, enter_action, move_highlight, suggestion_delay_ms } from '../lib/path_bar'
import type { LocalWorker } from '../lib/local_worker'
import { Icon } from './Icon'
import './FileBrowserPathBar.css'

export interface FileBrowserPathBarProps {
  path: string | null
  servers: FileServer[]
  mode: BrowserMode
  source: BrowserSource | null
  detected_worker: Pick<LocalWorker, 'worker_id' | 'worker_name'> | null
  accept_extensions: string[]
  editing: boolean
  on_editing_change: (editing: boolean) => void
  load_listing: (path: string, signal: AbortSignal, source: BrowserSource) => Promise<{ entries: BrowserEntry[] }>
  on_navigate: (path: string, source: PathSource) => void
  on_choose_file: (path: string, source: BrowserSource | null) => void
}

type CachedListing = { parent: string; source_key: string; entries: BrowserEntry[] }

export function FileBrowserPathBar(props: FileBrowserPathBarProps) {
  const input_ref = useRef<HTMLInputElement>(null)
  const timer_ref = useRef<ReturnType<typeof setTimeout> | null>(null)
  const abort_ref = useRef<AbortController | null>(null)
  const request_id_ref = useRef(0)
  const editing_ref = useRef(props.editing)
  const input_value_ref = useRef(props.path ?? '')
  const cache_ref = useRef<CachedListing | null>(null)
  const listbox_id = useId()
  const [input_value, setInputValue] = useState(props.path ?? '')
  const [entries, setEntries] = useState<BrowserEntry[]>([])
  const [highlighted_index, setHighlightedIndex] = useState(-1)

  editing_ref.current = props.editing

  function cancel_pending() {
    request_id_ref.current += 1
    if (timer_ref.current !== null) window.clearTimeout(timer_ref.current)
    timer_ref.current = null
    abort_ref.current?.abort()
    abort_ref.current = null
  }

  function is_current(request_id: number, signal: AbortSignal, value: string): boolean {
    return request_id_ref.current === request_id && !signal.aborted && editing_ref.current && input_value_ref.current === value
  }

  function source_key(source: BrowserSource): string {
    return source.kind === 'local' ? `local:${source.worker_id}` : 'server'
  }

  function update_input(value: string) {
    input_value_ref.current = value
    setInputValue(value)
    setHighlightedIndex(-1)
    setEntries([])
    cancel_pending()
    const parent = suggestion_parent(value)
    const source = source_for_input(value)
    if (parent === null || source === null) return
    const request_id = request_id_ref.current
    timer_ref.current = window.setTimeout(() => {
      timer_ref.current = null
      if (!editing_ref.current || input_value_ref.current !== value || request_id_ref.current !== request_id) return
      const controller = new AbortController()
      abort_ref.current = controller
      void Promise.resolve()
        .then(() => props.load_listing(parent, controller.signal, source))
        .then((listing) => {
          if (!is_current(request_id, controller.signal, value)) return
          cache_ref.current = { parent, source_key: source_key(source), entries: listing.entries }
          setEntries(suggestions(value, listing.entries, props.mode))
        })
        .catch(() => {
          if (is_current(request_id, controller.signal, value)) setEntries([])
        })
        .finally(() => {
          if (abort_ref.current === controller) abort_ref.current = null
        })
    }, suggestion_delay_ms)
  }

  function source_for_input(value: string): BrowserSource | null {
    const input_source = path_input_source(value)
    if (input_source === 'local') {
      if (props.source?.kind === 'local') return props.source
      return props.detected_worker === null ? null : { kind: 'local', ...props.detected_worker }
    }
    if (input_source === 'server') return { kind: 'server' }
    return props.source
  }

  function finish_action(action: ReturnType<typeof enter_action>, source = props.source) {
    if (action === null) return
    if (action.kind === 'navigate') {
      cancel_pending()
      const input_source = path_input_source(input_value_ref.current)
      const source_kind = input_source ?? source?.kind ?? 'server'
      const path = source_kind === 'local' && /^[A-Za-z]:$/.test(action.path) ? `${action.path}\\` : action.path
      props.on_navigate(path, source_kind)
      props.on_editing_change(false)
      return
    }
    props.on_choose_file(action.path, source)
  }

  async function handle_enter(highlighted: BrowserEntry | null) {
    const value = input_value_ref.current
    if (highlighted !== null) {
      finish_action(enter_action(value, highlighted, cache_ref.current?.entries ?? [], props.mode, props.accept_extensions), source_for_input(value) ?? props.source)
      return
    }

    const parent = suggestion_parent(value)
    const source = source_for_input(value)
    const cached = cache_ref.current
    const has_cached_parent = parent !== null && source !== null && cached !== null
      && cached.source_key === source_key(source)
      && cached.parent.toLocaleLowerCase('de-DE') === parent.toLocaleLowerCase('de-DE')
    const cached_entries = has_cached_parent ? cached.entries : []
    if (props.mode !== 'file' || parent === null || source === null || has_cached_parent) {
      finish_action(enter_action(value, null, cached_entries, props.mode, props.accept_extensions), source)
      return
    }

    cancel_pending()
    const request_id = request_id_ref.current
    const controller = new AbortController()
    abort_ref.current = controller
    try {
      const listing = await props.load_listing(parent, controller.signal, source)
      if (!is_current(request_id, controller.signal, value)) return
      cache_ref.current = { parent, source_key: source_key(source), entries: listing.entries }
      finish_action(enter_action(value, null, listing.entries, props.mode, props.accept_extensions), source)
    } catch {
      if (is_current(request_id, controller.signal, value)) finish_action(enter_action(value, null, [], props.mode, props.accept_extensions), source)
    } finally {
      if (abort_ref.current === controller) abort_ref.current = null
    }
  }

  useEffect(() => {
    if (!props.editing) {
      cache_ref.current = null
      cancel_pending()
      setEntries([])
      return
    }
    cache_ref.current = null
    input_value_ref.current = props.path ?? ''
    setInputValue(props.path ?? '')
    setHighlightedIndex(-1)
    setEntries([])
    const input = input_ref.current
    input?.focus()
    input?.select()
    return cancel_pending
  }, [props.editing, props.source])

  useEffect(() => () => cancel_pending(), [])

  function handle_key_down(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      setHighlightedIndex((index) => move_highlight(index, entries.length, event.key === 'ArrowDown' ? 1 : -1))
      return
    }
    if (event.key === 'Tab' && entries.length > 0) {
      event.preventDefault()
      const item = entries[highlighted_index] ?? entries[0]
      update_input(completion_text(item))
      return
    }
    if (event.key === 'Enter') {
      event.preventDefault()
      void handle_enter(entries[highlighted_index] ?? null)
      return
    }
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      cancel_pending()
      setEntries([])
      props.on_editing_change(false)
    }
  }

  if (!props.editing) {
    const segments = props.source?.kind === 'local'
      ? local_path_segments(props.path ?? '', props.source.worker_name)
      : path_segments(props.path ?? '', props.servers)
    return (
      <div className="file-browser-path-bar" role="group" aria-label="Pfad" onClick={() => props.on_editing_change(true)}>
        <div className="file-browser-path-segments">
          {segments.map((segment, index) => (
            <span className="file-browser-path-segment" key={`${segment.path}-${index}`}>
              {index > 0 && <span className="file-browser-path-chevron"><Icon name="chevron-right" size="sm" /></span>}
              <button className="file-browser-crumb" type="button" title={segment.label} onClick={(event) => { event.stopPropagation(); props.on_navigate(segment.path, props.source?.kind ?? 'server') }}>
                {segment.label}
              </button>
            </span>
          ))}
        </div>
      </div>
    )
  }

  return (
    <div className="file-browser-path-bar file-browser-path-editing">
      <input
        ref={input_ref}
        aria-label="Pfad"
        aria-autocomplete="list"
        aria-controls={listbox_id}
        aria-expanded={entries.length > 0}
        value={input_value}
        onChange={(event) => update_input(event.currentTarget.value)}
        onKeyDown={handle_key_down}
        onBlur={() => props.on_editing_change(false)}
      />
      {entries.length > 0 && (
        <div className="file-browser-path-suggestions" id={listbox_id} role="listbox">
          {entries.map((entry, index) => {
            const disabled = !entry.is_dir && !is_selectable(entry, props.mode, props.accept_extensions)
            return (
              <div
                className={`file-browser-path-suggestion${index === highlighted_index ? ' highlighted' : ''}${disabled ? ' disabled' : ''}`}
                key={entry.path}
                role="option"
                aria-selected={index === highlighted_index}
                aria-disabled={disabled || undefined}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => finish_action(enter_action(input_value, entry, cache_ref.current?.entries ?? [], props.mode, props.accept_extensions), source_for_input(input_value) ?? props.source)}
              >
                {entry.is_dir ? <Icon name="folder" size="sm" /> : <File className="icon icon-sm" aria-hidden />}
                <span>{entry.name}</span>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}

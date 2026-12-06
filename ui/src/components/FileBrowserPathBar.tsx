import { useEffect, useId, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { ChevronRight, File, Folder } from 'lucide-react'
import type { BrowserEntry, BrowserMode, FileServer } from '../lib/file_browser'
import { is_selectable, path_segments, suggestion_parent, suggestions } from '../lib/file_browser'
import { completion_text, enter_action, move_highlight, suggestion_delay_ms } from '../lib/path_bar'
import './FileBrowserPathBar.css'

export interface FileBrowserPathBarProps {
  path: string | null
  servers: FileServer[]
  mode: BrowserMode
  accept_extensions: string[]
  editing: boolean
  on_editing_change: (editing: boolean) => void
  load_listing: (path: string, signal: AbortSignal) => Promise<{ entries: BrowserEntry[] }>
  on_navigate: (path: string) => void
  on_choose_file: (path: string) => void
}

type CachedListing = { parent: string; entries: BrowserEntry[] }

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

  function update_input(value: string) {
    input_value_ref.current = value
    setInputValue(value)
    setHighlightedIndex(-1)
    setEntries([])
    cancel_pending()
    const parent = suggestion_parent(value)
    if (parent === null) return
    const request_id = request_id_ref.current
    timer_ref.current = window.setTimeout(() => {
      timer_ref.current = null
      if (!editing_ref.current || input_value_ref.current !== value || request_id_ref.current !== request_id) return
      const controller = new AbortController()
      abort_ref.current = controller
      void Promise.resolve()
        .then(() => props.load_listing(parent, controller.signal))
        .then((listing) => {
          if (!is_current(request_id, controller.signal, value)) return
          cache_ref.current = { parent, entries: listing.entries }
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

  function finish_action(action: ReturnType<typeof enter_action>) {
    if (action === null) return
    if (action.kind === 'navigate') {
      cancel_pending()
      props.on_navigate(action.path)
      props.on_editing_change(false)
      return
    }
    props.on_choose_file(action.path)
  }

  async function handle_enter(highlighted: BrowserEntry | null) {
    const value = input_value_ref.current
    if (highlighted !== null) {
      finish_action(enter_action(value, highlighted, cache_ref.current?.entries ?? [], props.mode, props.accept_extensions))
      return
    }

    const parent = suggestion_parent(value)
    const cached = cache_ref.current
    const has_cached_parent = parent !== null && cached !== null && cached.parent.toLocaleLowerCase('de-DE') === parent.toLocaleLowerCase('de-DE')
    const cached_entries = has_cached_parent ? cached.entries : []
    if (props.mode !== 'file' || parent === null || has_cached_parent) {
      finish_action(enter_action(value, null, cached_entries, props.mode, props.accept_extensions))
      return
    }

    cancel_pending()
    const request_id = request_id_ref.current
    const controller = new AbortController()
    abort_ref.current = controller
    try {
      const listing = await props.load_listing(parent, controller.signal)
      if (!is_current(request_id, controller.signal, value)) return
      cache_ref.current = { parent, entries: listing.entries }
      finish_action(enter_action(value, null, listing.entries, props.mode, props.accept_extensions))
    } catch {
      if (is_current(request_id, controller.signal, value)) finish_action(enter_action(value, null, [], props.mode, props.accept_extensions))
    } finally {
      if (abort_ref.current === controller) abort_ref.current = null
    }
  }

  useEffect(() => {
    if (!props.editing) {
      cancel_pending()
      setEntries([])
      return
    }
    input_value_ref.current = props.path ?? ''
    setInputValue(props.path ?? '')
    setHighlightedIndex(-1)
    setEntries([])
    const input = input_ref.current
    input?.focus()
    input?.select()
    return cancel_pending
  }, [props.editing])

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
    const segments = path_segments(props.path ?? '', props.servers)
    return (
      <div className="file-browser-path-bar" role="group" aria-label="Pfad" onClick={() => props.on_editing_change(true)}>
        <div className="file-browser-path-segments">
          {segments.map((segment, index) => (
            <span className="file-browser-path-segment" key={`${segment.path}-${index}`}>
              {index > 0 && <ChevronRight aria-hidden="true" size={14} className="file-browser-path-chevron" />}
              <button type="button" title={segment.label} onClick={(event) => { event.stopPropagation(); props.on_navigate(segment.path) }}>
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
            const selectable = is_selectable(entry, props.mode, props.accept_extensions)
            const Icon = entry.is_dir ? Folder : File
            return (
              <div
                className={`file-browser-path-suggestion${index === highlighted_index ? ' highlighted' : ''}${selectable ? '' : ' disabled'}`}
                key={entry.path}
                role="option"
                aria-selected={index === highlighted_index}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => finish_action(enter_action(input_value, entry, cache_ref.current?.entries ?? [], props.mode, props.accept_extensions))}
              >
                <Icon aria-hidden="true" size={15} />
                <span>{entry.name}</span>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}

import { useEffect, useId, useMemo, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { ArrowLeft, ArrowRight, ArrowUp, List, RotateCw, Server, Table2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import { ApiError, get_settings, list_entries } from '../data/api'
import type { EntryListing } from '../data/types'
import { use_auth_user } from '../data/auth'
import { FileBrowserPathBar } from './FileBrowserPathBar'
import type { FileBrowserPathBarProps } from './FileBrowserPathBar'
import { FileBrowserView } from './FileBrowserView'
import { Icon } from './Icon'
import { Toolbar } from './Toolbar'
import { cache_key, default_title, initial_folder, is_dimmed, list_message, open_action } from '../lib/file_dialog'
import {
  can_go_back,
  can_go_forward,
  filter_entries,
  folder_choice,
  history_back,
  history_forward,
  history_push,
  is_selectable,
  parent_path,
  parse_view,
  server_for_path,
  sort_entries,
  status_text,
  view_storage_key,
} from '../lib/file_browser'
import type { BrowserEntry, BrowserMode, BrowserView, FileServer, History, SortDirection, SortKey } from '../lib/file_browser'
import { next_sort } from '../lib/file_browser_view'
import { starts_path_edit } from '../lib/path_bar'
import './FileBrowserDialog.css'

export interface FileBrowserDialogProps {
  open: boolean
  mode: BrowserMode
  initial_path?: string
  accept_extensions?: string[]
  title?: string
  on_select: (path: string) => void
  on_close: () => void
}

const empty_history: History = { entries: [], index: -1 }

function error_text(error: unknown): string {
  return error instanceof ApiError ? error.detail : 'Server nicht erreichbar'
}

function stored_view(): BrowserView {
  try {
    return parse_view(window.localStorage.getItem(view_storage_key))
  } catch {
    return 'list'
  }
}

export function FileBrowserDialog(props: FileBrowserDialogProps) {
  const dialog_ref = useRef<HTMLElement>(null)
  const open_ref = useRef(props.open)
  const session_ref = useRef(0)
  const request_id_ref = useRef(0)
  const request_ref = useRef<AbortController | null>(null)
  const session_abort_ref = useRef<AbortController | null>(null)
  const history_ref = useRef<History>(empty_history)
  const cache_ref = useRef(new Map<string, EntryListing>())
  const title_id = useId()
  const user = use_auth_user()
  const [servers, set_servers] = useState<FileServer[]>([])
  const [listing, set_listing] = useState<EntryListing | null>(null)
  const [current_path, set_current_path] = useState<string | null>(null)
  const [loading, set_loading] = useState(false)
  const [error, set_error] = useState<string | null>(null)
  const [history, set_history] = useState<History>(empty_history)
  const [filter, set_filter] = useState('')
  const [marked, set_marked] = useState<BrowserEntry | null>(null)
  const [editing, set_editing] = useState(false)
  const [sort_key, set_sort_key] = useState<SortKey>('name')
  const [sort_direction, set_sort_direction] = useState<SortDirection>('asc')
  const [view, set_view] = useState<BrowserView>('list')
  const accept_extensions = props.accept_extensions ?? []

  open_ref.current = props.open

  function set_history_value(value: History) {
    history_ref.current = value
    set_history(value)
  }

  function abort_current_request() {
    request_id_ref.current += 1
    request_ref.current?.abort()
    request_ref.current = null
  }

  function is_active_request(request_id: number, session_id: number, signal: AbortSignal): boolean {
    return open_ref.current && session_ref.current === session_id && request_id_ref.current === request_id && !signal.aborted
  }

  function open_path(path: string, push: boolean, preserve_filter = false) {
    abort_current_request()
    const request_id = request_id_ref.current + 1
    request_id_ref.current = request_id
    const session_id = session_ref.current
    const controller = new AbortController()
    request_ref.current = controller
    const session_abort = session_abort_ref.current
    const abort_with_session = () => controller.abort()
    if (session_abort?.signal.aborted) controller.abort()
    else session_abort?.signal.addEventListener('abort', abort_with_session, { once: true })

    set_current_path(path)
    set_loading(true)
    set_error(null)
    set_listing(null)

    void list_entries(path, true, controller.signal)
      .then((result) => {
        if (!is_active_request(request_id, session_id, controller.signal)) return
        set_listing(result)
        set_current_path(result.path)
        cache_ref.current.set(cache_key(result.path), result)
        if (push) set_history_value(history_push(history_ref.current, result.path))
        set_error(null)
        set_loading(false)
        if (!preserve_filter) set_filter('')
        set_marked(null)
      })
      .catch((request_error: unknown) => {
        if (!is_active_request(request_id, session_id, controller.signal)) return
        set_listing(null)
        set_current_path(path)
        set_error(error_text(request_error))
        set_loading(false)
      })
      .finally(() => {
        session_abort?.signal.removeEventListener('abort', abort_with_session)
        if (request_ref.current === controller) request_ref.current = null
      })
  }

  useEffect(() => {
    if (!props.open) return
    const session_id = session_ref.current + 1
    session_ref.current = session_id
    const session_abort = new AbortController()
    session_abort_ref.current = session_abort
    cache_ref.current.clear()
    set_servers([])
    set_listing(null)
    set_current_path(null)
    set_loading(true)
    set_error(null)
    set_history_value({ entries: [], index: -1 })
    set_filter('')
    set_marked(null)
    set_editing(false)
    set_sort_key('name')
    set_sort_direction('asc')
    set_view(stored_view())

    void get_settings()
      .then((settings) => {
        if (!open_ref.current || session_ref.current !== session_id || session_abort.signal.aborted) return
        const configured_servers = settings.folder_dialog.servers
        set_servers(configured_servers)
        const start_path = initial_folder(props.initial_path, configured_servers)
        if (start_path === null) set_loading(false)
        else open_path(start_path, true)
      })
      .catch((settings_error: unknown) => {
        if (!open_ref.current || session_ref.current !== session_id || session_abort.signal.aborted) return
        set_servers([])
        set_error(error_text(settings_error))
        set_loading(false)
      })

    return () => {
      if (session_ref.current !== session_id) return
      session_ref.current += 1
      session_abort.abort()
      abort_current_request()
      if (session_abort_ref.current === session_abort) session_abort_ref.current = null
    }
  }, [props.open])

  useEffect(() => {
    if (props.open) dialog_ref.current?.focus()
  }, [props.open])

  const visible_entries = useMemo(() => {
    const filtered = filter_entries(listing?.entries ?? [], filter)
    return sort_entries(filtered, sort_key, sort_direction)
  }, [listing, filter, sort_key, sort_direction])
  const message = list_message({
    loading,
    error,
    has_listing: listing !== null,
    server_count: servers.length,
    entry_count: listing?.entries.length ?? 0,
    shown_count: visible_entries.length,
  })
  const marked_path = marked?.path ?? null
  const action = open_action(marked, accept_extensions)
  const choose_folder = listing === null ? null : folder_choice(listing.path, marked)
  const active_server = current_path === null ? null : server_for_path(current_path, servers)

  function close_dialog() {
    session_ref.current += 1
    session_abort_ref.current?.abort()
    session_abort_ref.current = null
    abort_current_request()
    props.on_close()
  }

  function select_path(path: string) {
    props.on_select(path)
    close_dialog()
  }

  function load_listing(path: string, signal: AbortSignal): Promise<{ entries: BrowserEntry[] }> {
    if (signal.aborted) return Promise.reject(new DOMException('Aborted', 'AbortError'))
    const cached = cache_ref.current.get(cache_key(path))
    if (cached !== undefined) return Promise.resolve(cached)
    const session_id = session_ref.current
    const session_abort = session_abort_ref.current
    const controller = new AbortController()
    const abort_from_caller = () => controller.abort()
    const abort_from_session = () => controller.abort()
    signal.addEventListener('abort', abort_from_caller, { once: true })
    session_abort?.signal.addEventListener('abort', abort_from_session, { once: true })
    return list_entries(path, true, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted && open_ref.current && session_ref.current === session_id) {
          cache_ref.current.set(cache_key(result.path), result)
        }
        return result
      })
      .finally(() => {
        signal.removeEventListener('abort', abort_from_caller)
        session_abort?.signal.removeEventListener('abort', abort_from_session)
      })
  }

  function handle_sort(clicked: SortKey) {
    const next = next_sort(sort_key, sort_direction, clicked)
    set_sort_key(next.key)
    set_sort_direction(next.direction)
  }

  function handle_view_change(next_view: BrowserView) {
    set_view(next_view)
    try {
      window.localStorage.setItem(view_storage_key, next_view)
    } catch {}
  }

  function handle_key_down(event: KeyboardEvent<HTMLElement>) {
    if (starts_path_edit(event)) {
      event.preventDefault()
      set_editing(true)
      return
    }
    if (event.key === 'Escape') close_dialog()
  }

  if (!props.open || typeof document === 'undefined') return null

  const path_bar_props: FileBrowserPathBarProps = {
    path: current_path,
    servers,
    mode: props.mode,
    accept_extensions,
    editing,
    on_editing_change: set_editing,
    load_listing,
    on_navigate: (path) => open_path(path, true),
    on_choose_file: select_path,
  }

  return createPortal(
    <div className="file-browser-dialog-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) close_dialog() }}>
      <section
        ref={dialog_ref}
        className="file-browser-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={title_id}
        tabIndex={-1}
        onKeyDown={handle_key_down}
      >
        <header className="file-browser-dialog-header">
          <h2 id={title_id}>{props.title ?? default_title(props.mode)}</h2>
          <button className="file-browser-dialog-close" type="button" aria-label="Schließen" onClick={close_dialog}>
            <Icon name="close" size={16} />
          </button>
        </header>
        <div className="file-browser-dialog-controls">
          <div className="file-browser-dialog-navigation">
            <button type="button" title="Zurück" aria-label="Zurück" disabled={!can_go_back(history)} onClick={() => {
              const next = history_back(history_ref.current)
              set_history_value(next)
              const path = next.entries[next.index]
              if (path !== undefined) open_path(path, false)
            }}><ArrowLeft aria-hidden="true" size={16} /></button>
            <button type="button" title="Vor" aria-label="Vor" disabled={!can_go_forward(history)} onClick={() => {
              const next = history_forward(history_ref.current)
              set_history_value(next)
              const path = next.entries[next.index]
              if (path !== undefined) open_path(path, false)
            }}><ArrowRight aria-hidden="true" size={16} /></button>
            <button type="button" title="Nach oben" aria-label="Nach oben" disabled={current_path === null || (listing?.parent ?? parent_path(current_path)) === null} onClick={() => {
              if (current_path === null) return
              const parent = listing?.parent ?? parent_path(current_path)
              if (parent !== null) open_path(parent, true)
            }}><ArrowUp aria-hidden="true" size={16} /></button>
            <button type="button" title="Aktualisieren" aria-label="Aktualisieren" disabled={current_path === null} onClick={() => {
              if (current_path === null) return
              cache_ref.current.delete(cache_key(current_path))
              open_path(current_path, false, true)
            }}><RotateCw aria-hidden="true" size={16} /></button>
          </div>
          <FileBrowserPathBar {...path_bar_props} />
          <label className="file-browser-dialog-filter">
            <span>Filter</span>
            <input aria-label="Filter" placeholder="Filtern" value={filter} onChange={(event) => { set_filter(event.currentTarget.value); set_marked(null) }} />
          </label>
        </div>
        <div className="file-browser-dialog-content">
          <aside className="file-browser-dialog-sidebar">
            <h3>Server</h3>
            {servers.length === 0 ? (
              <div className="file-browser-dialog-no-servers">
                <p>Kein Dateiserver eingetragen</p>
                {user?.role === 'admin' && <Link to="/settings#dateiserver" onClick={close_dialog}>Einstellungen → Dateiserver</Link>}
              </div>
            ) : servers.map((server) => (
              <button
                key={`${server.name}-${server.address}`}
                type="button"
                title={server.name}
                aria-pressed={active_server === server}
                className={active_server === server ? 'active' : ''}
                onClick={() => open_path('\\\\' + server.address, true)}
              ><Server aria-hidden="true" size={16} /><span>{server.name}</span></button>
            ))}
          </aside>
          <FileBrowserView
            entries={visible_entries}
            view={view}
            sort_key={sort_key}
            sort_direction={sort_direction}
            on_sort={handle_sort}
            marked_path={marked_path}
            is_dimmed={(entry) => is_dimmed(entry, props.mode, accept_extensions)}
            on_mark={set_marked}
            on_open={(entry) => {
              if (entry.is_dir) open_path(entry.path, true)
              else if (props.mode === 'file' && is_selectable(entry, 'file', accept_extensions)) select_path(entry.path)
            }}
            message={message}
          />
        </div>
        <footer className="file-browser-dialog-footer">
          <div className="file-browser-dialog-footer-left">
            {listing !== null && <span className="file-browser-dialog-status">{status_text(visible_entries.length, listing.total_count, listing.truncated).join(' · ')}</span>}
            <div className="file-browser-dialog-view-toggle">
              <button type="button" title="Liste" aria-label="Liste" aria-pressed={view === 'list'} onClick={() => handle_view_change('list')}><List aria-hidden="true" size={16} /></button>
              <button type="button" title="Details" aria-label="Details" aria-pressed={view === 'details'} onClick={() => handle_view_change('details')}><Table2 aria-hidden="true" size={16} /></button>
            </div>
          </div>
          <Toolbar actions={[
            { label: 'Abbrechen', icon: 'close', on_click: close_dialog },
            ...(props.mode === 'folder'
              ? [{ label: 'Diesen Ordner wählen', icon: 'folder-open', primary: true, disabled: choose_folder === null, on_click: () => { if (choose_folder !== null) select_path(choose_folder) } }]
              : [{ label: 'Öffnen', icon: 'check', primary: true, disabled: listing === null || action === null, on_click: () => {
                if (marked === null || action === null) return
                if (action === 'open') open_path(marked.path, true)
                else select_path(marked.path)
              } }]),
          ]} />
        </footer>
      </section>
    </div>,
    document.body,
  )
}

import { useEffect, useId, useMemo, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { List, Table2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import { ApiError, client_download_url, get_settings, get_workers, list_entries } from '../data/api'
import type { EntryListing, Worker } from '../data/types'
import { use_auth_user } from '../data/auth'
import { denied_message, no_client_message } from '../lib/local_worker'
import type { LocalWorker } from '../lib/local_worker'
import { LocalWorkerError, detect_local_worker, list_local_entries } from '../data/local_worker'
import { Button } from './Button'
import { FileBrowserPathBar } from './FileBrowserPathBar'
import type { FileBrowserPathBarProps } from './FileBrowserPathBar'
import { FileBrowserView } from './FileBrowserView'
import { Icon } from './Icon'
import { Toolbar } from './Toolbar'
import { cache_key, default_title, initial_folder, is_dimmed, is_hidden, list_message, open_action } from '../lib/file_dialog'
import {
  can_go_back,
  can_go_forward,
  filter_entries,
  folder_choice,
  history_back,
  history_forward,
  history_push,
  is_selectable,
  local_parent_path,
  parent_path,
  parse_view,
  server_for_path,
  sort_entries,
  status_text,
  view_storage_key,
  entry_label,
  mapped_drives,
} from '../lib/file_browser'
import type { BrowserEntry, BrowserMode, BrowserSource, BrowserView, FileServer, History, PathSource, SortDirection, SortKey } from '../lib/file_browser'
import type { MappedDrive } from '../lib/path_ref'
import { translate_mapped } from '../lib/path_ref'
import { next_sort } from '../lib/file_browser_view'
import { starts_path_edit } from '../lib/path_bar'
import './FileBrowserDialog.css'

export interface FileBrowserDialogProps {
  open: boolean
  mode: BrowserMode
  initial_path?: string
  accept_extensions?: string[]
  title?: string
  on_select: (path: string, worker?: { worker_id: string; worker_name: string }) => void
  on_close: () => void
}

const empty_history: History = { entries: [], index: -1 }

type LocalProblem = { kind: 'no_client' | 'denied' | 'detection' | 'listing'; detail?: string }

function error_text(error: unknown): string {
  if (error instanceof ApiError || error instanceof LocalWorkerError) return error.detail
  return 'Server nicht erreichbar'
}

function stored_view(): BrowserView {
  try {
    return parse_view(window.localStorage.getItem(view_storage_key))
  } catch {
    return 'list'
  }
}

function same_source(left: BrowserSource | null, right: BrowserSource): boolean {
  if (left === null || left.kind !== right.kind) return false
  return left.kind === 'server' || (right.kind === 'local' && left.worker_id === right.worker_id)
}

function source_key(source: BrowserSource): string {
  return source.kind === 'local' ? 'local:' + source.worker_id : 'server'
}

function listing_cache_key(path: string, source: BrowserSource): string {
  return `${source.kind === 'local' ? `local:${source.worker_id}` : 'server'}:${cache_key(path)}`
}

export function FileBrowserDialog(props: FileBrowserDialogProps) {
  const dialog_ref = useRef<HTMLElement>(null)
  const open_ref = useRef(props.open)
  const session_ref = useRef(0)
  const request_id_ref = useRef(0)
  const request_ref = useRef<AbortController | null>(null)
  const detection_id_ref = useRef(0)
  const detection_ref = useRef<AbortController | null>(null)
  const session_abort_ref = useRef<AbortController | null>(null)
  const history_ref = useRef<History>(empty_history)
  const user_source_action_ref = useRef(false)
  const cache_ref = useRef(new Map<string, EntryListing>())
  const mapped_drives_ref = useRef(new Map<string, MappedDrive[]>())
  const title_id = useId()
  const user = use_auth_user()
  const [servers, set_servers] = useState<FileServer[]>([])
  const [workers, set_workers] = useState<Worker[]>([])
  const [detected_worker, set_detected_worker] = useState<LocalWorker | null>(null)
  const [source, set_source] = useState<BrowserSource | null>(null)
  const [listing, set_listing] = useState<EntryListing | null>(null)
  const [current_path, set_current_path] = useState<string | null>(null)
  const [loading, set_loading] = useState(false)
  const [error, set_error] = useState<string | null>(null)
  const [local_problem, set_local_problem] = useState<LocalProblem | null>(null)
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

  function abort_detection_request() {
    detection_id_ref.current += 1
    detection_ref.current?.abort()
    detection_ref.current = null
  }

  function abort_source_operations() {
    abort_detection_request()
    abort_current_request()
  }

  function is_active_request(request_id: number, session_id: number, signal: AbortSignal): boolean {
    return open_ref.current && session_ref.current === session_id && request_id_ref.current === request_id && !signal.aborted
  }

  function open_path_for_source(path: string, push: boolean, next_source: BrowserSource, preserve_filter = false, source_change = false) {
    if (source_change) {
      abort_detection_request()
      set_history_value(empty_history)
    }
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

    set_source(next_source)
    set_current_path(path)
    set_loading(true)
    set_error(null)
    set_local_problem(null)
    set_listing(null)
    set_marked(null)

    const request = next_source.kind === 'local'
      ? list_local_entries(next_source.worker_id, path, true, controller.signal)
      : list_entries(path, true, controller.signal)
    void request
      .then((result) => {
        if (!is_active_request(request_id, session_id, controller.signal)) return
        set_listing(result)
        set_current_path(result.path)
        if (path === '' && next_source.kind === 'local') {
          mapped_drives_ref.current.set(source_key(next_source), mapped_drives(result.entries))
        }
        cache_ref.current.set(listing_cache_key(result.path, next_source), result)
        if (push) set_history_value(history_push(history_ref.current, result.path))
        set_error(null)
        set_local_problem(null)
        set_loading(false)
        if (!preserve_filter) set_filter('')
        set_marked(null)
      })
      .catch((request_error: unknown) => {
        if (!is_active_request(request_id, session_id, controller.signal)) return
        set_listing(null)
        set_current_path(path)
        set_error(error_text(request_error))
        if (next_source.kind === 'local') set_local_problem({ kind: 'listing', detail: error_text(request_error) })
        set_loading(false)
      })
      .finally(() => {
        session_abort?.signal.removeEventListener('abort', abort_with_session)
        if (request_ref.current === controller) request_ref.current = null
      })
  }

  function open_path(path: string, push: boolean, preserve_filter = false) {
    if (source !== null) open_path_for_source(path, push, source, preserve_filter)
  }

  function start_local_detection(interactive: boolean, open_path_after_detection = '') {
    abort_source_operations()
    const detection_id = detection_id_ref.current + 1
    detection_id_ref.current = detection_id
    const session_id = session_ref.current
    const controller = new AbortController()
    detection_ref.current = controller
    const session_abort = session_abort_ref.current
    const abort_with_session = () => controller.abort()
    if (session_abort?.signal.aborted) controller.abort()
    else session_abort?.signal.addEventListener('abort', abort_with_session, { once: true })

    set_source(null)
    set_listing(null)
    set_current_path(null)
    set_history_value(empty_history)
    set_loading(true)
    set_error(null)
    set_local_problem(null)
    set_marked(null)

    const is_current_detection = () => open_ref.current
      && session_ref.current === session_id
      && detection_id_ref.current === detection_id
      && detection_ref.current === controller
      && !controller.signal.aborted

    void detect_local_worker({ interactive, signal: controller.signal })
      .then((result) => {
        if (!is_current_detection()) return
        if (result.state === 'found') {
          set_detected_worker(result.worker)
          const next_source: BrowserSource = {
            kind: 'local',
            worker_id: result.worker.worker_id,
            worker_name: result.worker.worker_name,
          }
          detection_ref.current = null
          open_path_for_source(open_path_after_detection, true, next_source, false, true)
          return
        }
        set_loading(false)
        set_current_path(null)
        set_local_problem({ kind: result.state === 'denied' ? 'denied' : 'no_client' })
      })
      .catch((detection_error: unknown) => {
        if (!is_current_detection()) return
        set_loading(false)
        set_local_problem({ kind: 'detection', detail: error_text(detection_error) })
      })
      .finally(() => {
        session_abort?.signal.removeEventListener('abort', abort_with_session)
        if (detection_ref.current === controller) detection_ref.current = null
      })
  }

  useEffect(() => {
    if (!props.open) return
    const session_id = session_ref.current + 1
    session_ref.current = session_id
    const session_abort = new AbortController()
    session_abort_ref.current = session_abort
    cache_ref.current.clear()
    mapped_drives_ref.current.clear()
    set_servers([])
    set_workers([])
    set_detected_worker(null)
    set_source(null)
    user_source_action_ref.current = false
    set_listing(null)
    set_current_path(null)
    set_loading(true)
    set_error(null)
    set_local_problem(null)
    set_history_value(empty_history)
    set_filter('')
    set_marked(null)
    set_editing(false)
    set_sort_key('name')
    set_sort_direction('asc')
    set_view(stored_view())

    const detection_id = detection_id_ref.current + 1
    detection_id_ref.current = detection_id
    const detection_controller = new AbortController()
    detection_ref.current = detection_controller
    const abort_detection_with_session = () => detection_controller.abort()
    session_abort.signal.addEventListener('abort', abort_detection_with_session, { once: true })
    void detect_local_worker({ interactive: false, signal: detection_controller.signal })
      .then((result) => {
        if (open_ref.current && session_ref.current === session_id && detection_id_ref.current === detection_id
          && detection_ref.current === detection_controller && !detection_controller.signal.aborted && result.state === 'found') {
          set_detected_worker(result.worker)
        }
      })
      .catch(() => {})
      .finally(() => {
        session_abort.signal.removeEventListener('abort', abort_detection_with_session)
        if (detection_ref.current === detection_controller) detection_ref.current = null
      })

    void get_settings()
      .then((settings) => {
        if (!open_ref.current || session_ref.current !== session_id || session_abort.signal.aborted) return
        const configured_servers = settings.folder_dialog.servers
        set_servers(configured_servers)
        const start_path = initial_folder(props.initial_path, configured_servers)
        if (start_path === null) {
          if (!user_source_action_ref.current) set_loading(false)
        } else if (!user_source_action_ref.current) open_path_for_source(start_path, true, { kind: 'server' }, false, true)
      })
      .catch((settings_error: unknown) => {
        if (!open_ref.current || session_ref.current !== session_id || session_abort.signal.aborted) return
        if (user_source_action_ref.current) return
        set_servers([])
        set_error(error_text(settings_error))
        set_loading(false)
      })

    return () => {
      if (session_ref.current !== session_id) return
      session_ref.current += 1
      session_abort.abort()
      abort_source_operations()
      if (session_abort_ref.current === session_abort) session_abort_ref.current = null
    }
  }, [props.open])

  useEffect(() => {
    if (!props.open || user?.role !== 'admin') {
      set_workers([])
      return
    }
    const session_id = session_ref.current
    let active = true
    void get_workers()
      .then((result) => {
        if (active && open_ref.current && session_ref.current === session_id) set_workers(result)
      })
      .catch(() => {
        if (active && open_ref.current && session_ref.current === session_id) set_workers([])
      })
    return () => { active = false }
  }, [props.open, user?.role])

  useEffect(() => {
    if (props.open) dialog_ref.current?.focus()
  }, [props.open])

  const selectable_entries = useMemo(
    () => (listing?.entries ?? []).filter(entry => !is_hidden(entry, props.mode, accept_extensions)),
    [listing, props.mode, accept_extensions],
  )
  const visible_entries = useMemo(() => {
    const filtered = filter_entries(selectable_entries, filter)
    return sort_entries(filtered, sort_key, sort_direction)
  }, [selectable_entries, filter, sort_key, sort_direction])
  const message = list_message({
    loading,
    error: local_problem === null ? error : null,
    has_listing: listing !== null,
    server_count: servers.length,
    entry_count: listing?.entries.length ?? 0,
    shown_count: visible_entries.length,
  })
  const display_entries = source?.kind === 'local' && current_path === ''
    ? visible_entries.map(entry => ({ ...entry, name: entry_label(entry) }))
    : visible_entries
  const marked_path = marked?.path ?? null
  const action = open_action(marked, accept_extensions)
  const choose_folder = listing === null || (source?.kind === 'local' && listing.path === '' && marked === null)
    ? null
    : folder_choice(listing.path, marked)
  const active_server = source?.kind !== 'server' || current_path === null ? null : server_for_path(current_path, servers)
  const visible_workers = workers
    .filter((worker) => worker.id !== 'server-worker' && worker.online && worker.approved && worker.id !== detected_worker?.worker_id)
    .sort((left, right) => left.name.localeCompare(right.name, undefined, { sensitivity: 'base' }))

  function close_dialog() {
    session_ref.current += 1
    session_abort_ref.current?.abort()
    session_abort_ref.current = null
    abort_source_operations()
    props.on_close()
  }

  function select_path(path: string, selected_source = source) {
    if (selected_source?.kind === 'local') {
      const unc_path = translate_mapped(path, mapped_drives_ref.current.get(source_key(selected_source)) ?? [])
      if (unc_path !== null) props.on_select(unc_path)
      else props.on_select(path, { worker_id: selected_source.worker_id, worker_name: selected_source.worker_name })
    } else {
      props.on_select(path)
    }
    close_dialog()
  }

  function load_listing(path: string, signal: AbortSignal, listing_source: BrowserSource): Promise<{ entries: BrowserEntry[] }> {
    if (signal.aborted) return Promise.reject(new DOMException('Aborted', 'AbortError'))
    const key = listing_cache_key(path, listing_source)
    const cached = cache_ref.current.get(key)
    if (cached !== undefined) return Promise.resolve(cached)
    const session_id = session_ref.current
    const session_abort = session_abort_ref.current
    const controller = new AbortController()
    const abort_from_caller = () => controller.abort()
    const abort_from_session = () => controller.abort()
    signal.addEventListener('abort', abort_from_caller, { once: true })
    session_abort?.signal.addEventListener('abort', abort_from_session, { once: true })
    const request = listing_source.kind === 'local'
      ? list_local_entries(listing_source.worker_id, path, true, controller.signal)
      : list_entries(path, true, controller.signal)
    return request
      .then((result) => {
        if (!controller.signal.aborted && open_ref.current && session_ref.current === session_id) {
          cache_ref.current.set(listing_cache_key(result.path, listing_source), result)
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

  function handle_path_navigation(path: string, path_source: PathSource) {
    user_source_action_ref.current = true
    if (path_source === 'server') {
      const next_source: BrowserSource = { kind: 'server' }
      open_path_for_source(path, true, next_source, false, !same_source(source, next_source))
      return
    }
    const local_worker = source?.kind === 'local' ? source : detected_worker === null ? null : {
      kind: 'local' as const,
      worker_id: detected_worker.worker_id,
      worker_name: detected_worker.worker_name,
    }
    if (local_worker === null) {
      start_local_detection(true, path)
      return
    }
    open_path_for_source(path, true, local_worker, false, !same_source(source, local_worker))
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
    source,
    detected_worker: detected_worker === null ? null : { worker_id: detected_worker.worker_id, worker_name: detected_worker.worker_name },
    accept_extensions,
    editing,
    on_editing_change: set_editing,
    load_listing,
    on_navigate: handle_path_navigation,
    on_choose_file: (path, selected_source) => select_path(path, selected_source),
  }

  const local_problem_text = local_problem?.kind === 'no_client'
    ? no_client_message
    : local_problem?.kind === 'denied'
      ? denied_message
      : local_problem?.detail ?? null
  const retry_detection = local_problem?.kind === 'no_client'
    || local_problem?.kind === 'denied'
    || local_problem?.kind === 'detection'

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
          <Button label="Schließen" icon="close" icon_only size="md" on_click={close_dialog} />
        </header>
        <div className="file-browser-dialog-controls">
          <div className="file-browser-dialog-navigation">
            <Button label="Zurück" icon="arrow-left" icon_only size="md" disabled={!can_go_back(history)} on_click={() => {
              const next = history_back(history_ref.current)
              set_history_value(next)
              const path = next.entries[next.index]
              if (path !== undefined) open_path(path, false)
            }} />
            <span className="file-browser-dialog-forward">
              <Button label="Vor" icon="arrow-left" icon_only size="md" disabled={!can_go_forward(history)} on_click={() => {
                const next = history_forward(history_ref.current)
                set_history_value(next)
                const path = next.entries[next.index]
                if (path !== undefined) open_path(path, false)
              }} />
            </span>
            <span className="file-browser-dialog-up">
              <Button label="Nach oben" icon="arrow-left" icon_only size="md" disabled={current_path === null || (listing?.parent ?? (source?.kind === 'local' ? local_parent_path(current_path) : parent_path(current_path))) === null} on_click={() => {
                if (current_path === null) return
                const parent = listing?.parent ?? (source?.kind === 'local' ? local_parent_path(current_path) : parent_path(current_path))
                if (parent !== null) open_path(parent, true)
              }} />
            </span>
            <span className="file-browser-dialog-refresh">
              <Button label="Aktualisieren" icon="reprocess" icon_only size="md" disabled={current_path === null} on_click={() => {
                if (current_path === null || source === null) return
                cache_ref.current.delete(listing_cache_key(current_path, source))
                open_path(current_path, false, true)
              }} />
            </span>
          </div>
          <FileBrowserPathBar {...path_bar_props} />
          <label className="file-browser-dialog-filter">
            <span>Filter</span>
            <input aria-label="Filter" placeholder="Filtern" value={filter} onChange={(event) => { set_filter(event.currentTarget.value); set_marked(null) }} />
          </label>
        </div>
        <div className="file-browser-dialog-content">
          <aside className="file-browser-dialog-sidebar">
            <h3>Dieser Rechner</h3>
            <button
              type="button"
              title={detected_worker?.worker_name ?? 'Dieser Rechner'}
              aria-pressed={source?.kind === 'local' && source.worker_id === detected_worker?.worker_id}
              className={`file-browser-source${source?.kind === 'local' && source.worker_id === detected_worker?.worker_id ? ' active' : ''}`}
              onClick={() => {
                user_source_action_ref.current = true
                if (detected_worker !== null) {
                  const local_source: BrowserSource = {
                    kind: 'local', worker_id: detected_worker.worker_id, worker_name: detected_worker.worker_name,
                  }
                  open_path_for_source('', true, local_source, false, true)
                } else start_local_detection(true)
              }}
            ><Icon name="server" size="md" /><span>{detected_worker?.worker_name ?? 'Dieser Rechner'}</span></button>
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
                className={`file-browser-source${active_server === server ? ' active' : ''}`}
                onClick={() => {
                  user_source_action_ref.current = true
                  open_path_for_source(`\\\\${server.address}`, true, { kind: 'server' }, false, true)
                }}
              ><Icon name="server" size="md" /><span>{server.name}</span></button>
            ))}
            {user?.role === 'admin' && visible_workers.length > 0 && <>
              <h3>Worker</h3>
              {visible_workers.map((worker) => (
                <button
                  key={worker.id}
                  type="button"
                  title={worker.name}
                  aria-pressed={source?.kind === 'local' && source.worker_id === worker.id}
                  className={`file-browser-source${source?.kind === 'local' && source.worker_id === worker.id ? ' active' : ''}`}
                  onClick={() => {
                    user_source_action_ref.current = true
                    open_path_for_source('', true, { kind: 'local', worker_id: worker.id, worker_name: worker.name }, false, true)
                  }}
                ><Icon name="server" size="md" /><span>{worker.name}</span></button>
              ))}
            </>}
          </aside>
          {local_problem !== null ? (
            <div className="file-browser-view">
              <div className="file-browser-dialog-local-message" role="status">
                <p>{local_problem_text}</p>
                {local_problem.kind === 'no_client' && <a href={client_download_url}>Client herunterladen</a>}
                <Button label="Erneut versuchen" on_click={() => {
                  if (retry_detection) start_local_detection(true)
                  else if (source?.kind === 'local' && current_path !== null) open_path_for_source(current_path, false, source, true)
                }} />
              </div>
            </div>
          ) : (
            <FileBrowserView
              entries={display_entries}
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
          )}
        </div>
        <footer className="file-browser-dialog-footer">
          <div className="file-browser-dialog-footer-left">
            {listing !== null && <span className="file-browser-dialog-status">{status_text(visible_entries.length, selectable_entries.length, listing.truncated).join(' · ')}</span>}
            <div className="file-browser-dialog-view-toggle">
              <button className="file-browser-view-option" type="button" title="Liste" aria-label="Liste" aria-pressed={view === 'list'} onClick={() => handle_view_change('list')}><List className="icon icon-md" aria-hidden /></button>
              <button className="file-browser-view-option" type="button" title="Details" aria-label="Details" aria-pressed={view === 'details'} onClick={() => handle_view_change('details')}><Table2 className="icon icon-md" aria-hidden /></button>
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

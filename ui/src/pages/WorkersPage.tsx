import { useCallback, useEffect, useMemo, useState, type MouseEvent } from 'react'
import { AvailabilityEditor } from '../components/AvailabilityEditor'
import { DataTable, type Column } from '../components/DataTable'
import { ConfirmDialog } from '../components/ConfirmDialog'
import { FormField, FormSection } from '../components/FormField'
import { Button } from '../components/Button'
import { PageHeader } from '../components/PageHeader'
import { SkillListField } from '../components/SkillListField'
import { SlidePanel } from '../components/SlidePanel'
import { StatusBadge } from '../components/StatusBadge'
import { StatusTabs } from '../components/StatusTabs'
import { notify, not_available } from '../components/Toast'
import { approve_worker, client_download_url, delete_worker, get_client_info, get_module_types, get_worker_path_mappings, get_workers, start_worker, stop_drain_worker, stop_now_worker, update_worker, update_worker_availability, update_worker_path_mappings } from '../data/api'
import { use_auth_user } from '../data/auth'
import type { AvailabilityConfig, FieldSpec, PathMapping, Worker, WorkerInput } from '../data/types'
import type { WorkerDisplayStatus } from '../lib/worker_actions'
import { use_data } from '../data/use_data'
import { use_server_connected } from '../data/use_connection'
import { format_datetime, format_relative } from '../lib/format'
import { can_delete, can_start, can_stop_drain, can_stop_now, worker_action_message, worker_display_order, worker_display_status, worker_status_title, worker_stop_confirm_text, worker_toggle_action } from '../lib/worker_actions'
import { shown_skills } from '../lib/skills'
import { worker_form_changed } from '../lib/worker_form_changes'
import { clean_path_mappings, path_mappings_changed, platform_label, remove_path_mapping, update_path_mapping, uses_path_mappings } from '../lib/worker_path_mappings'
import { worker_display_meta } from '../theme/status'
import './WorkersPage.css'

const name_field: FieldSpec = { key: 'name', label: 'Name', type: 'text' }
const status_tiles: WorkerDisplayStatus[] = ['ready', 'unavailable', 'draining', 'stopped', 'offline', 'pending_approval']
const skills_help = 'Weiter oben = höhere Priorität. Nicht in der Liste = übernimmt diesen Modultyp nicht.'
type WorkerAction = 'start' | 'stop_drain' | 'stop_now' | 'approve'

const worker_message_action = { start: 'start', stop_drain: 'pause', stop_now: 'stop' } as const

function stop_row_button_event(event: MouseEvent<HTMLDivElement>) {
  if (event.target instanceof Element && event.target.closest('button')) event.stopPropagation()
}

const action_allowed: Record<WorkerAction, (worker: Worker) => boolean> = {
  start: can_start,
  stop_drain: can_stop_drain,
  stop_now: can_stop_now,
  approve: worker => !worker.approved,
}

async function perform_action(action: WorkerAction, id: string): Promise<Worker> {
  if (action === 'start') return start_worker(id)
  if (action === 'stop_drain') return stop_drain_worker(id)
  if (action === 'stop_now') return stop_now_worker(id)
  return approve_worker(id)
}

export function WorkersPage() {
  const connected = use_server_connected()
  const is_admin = use_auth_user()?.role === 'admin'
  const { data, reload } = use_data(() => Promise.all([get_workers(), get_module_types()]), [], { live: ['workers', 'jobs', 'module_types'] })
  const { data: client_info, error: client_info_error } = use_data(get_client_info)
  const [selected, set_selected] = useState<string[]>([])
  const [editing_worker, set_editing_worker] = useState<Worker | null>(null)
  const [form, set_form] = useState<WorkerInput | null>(null)
  const [availability_config, set_availability_config] = useState<AvailabilityConfig | null>(null)
  const [path_mappings, set_path_mappings] = useState<PathMapping[] | null>(null)
  const [initial_path_mappings, set_initial_path_mappings] = useState<PathMapping[] | null>(null)
  const [path_mappings_loading, set_path_mappings_loading] = useState(false)
  const [path_mappings_error, set_path_mappings_error] = useState<string | null>(null)
  const [saving, set_saving] = useState(false)
  const [acting, set_acting] = useState(false)
  const [busy_ids, set_busy_ids] = useState<string[]>([])
  const [panel_read_only, set_panel_read_only] = useState(false)
  const [removal_workers, set_removal_workers] = useState<Worker[] | null>(null)
  const [removing, set_removing] = useState(false)
  const [stop_confirmation, set_stop_confirmation] = useState<{ workers: Worker[]; running_jobs: number; single_worker: boolean } | null>(null)
  const workers = data?.[0]
  const module_types = data?.[1] ?? []
  const selected_workers = workers?.filter(worker => selected.includes(worker.id)) ?? []
  const read_only_panel = panel_read_only || !is_admin

  useEffect(() => {
    if (!editing_worker || !is_admin) return
    let active = true
    set_path_mappings_loading(true)
    void get_worker_path_mappings(editing_worker.id)
      .then(result => {
        if (!active) return
        set_path_mappings(result.mappings)
        set_initial_path_mappings(result.mappings.map(mapping => ({ ...mapping })))
        set_path_mappings_error(null)
      })
      .catch(error => {
        if (active) set_path_mappings_error(error instanceof Error ? error.message : String(error))
      })
      .finally(() => {
        if (active) set_path_mappings_loading(false)
      })
    return () => { active = false }
  }, [editing_worker?.id, is_admin])

  const edit = useCallback((worker: Worker) => {
    set_editing_worker(worker)
    set_panel_read_only(!is_admin)
    set_form({ name: worker.name, skills: shown_skills(worker.skills, worker.capabilities) })
    set_availability_config(worker.availability_config)
    set_path_mappings(null)
    set_initial_path_mappings(null)
    set_path_mappings_loading(is_admin)
    set_path_mappings_error(null)
  }, [is_admin])

  const save = async () => {
    if (!is_admin || panel_read_only || !editing_worker || !form || !availability_config || saving || !form.name.trim() || path_mappings_loading || !initial_path_mappings || !path_mappings) return
    set_saving(true)
    try {
      await update_worker(editing_worker.id, form)
      if (JSON.stringify(availability_config) !== JSON.stringify(editing_worker.availability_config)) {
        await update_worker_availability(editing_worker.id, availability_config)
      }
      const cleaned_path_mappings = clean_path_mappings(path_mappings)
      if (path_mappings_changed(initial_path_mappings, cleaned_path_mappings)) {
        try {
          await update_worker_path_mappings(editing_worker.id, cleaned_path_mappings)
        } catch (error) {
          set_path_mappings_error(error instanceof Error ? error.message : String(error))
          return
        }
      }
      notify('Gespeichert')
      set_editing_worker(null)
      set_form(null)
      set_availability_config(null)
      reload()
    } catch {
      // The request already displays the error.
    } finally {
      set_saving(false)
    }
  }

  const run_worker_action = async (worker: Worker, action: WorkerAction, confirmed = false) => {
    if (!is_admin || !action_allowed[action](worker) || busy_ids.includes(worker.id)) return
    if (action === 'stop_now' && !confirmed && worker.running_jobs > 0) {
      set_stop_confirmation({ workers: [worker], running_jobs: worker.running_jobs, single_worker: true })
      return
    }
    set_busy_ids(ids => [...ids, worker.id])
    try {
      await perform_action(action, worker.id)
      if (action === 'approve') notify('Worker zugelassen')
      else notify(worker_action_message(worker_message_action[action], 1))
    } catch {
      // The request already displays the error.
    } finally {
      set_busy_ids(ids => ids.filter(id => id !== worker.id))
      reload()
    }
  }

  const run_selected_action = async (action: WorkerAction, targets = selected_workers, confirmed = false) => {
    if (!is_admin || acting) return
    const eligible = targets.filter(worker => action_allowed[action](worker) && !busy_ids.includes(worker.id))
    if (!eligible.length) return
    if (action === 'stop_now' && !confirmed) {
      const running_jobs = eligible.reduce((sum, worker) => sum + worker.running_jobs, 0)
      if (running_jobs > 0) {
        set_stop_confirmation({ workers: eligible, running_jobs, single_worker: false })
        return
      }
    }
    set_acting(true)
    let completed = 0
    try {
      for (const worker of eligible) {
        try {
          await perform_action(action, worker.id)
          completed += 1
        } catch {
          // Continue so every eligible worker is attempted.
        }
      }
    } finally {
      set_acting(false)
      reload()
    }
    if (completed) {
      if (action === 'approve') notify(completed === 1 ? 'Worker zugelassen' : `${completed} Worker zugelassen`)
      else notify(worker_action_message(worker_message_action[action], completed))
    }
  }

  const confirm_stop_now = () => {
    const confirmation = stop_confirmation
    if (!confirmation) return
    set_stop_confirmation(null)
    if (confirmation.single_worker) {
      const [worker] = confirmation.workers
      if (worker) void run_worker_action(worker, 'stop_now', true)
      return
    }
    void run_selected_action('stop_now', confirmation.workers, true)
  }

  const open_removal = () => {
    const eligible = selected_workers.filter(can_delete)
    if (eligible.length) set_removal_workers(eligible)
  }

  const close_removal = () => {
    if (!removing) set_removal_workers(null)
  }

  const confirm_removal = async () => {
    if (!is_admin || !removal_workers || removing) return
    set_removing(true)
    let completed = 0
    try {
      for (const selected_worker of removal_workers) {
        const current_worker = workers?.find(worker => worker.id === selected_worker.id)
        if (!current_worker || !can_delete(current_worker)) continue
        try {
          await delete_worker(current_worker.id)
          completed += 1
        } catch {
          // Continue so every currently eligible worker is attempted.
        }
      }
    } finally {
      set_removing(false)
      set_removal_workers(null)
      reload()
    }
    if (completed === 1) notify('Worker entfernt')
    else if (completed > 1) notify(`${completed} Worker entfernt`)
  }

  const close_panel = () => {
    set_editing_worker(null)
    set_form(null)
    set_availability_config(null)
    set_path_mappings(null)
    set_initial_path_mappings(null)
    set_path_mappings_loading(false)
    set_path_mappings_error(null)
    set_panel_read_only(false)
  }

  const columns = useMemo<Column<Worker>[]>(() => [
    { key: 'name', label: 'Name', render: row => (
      <button type="button" className="list-name" onClick={event => { event.stopPropagation(); edit(row) }}
        onDoubleClick={event => event.stopPropagation()}>{row.name}</button>
    ) },
    { key: 'status', label: 'Status', render: row => {
      const toggle_action = worker_toggle_action(row)
      const pause = toggle_action === 'pause'
      return <div className="worker-list-status">
        <span title={worker_status_title(row, connected)}><StatusBadge meta={worker_display_meta[worker_display_status(row, connected)]} /></span>
        {is_admin && <div className="toolbar" onClick={stop_row_button_event} onDoubleClick={stop_row_button_event}>
          <Button label={pause ? 'Keine neuen Jobs' : 'Starten'} icon={pause ? 'jobs-drain' : 'play'} icon_only size="sm"
            disabled={!(pause ? can_stop_drain(row) : can_start(row)) || busy_ids.includes(row.id)} on_click={() => { void run_worker_action(row, pause ? 'stop_drain' : 'start') }} />
          <Button label="Jobs abbrechen" icon="jobs-cancel-red" icon_only size="sm" variant="danger"
            disabled={!can_stop_now(row) || busy_ids.includes(row.id)} on_click={() => { void run_worker_action(row, 'stop_now') }} />
        </div>}
      </div>
    }, sort_value: row => worker_display_order.indexOf(worker_display_status(row, connected)) },
    { key: 'skills', label: 'Fähigkeiten', render: row => { const skills = shown_skills(row.skills, row.capabilities); return skills.length ? skills.map(id => <span key={id} className="chip">{module_types.find(module => module.id === id)?.name || id}</span>) : <span className="dim">–</span> }, sort_value: row => shown_skills(row.skills, row.capabilities).map(id => module_types.find(module => module.id === id)?.name || id).join(', ') },
    { key: 'running_jobs', label: 'Jobs', render: row => row.running_jobs, sort_value: row => row.running_jobs, align: 'right' },
    { key: 'client_version', label: 'Client-Version' },
    { key: 'last_seen', label: 'Zuletzt gesehen', render: row => <span title={format_datetime(row.last_seen)}>{format_relative(row.last_seen)}</span>, sort_value: row => row.last_seen },
  ], [busy_ids, connected, edit, is_admin, module_types])

  const status_items = status_tiles.map(status => ({
    id: status,
    ...worker_display_meta[status],
    count: workers?.filter(worker => worker_display_status(worker, connected) === status).length ?? 0,
  }))
  const none = selected_workers.length === 0
  const has_worker_form_changes = Boolean(form && editing_worker && availability_config && initial_path_mappings && path_mappings
    && worker_form_changed({ ...form, availability_config }, editing_worker, initial_path_mappings, path_mappings))
  const client_unavailable_title = client_info?.detail || (client_info_error ? 'Clientinformationen nicht verfügbar' : 'Clientinformationen werden geladen')
  const selected_toggle_action: 'start' | 'stop_drain' = selected_workers.length === 0 || selected_workers.some(can_start) ? 'start' : 'stop_drain'

  return (
    <>
      <PageHeader title="Worker" actions={is_admin ? [
        { label: selected_toggle_action === 'start' ? 'Starten' : 'Keine neuen Jobs', icon: selected_toggle_action === 'start' ? 'play' : 'jobs-drain', disabled: acting || !selected_workers.some(action_allowed[selected_toggle_action]), on_click: () => { void run_selected_action(selected_toggle_action) } },
        { label: 'Jobs abbrechen', icon: 'jobs-cancel-red', disabled: acting || !selected_workers.some(can_stop_now), on_click: () => { void run_selected_action('stop_now') } },
        { label: 'Bearbeiten', icon: 'pencil', disabled: selected_workers.length !== 1 || !workers, on_click: () => { const worker = selected_workers[0]; if (worker) edit(worker) } },
        { label: 'Version ausrollen', icon: 'rocket', disabled: none, on_click: not_available },
        { label: 'Zulassen', icon: 'check', disabled: acting || !selected_workers.some(worker => !worker.approved), on_click: () => { void run_selected_action('approve') } },
        { label: 'Entfernen', icon: 'trash', disabled: !selected_workers.some(can_delete), on_click: open_removal },
      ] : []}>
        <Button label="Client herunterladen" icon="download" href={client_download_url} download
          disabled={!client_info?.available} title={client_info?.available ? undefined : client_unavailable_title} />
      </PageHeader>
      <div className="page-content">
        {!workers ? <div className="loading">Lade</div> : (
          <>
            <StatusTabs items={status_items} />
            <DataTable columns={columns} rows={workers} row_key={row => row.id} selected={selected} on_selection_change={set_selected} on_row_open={edit} />
          </>
        )}
      </div>
      <SlidePanel open={editing_worker !== null && form !== null} title={editing_worker?.name ?? ''} icon="server" on_close={close_panel}
        actions={[
          { label: read_only_panel ? 'Schließen' : 'Abbrechen', icon: 'close', on_click: close_panel, disabled: saving },
          ...(!read_only_panel && is_admin ? [{ label: 'Speichern', icon: 'save', primary: true, on_click: save, disabled: !form?.name.trim() || !editing_worker || !form || saving || path_mappings_loading || !initial_path_mappings || !has_worker_form_changes }] : []),
        ]}>
        {editing_worker && form && (
          <FormSection title="Allgemein">
            {read_only_panel
              ? <div className="form-field"><div className="form-field-label">Name</div><div>{editing_worker.name}</div></div>
              : <FormField spec={name_field} value={form.name} disabled={saving} on_change={value => set_form(current => current ? { ...current, name: String(value) } : current)} />}
          </FormSection>
        )}
        {editing_worker && form && (
          <FormSection title="Fähigkeiten">
            {read_only_panel ? (
              <div className="form-field">
                <div className="form-field-label">Fähigkeiten</div>
                <div>{form.skills.length ? form.skills.map(id => <span key={id} className="chip">{module_types.find(module => module.id === id)?.name || id}</span>) : <span className="dim">–</span>}</div>
              </div>
            ) : (
              <>
                <div className="form-field-help">{skills_help}</div>
                <SkillListField value={form.skills} capabilities={editing_worker.capabilities} modules={module_types} disabled={saving} on_change={skills => set_form(current => current ? { ...current, skills } : current)} />
              </>
            )}
          </FormSection>
        )}
        {editing_worker && availability_config && (
          <FormSection title="Verfügbarkeit">
            {editing_worker.id === 'server-worker'
              ? <p>Der Server-Worker ist immer verfügbar.</p>
              : <AvailabilityEditor value={availability_config} on_change={set_availability_config} disabled={saving} read_only={read_only_panel} />}
          </FormSection>
        )}
        {editing_worker && is_admin && (
          <FormSection title="Pfadzuordnung">
            <div className="form-field">
              <div className="form-field-label">Plattform</div>
              <div>{platform_label(editing_worker.platform)}</div>
            </div>
            {uses_path_mappings(editing_worker.platform) ? (
              path_mappings_loading ? <p>Wird geladen …</p> : path_mappings === null
                ? path_mappings_error && <p className="form-field-error">{path_mappings_error}</p>
                : <>
                    {path_mappings.map((mapping, index) => (
                      <div className="form-field" key={index}>
                        <div className="form-field-row">
                          <label className="form-field-control">
                            <span className="form-field-label">Freigabe</span>
                            <input className="input" value={mapping.share} placeholder={'\\\\server\\freigabe'} disabled={saving} onChange={event => {
                              set_path_mappings(rows => rows === null ? rows : update_path_mapping(rows, index, 'share', event.target.value))
                              set_path_mappings_error(null)
                            }} />
                          </label>
                          <label className="form-field-control">
                            <span className="form-field-label">Pfad auf dem Worker</span>
                            <input className="input" value={mapping.local} placeholder="/mnt/freigabe" disabled={saving} onChange={event => {
                              set_path_mappings(rows => rows === null ? rows : update_path_mapping(rows, index, 'local', event.target.value))
                              set_path_mappings_error(null)
                            }} />
                          </label>
                          <Button label="Zuordnung entfernen" icon="trash" icon_only size="sm" variant="danger" disabled={saving} on_click={() => {
                            set_path_mappings(rows => rows === null ? rows : remove_path_mapping(rows, index))
                            set_path_mappings_error(null)
                          }} />
                        </div>
                      </div>
                    ))}
                    {path_mappings_error && <p className="form-field-error">{path_mappings_error}</p>}
                    <Button label="Zuordnung hinzufügen" icon="plus" disabled={saving} on_click={() => {
                      set_path_mappings(rows => [...(rows ?? []), { share: '', local: '' }])
                      set_path_mappings_error(null)
                    }} />
                  </>
            ) : <p>Windows-Worker erreichen Freigaben direkt</p>}
          </FormSection>
        )}
      </SlidePanel>
      <ConfirmDialog
        open={stop_confirmation !== null}
        title="Jobs abbrechen?"
        text={worker_stop_confirm_text(stop_confirmation?.running_jobs ?? 0)}
        confirm_label="Jobs abbrechen"
        cancel_label="Zurück"
        danger
        busy={acting || Boolean(stop_confirmation?.workers.some(worker => busy_ids.includes(worker.id)))}
        on_confirm={confirm_stop_now}
        on_cancel={() => set_stop_confirmation(null)}
      />
      <SlidePanel open={removal_workers !== null} title="Worker entfernen" icon="trash" on_close={close_removal}
        actions={[
          { label: 'Abbrechen', icon: 'close', on_click: close_removal, disabled: removing },
          { label: 'Entfernen', icon: 'trash', danger: true, on_click: confirm_removal, disabled: removing || !removal_workers?.length },
        ]}>
        {removal_workers?.length === 1
          ? <p>{removal_workers[0].name} wird entfernt. Meldet sich der Rechner erneut an, erscheint er als neuer Worker.</p>
          : <p>{removal_workers?.length ?? 0} Worker werden entfernt. Meldet sich ein Rechner erneut an, erscheint er als neuer Worker.</p>}
      </SlidePanel>
    </>
  )
}

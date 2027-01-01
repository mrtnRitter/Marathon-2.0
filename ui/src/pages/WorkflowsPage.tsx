import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { DataTable, type Column } from '../components/DataTable'
import { EditLockNotice } from '../components/EditLockNotice'
import { ConfirmDialog } from '../components/ConfirmDialog'
import { FormField } from '../components/FormField'
import { AutoTextarea } from '../components/AutoTextarea'
import { Button } from '../components/Button'
import { PageHeader } from '../components/PageHeader'
import { SlidePanel } from '../components/SlidePanel'
import { ShareDialog } from '../components/ShareDialog'
import { StatusBadge } from '../components/StatusBadge'
import { IssueMark } from '../components/IssueMark'
import { StatusBar } from '../components/StatusBar'
import { StatusTabs } from '../components/StatusTabs'
import { ScheduleFields } from '../features/workflows/ScheduleFields'
import { notify } from '../components/Toast'
import { ApiError, create_workflow, delete_workflow, duplicate_workflow, get_workflows, update_workflow, workflow_name_taken_detail } from '../data/api'
import { use_edit_lock } from '../data/use_edit_lock'
import type { AssetRetention, FieldSpec, Workflow, WorkflowInput } from '../data/types'
import { access_label, has_access, owner_label } from '../lib/access'
import type { EditLockState } from '../lib/edit_lock'
import { schedule_error, schedule_label } from '../lib/schedule'
import { format_datetime } from '../lib/format'
import { name_taken, set_workflows_active, stop_workflows } from '../lib/workflows'
import { use_data } from '../data/use_data'
import { can_pause_workflow, can_start_workflow, can_stop_workflow, open_asset_count, stop_confirm_text, stop_panel_title, workflow_cancel_action_icon, workflow_cancel_action_label, workflow_cancel_back_label, workflow_cancel_confirm_label } from '../lib/workflow_control'
import { matches_workflow_filter, workflow_filter_items, type WorkflowFilter } from '../lib/workflow_filter'
import { workflow_form_changed } from '../lib/workflow_form_changes'
import { workflow_state_meta, asset_statuses } from '../theme/status'
import type { ToolbarAction } from '../components/Toolbar'
import './WorkflowsPage.css'

const total = (workflow: Workflow) => asset_statuses.reduce((sum, status) => sum + workflow.asset_counts[status], 0)
const can_run_workflow = (workflow: Workflow) => has_access(workflow.access, 'use')
const can_edit_workflow = (workflow: Workflow) => has_access(workflow.access, 'edit')
const can_manage_workflow = (workflow: Workflow) => has_access(workflow.access, 'owner')

const name_field: FieldSpec = { key: 'name', label: 'Name', type: 'text' }
const default_asset_retention: AssetRetention = { mode: 'default', days: null }
const retention_shortening_detail = 'Die kürzere Asset-Aufbewahrung kann bereits abgeschlossene Einträge endgültig entfernen.'
const valid_asset_retention = (value: AssetRetention) => value.mode !== 'days' || Number.isInteger(value.days) && value.days !== null && value.days >= 1 && value.days <= 36500
const empty_form: WorkflowInput = { name: '', description: '', schedule: null, asset_retention: default_asset_retention }

export function WorkflowsPage() {
  const navigate = useNavigate()
  const [search_params] = useSearchParams()
  const { data, reload } = use_data(get_workflows, [], { live: ['workflows', 'assets', 'jobs', 'presets', 'profiles'] })
  const [selected, set_selected] = useState<string[]>([])
  const [filter, set_filter] = useState<WorkflowFilter>('all')
  const [panel_open, set_panel_open] = useState(false)
  const [editing, set_editing] = useState<Workflow | null>(null)
  const [form, set_form] = useState<WorkflowInput>(empty_form)
  const [saving, set_saving] = useState(false)
  const [server_name_error, set_server_name_error] = useState<string | null>(null)
  const [save_lock_lost, set_save_lock_lost] = useState<EditLockState | null>(null)
  const [retention_confirmation, set_retention_confirmation] = useState<WorkflowInput | null>(null)
  const { state: edit_lock_state, token: edit_lock_token, retry } = use_edit_lock('workflow', editing?.id ?? null, panel_open && editing !== null)
  const lock_state = save_lock_lost ?? edit_lock_state
  const form_enabled = !editing || lock_state.status === 'held'
  const [busy_ids, set_busy_ids] = useState<string[]>([])
  const [toggling, set_toggling] = useState(false)
  const [stop_targets, set_stop_targets] = useState<Workflow[]>([])
  const [stopping, set_stopping] = useState(false)
  const [delete_confirmation, set_delete_confirmation] = useState<{ workflows: Workflow[]; text: string } | null>(null)
  const [deleting, set_deleting] = useState(false)
  const [duplicating, set_duplicating] = useState(false)
  const [sharing_workflow, set_sharing_workflow] = useState<Workflow | null>(null)
  const selection_initialized = useRef(false)
  const save_in_flight = useRef(false)

  useEffect(() => {
    if (!data || selection_initialized.current) return
    selection_initialized.current = true
    const id = search_params.get('selected')
    if (id && data.some(workflow => workflow.id === id)) set_selected([id])
  }, [data, search_params])

  const filtered_workflows = useMemo(() => (data ?? []).filter(workflow => matches_workflow_filter(workflow, filter)), [data, filter])
  const filter_items = useMemo(() => workflow_filter_items(data ?? []), [data])
  const selected_workflows = data?.filter(workflow => selected.includes(workflow.id)) ?? []
  const activate = selected_workflows.length === 0 || selected_workflows.some(can_start_workflow)
  const name_error = data && name_taken(data, form.name, editing?.id ?? null) ? workflow_name_taken_detail : server_name_error
  const edited_workflow = editing ? data?.find(workflow => workflow.id === editing.id) ?? null : null
  const retention_changed = Boolean(edited_workflow && (form.asset_retention.mode !== (edited_workflow.asset_retention ?? default_asset_retention).mode || form.asset_retention.days !== (edited_workflow.asset_retention ?? default_asset_retention).days))
  const editing_has_changes = Boolean(edited_workflow && (retention_changed || typeof workflow_form_changed === 'function' && workflow_form_changed(form, edited_workflow)))

  const open = () => selected[0] && navigate(`/workflows/${selected[0]}/modules`)
  const close_panel = () => { set_panel_open(false); set_save_lock_lost(null); set_retention_confirmation(null) }
  useEffect(() => {
    if (!panel_open || !editing || !data) return
    const current = data.find(workflow => workflow.id === editing.id)
    if (!current || !can_edit_workflow(current)) {
      set_panel_open(false)
      set_editing(null)
    }
  }, [data, editing, panel_open])
  const open_new = () => {
    set_save_lock_lost(null)
    set_server_name_error(null)
    set_retention_confirmation(null)
    set_editing(null)
    set_form({ ...empty_form })
    set_panel_open(true)
  }
  const open_properties = (workflow: Workflow) => {
    if (!can_edit_workflow(workflow)) return
    set_save_lock_lost(null)
    set_server_name_error(null)
    set_retention_confirmation(null)
    set_editing(workflow)
    set_form({ name: workflow.name, description: workflow.description, schedule: workflow.schedule ? { every: workflow.schedule.every, unit: workflow.schedule.unit, start: workflow.schedule.start } : null, asset_retention: { ...(workflow.asset_retention ?? default_asset_retention) } })
    set_panel_open(true)
  }

  const save_draft = async (draft: WorkflowInput, confirm_shortening = false) => {
    const current_editing = editing && data?.find(workflow => workflow.id === editing.id)
    if (save_in_flight.current || !draft.name.trim() || !valid_asset_retention(draft.asset_retention) || schedule_error(draft.schedule)
      || (!confirm_shortening && name_error !== null)
      || (editing && (!current_editing || !can_edit_workflow(current_editing) || !form_enabled || !edit_lock_token))) return
    save_in_flight.current = true
    set_saving(true)
    try {
      if (editing) {
        const input = confirm_shortening ? { ...draft, confirm_asset_retention_shortening: true } : draft
        await update_workflow(editing.id, input, { quiet: true }, edit_lock_token!)
        close_panel()
        notify('Gespeichert')
        reload()
      } else {
        const created = await create_workflow(draft, { quiet: true })
        navigate(`/workflows/${created.id}/modules`, { state: { mode: 'edit' } })
      }
    } catch (error) {
      if (editing && !confirm_shortening && error instanceof ApiError && error.status === 409 && error.detail === retention_shortening_detail) {
        set_retention_confirmation({ ...draft, asset_retention: { ...draft.asset_retention }, schedule: draft.schedule ? { ...draft.schedule } : null })
      } else if (error instanceof ApiError && error.detail === workflow_name_taken_detail) set_server_name_error(error.detail)
      else if (editing && error instanceof ApiError && error.status === 409 && error.detail === 'Bearbeitungssperre fehlt oder wurde aufgehoben. Bitte neu laden.') {
        set_save_lock_lost({ status: 'lost', token: null, expires_at: null, message: error.detail, conflict: false })
      } else if (error instanceof ApiError && error.status !== 401) notify(error.message)
    } finally {
      save_in_flight.current = false
      set_saving(false)
    }
  }

  const save = () => save_draft({ ...form, asset_retention: { ...form.asset_retention }, schedule: form.schedule ? { ...form.schedule } : null })

  const confirm_retention_shortening = () => {
    const draft = retention_confirmation
    if (!draft || save_in_flight.current) return
    set_retention_confirmation(null)
    void save_draft(draft, true)
  }

  const toggle_active = async (row: Workflow) => {
    if (!can_run_workflow(row) || stopping || toggling || busy_ids.includes(row.id)) return
    set_busy_ids(ids => [...ids, row.id])
    try {
      await set_workflows_active([row], can_start_workflow(row))
      reload()
    } catch {
      return
    } finally {
      set_busy_ids(ids => ids.filter(id => id !== row.id))
    }
  }

  const toggle_selected = async () => {
    if (!selected_workflows.length || !selected_workflows.every(can_run_workflow) || toggling || stopping) return
    set_toggling(true)
    try {
      await set_workflows_active(selected_workflows, activate)
    } catch {
      // request already reported
    } finally {
      set_toggling(false)
      reload()
    }
  }

  const close_stop_panel = () => set_stop_targets([])

  const run_stop = async (targets: Workflow[]) => {
    if (!targets.length || stopping || toggling || busy_ids.length > 0) return
    set_stopping(true)
    try {
      await stop_workflows(targets)
    } catch {
      // request already reported
    } finally {
      set_stopping(false)
      close_stop_panel()
      reload()
    }
  }

  const request_stop = (workflows: Workflow[]) => {
    if (stopping || toggling || busy_ids.length > 0) return
    const targets = workflows.filter(can_stop_workflow)
    if (!targets.length) return
    if (open_asset_count(targets) === 0) {
      void run_stop(targets)
      return
    }
    set_stop_targets(targets)
  }

  const duplicate_selected = async () => {
    if (selected.length !== 1 || duplicating || selected_workflows.length !== 1 || !selected_workflows.every(can_edit_workflow)) return
    set_duplicating(true)
    try {
      const created = await duplicate_workflow(selected[0])
      notify('Workflow dupliziert')
      set_selected([created.id])
      reload()
    } catch {
      // request already reported
    } finally {
      set_duplicating(false)
    }
  }

  const delete_selected = () => {
    const workflows = selected.flatMap(id => {
      const workflow = data?.find(item => item.id === id)
      return workflow ? [workflow] : []
    })
    const count = workflows.length
    if (!count || workflows.length !== selected.length || !workflows.every(can_manage_workflow)) return
    const text = count === 1
      ? `Workflow „${workflows[0].name}“ in den Papierkorb verschieben?\nEin Admin kann ihn 30 Tage lang wiederherstellen. Danach werden alle Assets, Jobs und Logs endgültig gelöscht.`
      : `${count} Workflows in den Papierkorb verschieben?\nEin Admin kann sie 30 Tage lang wiederherstellen. Danach werden alle Assets, Jobs und Logs endgültig gelöscht.`
    set_delete_confirmation({ workflows, text })
  }

  const confirm_delete = async () => {
    const workflows = delete_confirmation?.workflows
    if (!workflows?.length || deleting) return
    set_deleting(true)
    let deleted = 0
    let failed = false
    try {
      for (const workflow of workflows) {
        await delete_workflow(workflow.id)
        deleted += 1
      }
    } catch {
      failed = true
    } finally {
      set_deleting(false)
      set_delete_confirmation(null)
      set_selected([])
      reload()
    }
    if (!failed && deleted > 0) notify(deleted === 1 ? 'Workflow in den Papierkorb verschoben' : `${deleted} Workflows in den Papierkorb verschoben`)
  }

  const columns: Column<Workflow>[] = [
    { key: 'name', label: 'Name', render: row => <>
      <strong>{can_edit_workflow(row)
        ? <button type="button" className="list-name" onClick={event => { event.stopPropagation(); open_properties(row) }}
            onDoubleClick={event => event.stopPropagation()}>{row.name}</button>
        : row.name}</strong><IssueMark issues={row.issues} notices={row.notices ?? []} />
    </> },
    {
      key: 'active', label: 'Status',
      render: row => <div className="workflow-list-status">
        <StatusBadge meta={workflow_state_meta(row)} />
        {can_run_workflow(row) && <div className="workflow-list-actions" onClick={event => event.stopPropagation()} onDoubleClick={event => event.stopPropagation()}>
          {can_pause_workflow(row)
            ? <Button label="Pause" icon="pause" icon_only size="sm" disabled={busy_ids.includes(row.id) || stopping || toggling} on_click={() => toggle_active(row)} />
            : can_start_workflow(row) && <Button label="Starten" icon="play" icon_only size="sm" disabled={busy_ids.includes(row.id) || stopping || toggling} on_click={() => toggle_active(row)} />}
          <Button label={workflow_cancel_action_label} icon={workflow_cancel_action_icon} icon_only size="sm" variant="danger"
            disabled={!can_stop_workflow(row) || busy_ids.includes(row.id) || stopping || toggling} on_click={() => request_stop([row])} />
        </div>}
      </div>,
      sort_value: row => Number(row.active),
    },
    { key: 'schedule', label: 'Zeitplan', render: row => row.schedule ? <span>{schedule_label(row.schedule)} <span className="dim">· nächster Start {format_datetime(row.schedule.next_run_at)}</span></span> : <span className="dim">–</span>, sort_value: row => row.schedule ? new Date(row.schedule.next_run_at).getTime() : Number.MAX_SAFE_INTEGER },
    { key: 'assets', label: 'Assets', render: row => total(row), sort_value: total, align: 'right' },
    { key: 'distribution', label: 'Verteilung', render: row => <StatusBar counts={row.asset_counts} />, width: '22%' },
    { key: 'owner', label: 'Besitzer', render: row => owner_label(row.owner), sort_value: row => owner_label(row.owner) },
    { key: 'access', label: 'Zugriff', render: row => access_label(row.access), sort_value: row => access_label(row.access) },
    { key: 'description', label: 'Beschreibung', render: row => <span className="dim">{row.description}</span> },
  ]

  const actions: ToolbarAction[] = [
    { label: 'Neu', icon: 'plus', primary: true, on_click: open_new },
    { label: 'Öffnen', icon: 'external-link', on_click: open, disabled: selected.length !== 1 },
    { label: 'Eigenschaften', icon: 'settings', on_click: () => open_properties(selected_workflows[0]),
      disabled: selected_workflows.length !== 1 || !can_edit_workflow(selected_workflows[0]) },
    { label: 'Duplizieren', icon: 'copy', on_click: duplicate_selected, disabled: selected.length !== 1 || selected_workflows.length !== 1 || !selected_workflows.every(can_edit_workflow) || duplicating },
    { label: 'Teilen', icon: 'users', on_click: () => set_sharing_workflow(selected_workflows[0]),
      disabled: selected_workflows.length !== 1 || !can_manage_workflow(selected_workflows[0]) },
    { label: activate ? 'Starten' : 'Pause', icon: activate ? 'play' : 'pause', on_click: toggle_selected, disabled: !selected.length || selected_workflows.length !== selected.length || !selected_workflows.every(can_run_workflow) || toggling || stopping },
    { label: workflow_cancel_action_label, icon: workflow_cancel_action_icon, title: workflow_cancel_action_label, on_click: () => request_stop(selected_workflows),
      disabled: !selected.length || selected_workflows.length !== selected.length || !selected_workflows.every(can_run_workflow) || !selected_workflows.some(can_stop_workflow) || toggling || stopping },
    { label: 'Löschen', icon: 'trash', on_click: delete_selected,
      disabled: !selected.length || selected_workflows.length !== selected.length || !selected_workflows.every(can_manage_workflow) },
  ]

  const share_target = sharing_workflow && data?.find(workflow => workflow.id === sharing_workflow.id)
  return (
    <>
      <PageHeader title="Workflows" actions={actions} />
      <div className="page-content">
        {!data ? <div className="loading">Lade</div> : (
          <>
            <StatusTabs active={filter} on_change={id => { set_filter(id as WorkflowFilter); set_selected([]) }} items={filter_items} />
            <DataTable columns={columns} rows={filtered_workflows} row_key={row => row.id} selected={selected}
              on_selection_change={set_selected} on_row_open={row => navigate(`/workflows/${row.id}/modules`)}
              empty_text={filter === 'all' ? 'Noch keine Workflows – mit „Neu“ anlegen' : 'Keine Workflows'} />
          </>
        )}
      </div>
      <SlidePanel open={stop_targets.length > 0} title={stop_panel_title(stop_targets.length)} icon={workflow_cancel_action_icon}
        on_close={() => { if (!stopping) close_stop_panel() }} actions={[
          { label: workflow_cancel_back_label, icon: 'close', on_click: close_stop_panel, disabled: stopping },
          { label: workflow_cancel_confirm_label(stop_targets.length), icon: 'close', danger: true, on_click: () => { void run_stop(stop_targets) }, disabled: stopping },
        ]}>
        <p>{stop_confirm_text(open_asset_count(stop_targets))}</p>
      </SlidePanel>
      <SlidePanel open={panel_open} title={editing ? 'Workflow-Eigenschaften' : 'Neuer Workflow'} icon="workflow"
        on_close={close_panel} actions={[
          { label: 'Abbrechen', icon: 'close', on_click: close_panel },
          { label: 'Speichern', icon: 'save', primary: true, on_click: save, disabled: !form.name.trim() || saving || retention_confirmation !== null || name_error !== null || !valid_asset_retention(form.asset_retention) || schedule_error(form.schedule) !== null || (editing !== null && (!edited_workflow || !editing_has_changes || !form_enabled || !edit_lock_token)) },
        ]}>
        {editing && <EditLockNotice object_type="workflow" object_id={editing.id} state={lock_state} on_retry={retry} />}
        <FormField spec={name_field} value={form.name} disabled={saving || !form_enabled} error={name_error} on_change={value => { set_server_name_error(null); set_form(current => ({ ...current, name: String(value) })) }} />
        <div className="form-field"><label htmlFor="field-description" className="form-field-label">Beschreibung</label><div className="form-field-control"><AutoTextarea id="field-description" value={form.description} disabled={saving || !form_enabled} on_change={value => set_form(current => ({ ...current, description: value }))} /></div></div>
        <ScheduleFields value={form.schedule} on_change={schedule => set_form(current => ({ ...current, schedule }))} disabled={saving || !form_enabled} next_run_at={editing?.schedule?.next_run_at ?? null} />
        <div className="form-field">
          <div className="form-field-label">Asset-Aufbewahrung</div>
          <div className="form-field-control">
            <label><input type="radio" name="asset-retention-mode" value="default" checked={form.asset_retention.mode === 'default'} disabled={saving || !form_enabled} onChange={() => set_form(current => ({ ...current, asset_retention: { mode: 'default', days: null } }))} /> 3 Monate (Standard)</label>
            <label><input type="radio" name="asset-retention-mode" value="days" checked={form.asset_retention.mode === 'days'} disabled={saving || !form_enabled} onChange={() => set_form(current => ({ ...current, asset_retention: { mode: 'days', days: current.asset_retention.mode === 'days' ? current.asset_retention.days : null } }))} /> Benutzerdefiniert</label>
            <label><input type="radio" name="asset-retention-mode" value="unlimited" checked={form.asset_retention.mode === 'unlimited'} disabled={saving || !form_enabled} onChange={() => set_form(current => ({ ...current, asset_retention: { mode: 'unlimited', days: null } }))} /> Unbegrenzt</label>
            {form.asset_retention.mode === 'days' && <div className="form-field">
              <label htmlFor="field-asset-retention-days" className="form-field-label">Tage</label>
              <input id="field-asset-retention-days" className="input" type="number" min={1} max={36500} step={1} value={form.asset_retention.days ?? ''} disabled={saving || !form_enabled} onChange={event => set_form(current => ({ ...current, asset_retention: { mode: 'days', days: event.target.value === '' ? null : Number(event.target.value) } }))} />
              {!valid_asset_retention(form.asset_retention) && <div className="form-field-error">Tage müssen zwischen 1 und 36500 liegen</div>}
            </div>}
          </div>
        </div>
      </SlidePanel>
      {retention_confirmation && <ConfirmDialog
        open
        title="Asset-Aufbewahrung verkürzen?"
        text={retention_shortening_detail}
        confirm_label="Verkürzen und speichern"
        danger
        busy={saving}
        on_confirm={confirm_retention_shortening}
        on_cancel={() => set_retention_confirmation(null)}
      />}
      {delete_confirmation && <ConfirmDialog
        open
        title={delete_confirmation.workflows.length === 1 ? 'Workflow in den Papierkorb verschieben?' : 'Workflows in den Papierkorb verschieben?'}
        text={delete_confirmation.text}
        confirm_label="Verschieben"
        danger
        busy={deleting}
        on_confirm={() => { void confirm_delete() }}
        on_cancel={() => set_delete_confirmation(null)}
      />}
      {share_target && has_access(share_target.access, 'owner') && <ShareDialog object_type="workflow" object_id={share_target.id} on_close={() => set_sharing_workflow(null)} on_changed={reload} />}
    </>
  )
}

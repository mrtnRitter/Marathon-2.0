import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { DataTable, type Column } from '../components/DataTable'
import { PageHeader } from '../components/PageHeader'
import { SlidePanel } from '../components/SlidePanel'
import { IssueMark } from '../components/IssueMark'
import { StatusBadge } from '../components/StatusBadge'
import { StatusBar } from '../components/StatusBar'
import { StatusTabs } from '../components/StatusTabs'
import { Button } from '../components/Button'
import { get_dashboard } from '../data/api'
import { set_workflows_active, stop_workflows } from '../lib/workflows'
import { can_pause_workflow, can_start_workflow, can_stop_workflow, open_asset_count, stop_confirm_text, stop_panel_title, workflow_cancel_action_icon, workflow_cancel_action_label, workflow_cancel_back_label, workflow_cancel_confirm_label } from '../lib/workflow_control'
import { has_access } from '../lib/access'
import type { Worker, Workflow } from '../data/types'
import { use_data } from '../data/use_data'
import { use_server_connected } from '../data/use_connection'
import { workflow_state_meta, asset_status_meta, asset_statuses, online_meta } from '../theme/status'
import './DashboardPage.css'

function WorkflowRow({ workflow, on_changed }: { workflow: Workflow; on_changed: () => void }) {
  const navigate = useNavigate()
  const [busy, set_busy] = useState(false)
  const [stop_panel_open, set_stop_panel_open] = useState(false)
  const [stopping, set_stopping] = useState(false)
  const open = (tab: string) => navigate(`/workflows/${workflow.id}/${tab}`)
  const can_run = has_access(workflow.access, 'use')
  const toggle = async () => {
    if (!can_run || busy || stopping) return
    set_busy(true)
    try { await set_workflows_active([workflow], can_start_workflow(workflow)) } catch { /* request already reported */ } finally { set_busy(false); on_changed() }
  }
  const run_stop = async () => {
    if (!can_run || !can_stop_workflow(workflow) || busy || stopping) return
    set_stopping(true)
    try { await stop_workflows([workflow]) } catch { /* request already reported */ } finally { set_stopping(false); set_stop_panel_open(false); on_changed() }
  }
  const request_stop = () => {
    if (!can_run || !can_stop_workflow(workflow) || busy || stopping) return
    if (open_asset_count([workflow]) === 0) {
      void run_stop()
      return
    }
    set_stop_panel_open(true)
  }
  return (
    <div className="dashboard-row" onDoubleClick={() => open('modules')}>
      <div className="dashboard-row-head">
        <strong>{workflow.name}</strong><IssueMark issues={workflow.issues} />
        <StatusBadge meta={workflow_state_meta(workflow)} />
      </div>
      <div className="dashboard-row-desc dim">{workflow.description}</div>
      <StatusBar counts={workflow.asset_counts} />
      <div className="dashboard-row-counts">
        {asset_statuses.map(status => (
          <span key={status} data-status={status}>
            <b>{workflow.asset_counts[status]}</b> {asset_status_meta[status].label}
          </span>
        ))}
      </div>
      <div className="dashboard-row-actions" onDoubleClick={event => event.stopPropagation()}>
        {can_run && <>
          {can_pause_workflow(workflow)
            ? <Button label="Pause" icon="pause" icon_only size="sm" disabled={busy || stopping} on_click={() => { void toggle() }} />
            : can_start_workflow(workflow) && <Button label="Starten" icon="play" icon_only size="sm" disabled={busy || stopping} on_click={() => { void toggle() }} />}
          <Button label={workflow_cancel_action_label} icon={workflow_cancel_action_icon} icon_only size="sm" variant="danger"
            disabled={!can_stop_workflow(workflow) || busy || stopping} on_click={request_stop} />
        </>}
        <Button label="Assets" icon="files" size="sm" on_click={() => open('assets')} />
        <SlidePanel open={stop_panel_open} title={stop_panel_title(1)} icon={workflow_cancel_action_icon}
          on_close={() => { if (!stopping) set_stop_panel_open(false) }} actions={[
            { label: workflow_cancel_back_label, icon: 'close', on_click: () => set_stop_panel_open(false), disabled: stopping },
            { label: workflow_cancel_confirm_label(1), icon: 'close', danger: true, on_click: () => { void run_stop() }, disabled: stopping },
          ]}>
          <p>{stop_confirm_text(open_asset_count([workflow]))}</p>
        </SlidePanel>
      </div>
    </div>
  )
}

export function DashboardPage() {
  const navigate = useNavigate()
  const connected = use_server_connected()
  const { data, reload } = use_data(get_dashboard, [], { live: ['workflows', 'assets', 'jobs', 'workers'] })
  const worker_columns = useMemo<Column<Worker>[]>(() => [
    { key: 'status', label: 'Status', render: row => <StatusBadge meta={online_meta(connected && row.online)} />, sort_value: row => Number(connected && row.online) },
    { key: 'name', label: 'Name', render: row => <strong>{row.name}</strong> },
    { key: 'ip_address', label: 'IP-Adresse', render: row => <span className={row.ip_address === null ? 'dim' : undefined}>{row.ip_address ?? '–'}</span> },
  ], [connected])
  return (
    <>
      <PageHeader title="Dashboard" />
      <div className="page-content">
        {!data ? <div className="loading">Lade</div> : (
          <>
            <section className="dashboard-section">
              <h2 className="dashboard-section-title">Workflows</h2>
              <StatusTabs items={asset_statuses.map(status => ({ id: status, ...asset_status_meta[status], count: data.totals[status] }))}
                on_change={status => navigate(`/assets?status=${status}`)} />
              <div className="panel">
                <div className="dashboard-rows">
                  {data.workflows.map(workflow => <WorkflowRow key={workflow.id} workflow={workflow} on_changed={reload} />)}
                </div>
              </div>
            </section>
            <section className="dashboard-section">
              <h2 className="dashboard-section-title">Worker</h2>
              <DataTable<Worker> columns={worker_columns} rows={data.workers} row_key={row => row.id} empty_text="Keine Worker registriert" />
            </section>
          </>
        )}
      </div>
    </>
  )
}

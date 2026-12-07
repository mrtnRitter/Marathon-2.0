import { useState } from 'react'
import { Link, Navigate, useLocation, useNavigate, useParams } from 'react-router-dom'
import { PageHeader } from '../components/PageHeader'
import { IssueMark } from '../components/IssueMark'
import { StatusBadge } from '../components/StatusBadge'
import { Tabs } from '../components/Tabs'
import { SlidePanel } from '../components/SlidePanel'
import { get_workflow } from '../data/api'
import { set_workflows_active, stop_workflows } from '../lib/workflows'
import { use_data } from '../data/use_data'
import { can_pause_workflow, can_start_workflow, can_stop_workflow, open_asset_count, stop_confirm_text, stop_panel_title } from '../lib/workflow_control'
import { AssetList } from '../features/assets/AssetList'
import { WorkflowCanvas } from '../features/workflow-editor/WorkflowCanvas'
import type { EditorMode } from '../features/workflow-editor/editor_types'
import { has_access } from '../lib/access'
import { workflow_state_meta, asset_statuses } from '../theme/status'
import './WorkflowDetailPage.css'

const tabs = ['modules', 'assets']

export function WorkflowDetailPage() {
  const { workflow_id = '', tab = 'modules' } = useParams()
  const navigate = useNavigate()
  const location = useLocation()
  const initial_mode: EditorMode | undefined = (location.state as { mode?: string } | null)?.mode === 'edit' ? 'edit' : undefined
  const { data: workflow, loading, reload } = use_data(() => get_workflow(workflow_id), [workflow_id], { live: ['workflows', 'assets'] })
  const [busy, set_busy] = useState(false)
  const [stop_panel_open, set_stop_panel_open] = useState(false)
  const [stopping, set_stopping] = useState(false)
  const can_run = Boolean(workflow && has_access(workflow.access, 'use'))
  const can_edit = Boolean(workflow && has_access(workflow.access, 'edit'))
  const toggle = async () => {
    if (!workflow || !can_run || busy || stopping) return
    set_busy(true)
    try { await set_workflows_active([workflow], can_start_workflow(workflow)) } catch { /* request already reported */ } finally { set_busy(false); reload() }
  }
  const request_stop = () => {
    if (!workflow || !can_stop_workflow(workflow) || stopping || busy) return
    if (open_asset_count([workflow]) === 0) {
      void run_stop()
      return
    }
    set_stop_panel_open(true)
  }
  const run_stop = async () => {
    if (!workflow || !can_stop_workflow(workflow) || stopping || busy) return
    set_stopping(true)
    try { await stop_workflows([workflow]) } catch { /* request already reported */ } finally { set_stopping(false); set_stop_panel_open(false); reload() }
  }
  if (!tabs.includes(tab)) return <Navigate to={`/workflows/${workflow_id}/modules`} replace />
  const asset_total = workflow ? asset_statuses.reduce((sum, status) => sum + workflow.asset_counts[status], 0) : undefined
  return (
    <>
      <PageHeader
        breadcrumb={<><Link to="/workflows">Workflows</Link> / {workflow?.name ?? workflow_id}</>}
        title={<>{workflow?.name ?? (loading ? '…' : 'Workflow nicht gefunden')}{workflow && <><IssueMark issues={workflow.issues} /><StatusBadge meta={workflow_state_meta(workflow)} /></>}</>}
        actions={can_run && workflow ? [
          { label: can_pause_workflow(workflow) ? 'Pause' : 'Starten', icon: can_pause_workflow(workflow) ? 'pause' : 'play', on_click: toggle, disabled: busy || stopping },
          { label: 'Stopp', icon: 'stop-red', on_click: request_stop, disabled: !can_stop_workflow(workflow) || busy || stopping },
        ] : []}
      />
      <div className="workflow-tabs">
        <Tabs active={tab} on_change={id => navigate(`/workflows/${workflow_id}/${id}`)}
          items={[{ id: 'modules', label: 'Module', icon: 'workflow' }, { id: 'assets', label: 'Assets', icon: 'files', count: asset_total }]} />
      </div>
      {workflow && tab === 'modules' && <div className="page-content flush"><WorkflowCanvas workflow_id={workflow_id} initial_mode={can_edit ? initial_mode : 'monitor'} can_edit={can_edit} on_saved={reload} /></div>}
      {workflow && tab === 'assets' && <div className="page-content"><AssetList workflow_id={workflow_id} workflow_access={workflow.access} /></div>}
      {!workflow && !loading && <div className="page-content"><p className="muted">Kein Workflow mit dieser Kennung.</p></div>}
      <SlidePanel open={stop_panel_open} title={stop_panel_title(1)} icon="stop"
        on_close={() => { if (!stopping) set_stop_panel_open(false) }} actions={[
          { label: 'Abbrechen', icon: 'close', on_click: () => set_stop_panel_open(false), disabled: stopping },
          { label: 'Stoppen', icon: 'stop', danger: true, on_click: () => { void run_stop() }, disabled: stopping },
        ]}>
        <p>{workflow ? stop_confirm_text(open_asset_count([workflow])) : ''}</p>
      </SlidePanel>
    </>
  )
}

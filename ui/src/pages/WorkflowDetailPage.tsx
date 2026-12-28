import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Navigate, useLocation, useNavigate, useParams } from 'react-router-dom'
import { PageHeader } from '../components/PageHeader'
import { Button } from '../components/Button'
import { IssueMark } from '../components/IssueMark'
import { StatusBadge } from '../components/StatusBadge'
import { Tabs } from '../components/Tabs'
import { SlidePanel } from '../components/SlidePanel'
import { ApiError, bind_local_worker, get_auth_me, get_module_types, get_profile_refs, get_workers, get_workflow, get_workflow_graph, post_workflow_notices } from '../data/api'
import type { BindLocalWorkerResult, LocalPathCheck } from '../data/api'
import { subscribe_live } from '../data/live'
import { set_workflows_active, stop_workflows } from '../lib/workflows'
import { use_data } from '../data/use_data'
import { detect_local_worker } from '../data/local_worker'
import { notify } from '../components/Toast'
import { can_pause_workflow, can_start_workflow, can_stop_workflow, open_asset_count, stop_confirm_text, stop_panel_title, workflow_cancel_action_icon, workflow_cancel_action_label, workflow_cancel_back_label, workflow_cancel_confirm_label } from '../lib/workflow_control'
import { active_view, editor_view, workflow_view_tabs } from '../lib/workflow_view'
import { AssetList } from '../features/assets/AssetList'
import { WorkflowCanvas, type EditorHeaderSlots } from '../features/workflow-editor/WorkflowCanvas'
import { LocalHintsContext, type LocalHintsContextValue } from '../features/workflow-editor/ModuleNode'
import type { EditorMode } from '../features/workflow-editor/editor_types'
import { has_access } from '../lib/access'
import { workflow_state_meta, asset_statuses } from '../theme/status'
import { local_paths, start_choice, workflow_hint } from '../lib/local_hints'
import type { DetectedWorker } from '../lib/local_hints'
import { create_module_notice_store, type ModuleNoticeStore } from '../lib/module_notices'
import { module_profile_refs } from '../lib/profiles'
import type { ProfileRef, WorkflowGraph } from '../data/types'
import './WorkflowDetailPage.css'

const tabs = ['modules', 'assets']
type StartPrompt = Exclude<ReturnType<typeof start_choice>, { kind: 'direct' }>

function error_detail(error: unknown): string {
  if (error instanceof ApiError) return error.detail
  return error instanceof Error ? error.message : String(error)
}

export function WorkflowDetailPage() {
  const { workflow_id = '', tab = 'modules' } = useParams()
  const navigate = useNavigate()
  const location = useLocation()
  const location_mode: EditorMode = (location.state as { mode?: string } | null)?.mode === 'edit' ? 'edit' : 'monitor'
  const [mode, set_mode] = useState<EditorMode>(location_mode)
  const initialized_workflow_id = useRef(workflow_id)
  const { data: workflow, loading, reload } = use_data(() => get_workflow(workflow_id), [workflow_id], { live: ['workflows', 'assets'] })
  const { data: fetched_graph, loading: graph_loading, reload: reload_graph } = use_data(
    () => get_workflow_graph(workflow_id, { quiet: true }),
    [workflow_id],
    { live: ['presets'] },
  )
  const { data: module_types_data, loading: module_types_loading } = use_data(get_module_types, [])
  const { data: workers_data } = use_data(get_workers, [], { live: ['workers'] })
  const { data: session } = use_data(get_auth_me, [])
  const [busy, set_busy] = useState(false)
  const [binding, set_binding] = useState(false)
  const [stop_panel_open, set_stop_panel_open] = useState(false)
  const [start_prompt, set_start_prompt] = useState<StartPrompt | null>(null)
  const [stopping, set_stopping] = useState(false)
  const [dirty, set_dirty] = useState(false)
  const [profile_mask_open, set_profile_mask_open] = useState(false)
  const [settings_open, set_settings_open] = useState(false)
  const can_pause = Boolean(workflow && can_pause_workflow(workflow))
  const start_dirty = dirty && !can_pause
  const [status_slot, set_status_slot] = useState<HTMLElement | null>(null)
  const [actions_slot, set_actions_slot] = useState<HTMLElement | null>(null)
  const header_slots = useMemo<EditorHeaderSlots>(() => ({ status: status_slot, actions: actions_slot }), [status_slot, actions_slot])
  const [detection_complete, set_detection_complete] = useState(false)
  const [detected, set_detected] = useState<DetectedWorker | undefined>(undefined)
  const [bound_graph, set_bound_graph] = useState<WorkflowGraph | null>(null)
  const [checks, set_checks] = useState<LocalPathCheck[]>([])
  const [canvas_revision, set_canvas_revision] = useState(0)
  const can_run = Boolean(workflow && has_access(workflow.access, 'use'))
  const can_edit = Boolean(workflow && has_access(workflow.access, 'edit'))
  const current_mode: EditorMode = can_edit ? mode : 'monitor'
  const canvas_view = editor_view(tab, current_mode)
  const is_admin = session?.role === 'admin'
  const workers = workers_data ?? []
  const module_types = module_types_data ?? []
  const editor_loading = graph_loading || module_types_loading
  const loaded_graph = fetched_graph?.workflow_id === workflow_id ? fetched_graph : null
  const graph = bound_graph?.workflow_id === workflow_id ? bound_graph : loaded_graph
  const [draft_profiles, set_draft_profiles] = useState<{ workflow_id: string; ids: string[] } | null>(null)
  const register_profile_ids = useCallback((ids: string[]) => {
    if (ids.length === 0) return
    set_draft_profiles(current => {
      const known = current?.workflow_id === workflow_id ? current.ids : []
      const combined = [...new Set([...known, ...ids])]
      return combined.length === known.length ? current : { workflow_id, ids: combined }
    })
  }, [workflow_id])
  const profile_ids = useMemo(() => {
    const types = new Map(module_types.map(type => [type.id, type]))
    const ids = new Set(draft_profiles?.workflow_id === workflow_id ? draft_profiles.ids : [])
    for (const module of graph?.modules ?? []) {
      const type = types.get(module.type_id)
      if (type) for (const ref of module_profile_refs(type, module.settings)) ids.add(ref.id)
    }
    return [...ids].sort()
  }, [graph, module_types, draft_profiles, workflow_id])
  const profile_key = JSON.stringify(profile_ids)
  const { data: profile_stands } = use_data(async () => {
    const batches = []
    if (tab === 'modules') {
      for (let offset = 0; offset < profile_ids.length; offset += 200) batches.push(get_profile_refs(profile_ids.slice(offset, offset + 200)))
    }
    const refs: Record<string, ProfileRef> = Object.assign({}, ...await Promise.all(batches))
    return { workflow_id, refs }
  }, [workflow_id, tab, profile_key], { live: ['profiles', 'object_shares'] })
  const [notice_store_entry, set_notice_store_entry] = useState<{ workflow_id: string; store: ModuleNoticeStore } | null>(null)
  useEffect(() => {
    const store = create_module_notice_store(
      (modules, signal) => post_workflow_notices(workflow_id, modules, { quiet: true, signal }),
    )
    const unsubscribe = subscribe_live(['presets', 'profiles', 'object_shares'], () => store.invalidate())
    set_notice_store_entry({ workflow_id, store })
    return () => {
      unsubscribe()
      store.dispose()
    }
  }, [workflow_id])
  const notice_store = notice_store_entry?.workflow_id === workflow_id ? notice_store_entry.store : null
  const paths = useMemo(() => local_paths(graph?.modules ?? [], module_types), [graph, module_types])
  const hint = workflow_hint(paths, detected, workers, { can_edit, is_admin })
  const stopped = Boolean(workflow && !workflow.active && !workflow.pausing && !workflow.paused)

  useEffect(() => {
    if (workflow?.id === workflow_id && initialized_workflow_id.current !== workflow_id) {
      initialized_workflow_id.current = workflow_id
      set_mode(location_mode === 'edit' && can_edit ? 'edit' : 'monitor')
      return
    }
    if (workflow?.id === workflow_id && !can_edit) set_mode('monitor')
  }, [workflow_id, workflow, can_edit, location_mode])

  useEffect(() => {
    const controller = new AbortController()
    let current = true
    void detect_local_worker({ interactive: false, signal: controller.signal })
      .then(result => {
        if (!current) return
        if (result.state === 'found') set_detected({ worker_id: result.worker.worker_id, worker_name: result.worker.worker_name })
        else if (result.state === 'no_client') set_detected(null)
        else set_detected(undefined)
      })
      .catch(() => {
        if (current) set_detected(undefined)
      })
      .finally(() => {
        if (current) set_detection_complete(true)
      })
    return () => {
      current = false
      controller.abort()
    }
  }, [])

  useEffect(() => {
    set_bound_graph(null)
    set_checks([])
  }, [workflow_id])

  useEffect(() => {
    set_bound_graph(null)
  }, [fetched_graph])

  const run_start = async () => {
    if (!workflow || !can_run || busy || stopping || dirty) return
    set_busy(true)
    try { await set_workflows_active([workflow], true) } catch { /* request already reported */ } finally { set_busy(false); set_start_prompt(null); reload() }
  }

  const bind_worker = useCallback(async (worker_id: string): Promise<BindLocalWorkerResult | null> => {
    if (!workflow || !can_edit || dirty || binding) return null
    set_binding(true)
    try {
      const result = await bind_local_worker(workflow_id, worker_id)
      set_bound_graph(result.graph)
      set_checks(result.checks)
      set_canvas_revision(revision => revision + 1)
      const worker_name = workers.find(worker => worker.id === worker_id)?.name
        ?? (detected?.worker_id === worker_id ? detected.worker_name : worker_id)
      notify(`Workflow auf ${worker_name} umgestellt`)
      return result
    } catch (error) {
      notify(error_detail(error))
      return null
    } finally {
      set_binding(false)
    }
  }, [workflow, workflow_id, can_edit, dirty, binding, workers, detected])

  const choose_here = async () => {
    if (!start_prompt || binding || busy) return
    const result = await bind_worker(start_prompt.here.worker_id)
    if (!result) return
    if (result.checks.some(check => check.status !== 'ok')) {
      const worker_name = detected?.worker_id === start_prompt.here.worker_id
        ? detected.worker_name
        : workers.find(worker => worker.id === start_prompt.here.worker_id)?.name ?? start_prompt.here.label
      notify(`Ordner fehlen auf ${worker_name} – bitte prüfen`)
      return
    }
    await run_start()
  }

  const toggle = async () => {
    if (!workflow || !can_run || busy || stopping || binding) return
    if (can_start_workflow(workflow)) {
      if (dirty) return
      if (stopped && !graph_loading && detection_complete) {
        const choice = start_choice(paths, detected, workers)
        if (choice.kind === 'ask') {
          set_start_prompt(choice)
          return
        }
      }
      await run_start()
      return
    }
    set_busy(true)
    try { await set_workflows_active([workflow], false) } catch { /* request already reported */ } finally { set_busy(false); reload() }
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
  const hint_context: LocalHintsContextValue = {
    detected,
    workers,
    can_edit,
    is_admin,
    checks,
    dirty,
    binding,
    notice_store,
    profile_refs: profile_stands?.workflow_id === workflow_id ? profile_stands.refs : {},
    register_profile_ids,
    on_bind: bind_worker,
  }
  return (
    <>
      <div inert={profile_mask_open || undefined} aria-disabled={profile_mask_open || undefined}>
        <PageHeader
          title={<>{workflow?.name ?? (loading ? '…' : 'Workflow nicht gefunden')}{workflow && <><IssueMark issues={workflow.issues} /><StatusBadge meta={workflow_state_meta(workflow)} /></>}</>}
          className="workflow-detail-header"
          nav={<Tabs active={active_view(tab, current_mode)} on_change={view => {
            if (view === 'assets') {
              navigate(`/workflows/${workflow_id}/assets`)
              return
            }
            const next_mode: EditorMode = view === 'edit' ? 'edit' : 'monitor'
            set_mode(next_mode)
            if (tab !== 'modules') navigate(`/workflows/${workflow_id}/modules`)
          }} items={workflow_view_tabs(can_edit, asset_total)} />}
        >
          <span ref={set_status_slot} className="workflow-header-slot" />
          <span ref={set_actions_slot} className="workflow-header-slot" />
          {can_run && workflow && <span className="workflow-header-slot">
            <Button label={can_pause ? 'Pause' : 'Starten'} icon={can_pause ? 'pause' : 'play'} size="md" on_click={toggle}
              disabled={settings_open || start_dirty || busy || stopping || binding || (stopped && (editor_loading || !detection_complete))}
              title={settings_open ? 'Erst Moduleinstellungen schließen' : start_dirty ? 'Erst speichern oder verwerfen' : undefined} />
            <Button label={workflow_cancel_action_label} icon={workflow_cancel_action_icon} size="md" on_click={request_stop}
              disabled={settings_open || !can_stop_workflow(workflow) || busy || stopping}
              title={settings_open ? 'Erst Moduleinstellungen schließen' : undefined} />
          </span>}
        </PageHeader>
      </div>
      {hint && <div className="workflow-local-hint-banner" role="status">
        <span>{hint.text}</span>
        {hint.action?.kind === 'bind' && <span title={dirty ? 'Erst speichern oder verwerfen' : undefined}><Button label={hint.action.label} on_click={() => { if (hint.action?.kind === 'bind') void bind_worker(hint.action.worker_id) }} disabled={!can_edit || dirty || binding} /></span>}
        {hint.action?.kind === 'link' && <Button label={hint.action.label} href={hint.action.href} />}
      </div>}
      {workflow && (tab === 'modules' || tab === 'assets') && <div className="workflow-detail-content">
        <div className={`page-content flush workflow-detail-panel workflow-canvas-panel${canvas_view.visible ? '' : ' is-hidden'}`} inert={!canvas_view.visible || undefined}>
          <LocalHintsContext.Provider value={hint_context}>
            <WorkflowCanvas key={`${workflow_id}-${canvas_revision}`} workflow_id={workflow_id} graph={graph} module_types={module_types} module_types_loaded={module_types_data !== undefined} graph_loading={graph_loading} on_graph_reload={reload_graph} mode={canvas_view.mode} visible={canvas_view.visible} on_mode_change={set_mode} can_edit={can_edit} on_saved={reload} header_slots={header_slots} on_dirty_change={set_dirty} on_profile_mask_open_change={set_profile_mask_open} on_settings_open_change={set_settings_open} />
          </LocalHintsContext.Provider>
        </div>
        {tab === 'assets' && <div className="page-content workflow-detail-panel workflow-assets-panel"><AssetList workflow_id={workflow_id} workflow_access={workflow.access} /></div>}
      </div>}
      {!workflow && !loading && <div className="page-content"><p className="muted">Kein Workflow mit dieser Kennung.</p></div>}
      <SlidePanel open={stop_panel_open} title={stop_panel_title(1)} icon={workflow_cancel_action_icon}
        on_close={() => { if (!stopping) set_stop_panel_open(false) }} actions={[
          { label: workflow_cancel_back_label, icon: 'close', on_click: () => set_stop_panel_open(false), disabled: stopping },
          { label: workflow_cancel_confirm_label(1), icon: 'close', danger: true, on_click: () => { void run_stop() }, disabled: stopping },
        ]}>
        <p>{workflow ? stop_confirm_text(open_asset_count([workflow])) : ''}</p>
      </SlidePanel>
      <SlidePanel open={start_prompt !== null} title="Auf welchem Rechner starten?" icon="play"
        on_close={() => { if (!binding && !busy) set_start_prompt(null) }} actions={[
          { label: 'Abbrechen', icon: 'close', on_click: () => set_start_prompt(null), disabled: binding || busy },
          ...(start_prompt?.here ? [{ label: start_prompt.here.label, icon: 'play', primary: !start_prompt.bound,
            on_click: () => { void choose_here() }, disabled: !can_edit || dirty || binding || busy,
            title: dirty ? 'Erst speichern oder verwerfen' : undefined }] : []),
          ...(start_prompt?.bound ? [{ label: start_prompt.bound.label, icon: 'play', primary: true,
            on_click: () => { set_start_prompt(null); void run_start() }, disabled: binding || busy }] : []),
        ]}>
        {null}
      </SlidePanel>
    </>
  )
}

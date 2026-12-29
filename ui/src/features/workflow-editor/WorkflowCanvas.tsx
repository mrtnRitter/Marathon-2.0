import { memo, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type DragEvent, type MouseEvent as ReactMouseEvent } from 'react'
import { createPortal } from 'react-dom'
import {
  Background, BackgroundVariant, Controls, getBezierPath, MiniMap, ReactFlow, ReactFlowProvider, SelectionMode, addEdge, reconnectEdge, useEdgesState, useNodesState, useReactFlow, useStore, useStoreApi, useUpdateNodeInternals,
  type Connection, type ConnectionLineComponentProps, type Edge, type FinalConnectionState, type IsValidConnection, type NodeMouseHandler, type OnBeforeDelete,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { Button } from '../../components/Toolbar'
import { SlidePanel } from '../../components/SlidePanel'
import { Icon } from '../../components/Icon'
import { notify } from '../../components/Toast'
import { ApiError, get_graph_impact, get_profile_refs, get_workflow_graph, get_workflow_progress, save_workflow_graph } from '../../data/api'
import { create_reload_gate, subscribe_live } from '../../data/live'
import type { GraphImpact, GraphInput, ModuleType, WorkflowGraph, WorkflowModule } from '../../data/types'
import { create_palette_profile_updates } from '../../lib/current_profile_refs'
import { has_setting_errors } from '../../lib/module_settings'
import { start_progress_polling } from '../../lib/module_progress'
import { module_outputs, prune_connections } from '../../lib/module_outputs'
import { impact_lines } from '../../lib/graph_impact'
import { merge_counters } from './live_counters'
import { use_edit_lock } from '../../data/use_edit_lock'
import { EditLockNotice } from '../../components/EditLockNotice'
import { is_lock_conflict } from '../../lib/access'
import { lock_held_prefix, type EditLockState } from '../../lib/edit_lock'
import { EditorActionsContext, EditorModeContext, drag_mime, type EditorMode, type ModuleFlowNode, type ModuleNodeData, ModuleProgressContext, type ModuleProgressContextValue } from './editor_types'
import { apply_lock, carry_node_selection, create_edge, create_node, locked_ids, lock_edges, lock_targets, new_module, to_edges, to_graph_input, to_nodes, view_nodes, prune_module_connections } from './graph_mapping'
import { edge_view, is_valid_connection as check_valid_connection, reconnectable_edge_ids } from './connections'
import { ModuleActivityPanel } from './ModuleActivityPanel'
import { LocalHintsContext, ModuleNode } from './ModuleNode'
import { BridgedEdge, EdgeBridgeProvider } from './BridgedEdge'
import { ModulePalette } from './ModulePalette'
import { merge_preset_info, module_palette_drag_data, new_module_settings, parse_module_palette_drag_data, type ModulePaletteDragData, type ModulePaletteEntry } from '../../lib/presets'
import { notice_hints } from '../../lib/module_notices'
import { centered_viewport, centering_target_id, create_centering_scheduler, insert_position, visible_area } from '../../lib/canvas_placement'
import { covered_node_ids, ignore_select_changes, to_flow_rect } from './selection'
import { ModuleSettingsPanel } from './ModuleSettingsPanel'
import { discard_module, module_baseline, module_discard_changed, set_module_checkpoint, update_inserted_baseline } from './module_discard'
import { connection_points } from './handle_geometry'
import { graph_changed } from './graph_changes'
import './editor.css'

const node_types = { module: ModuleNode }

const edge_types = { smoothstep: BridgedEdge }
const min_zoom = 0.3
const max_zoom = 1.3
const pro_options = { hideAttribution: true }
const empty_notice_subscribe = () => () => {}
const empty_notice_version = () => 0

function RimConnectionLine({ connectionLineStyle, fromX, fromY, fromHandle, toX, toY, toHandle, connectionStatus, fromPosition, toPosition }: ConnectionLineComponentProps<ModuleFlowNode>) {
  const points = connection_points(
    { x: fromX, y: fromY },
    fromHandle,
    { x: toX, y: toY },
    connectionStatus === 'valid' ? toHandle : null,
  )
  const [path] = getBezierPath({
    sourceX: points.source.x,
    sourceY: points.source.y,
    sourcePosition: fromPosition,
    targetX: points.target.x,
    targetY: points.target.y,
    targetPosition: toPosition,
  })
  return <path className="react-flow__connection-path" d={path} fill="none" style={connectionLineStyle} />
}

const settings_width_key = 'marathon.editor.settings_width'
const settings_width_range = { min: 360, max: 640, initial: 360 }
const clamp_settings_width = (width: number) => Math.min(settings_width_range.max, Math.max(settings_width_range.min, Math.round(width)))

function read_settings_width(): number {
  try {
    const value = Number(localStorage.getItem(settings_width_key))
    return value ? clamp_settings_width(value) : settings_width_range.initial
  } catch {
    return settings_width_range.initial
  }
}

const minimap_color = (node: ModuleFlowNode) =>
  node.data.module.counters.failed > 0 ? 'var(--status-failed)' : node.data.module.counters.running > 0 ? 'var(--status-in-progress)' : 'var(--border-strong)'

function same_output_counters(left: Record<string, number> | undefined, right: Record<string, number> | undefined): boolean {
  const left_entries = Object.entries(left ?? {})
  const right_values = right ?? {}
  return left_entries.length === Object.keys(right_values).length
    && left_entries.every(([id, count]) => right_values[id] === count)
}

function merge_live_counters(nodes: ModuleFlowNode[], modules: WorkflowModule[]): ModuleFlowNode[] | null {
  const merged_counters = merge_counters(nodes, modules)
  const counters_by_id = new Map(modules.map(module => [module.id, module.counters]))
  let changed = merged_counters !== null
  const merged_nodes = (merged_counters ?? nodes).map(node => {
    const counters = counters_by_id.get(node.id)
    if (!counters || same_output_counters(node.data.module.counters.outputs, counters.outputs)) return node
    changed = true
    return { ...node, data: { ...node.data, module: { ...node.data.module, counters: { ...node.data.module.counters, outputs: counters.outputs } } } }
  })
  return changed ? merged_nodes : null
}

export interface EditorHeaderSlots { status: HTMLElement | null; actions: HTMLElement | null }

export function WorkflowCanvas({ workflow_id, graph, module_types, module_types_loaded, graph_loading, on_graph_reload, mode, visible, on_mode_change, can_edit, on_saved, header_slots, on_dirty_change, on_profile_mask_open_change, on_settings_open_change }: { workflow_id: string; graph: WorkflowGraph | null; module_types: ModuleType[]; module_types_loaded: boolean; graph_loading: boolean; on_graph_reload: () => void; mode: EditorMode; visible: boolean; on_mode_change: (mode: EditorMode) => void; can_edit: boolean; on_saved?: () => void; header_slots: EditorHeaderSlots; on_dirty_change?: (dirty: boolean) => void; on_profile_mask_open_change?: (open: boolean) => void; on_settings_open_change?: (open: boolean) => void }) {
  const [progress, set_progress] = useState<ModuleProgressContextValue>({ workflow_id, modules: {} })
  const [save_lock_lost, set_save_lock_lost] = useState<EditLockState | null>(null)
  const { state: hook_lock_state, token: hook_lock_token, retry: retry_lock } = use_edit_lock('workflow', workflow_id, can_edit && mode === 'edit')
  const retry_lock_ref = useRef(retry_lock)
  retry_lock_ref.current = retry_lock
  const stable_retry_lock = useCallback(() => retry_lock_ref.current(), [])
  const lock_state = save_lock_lost ?? hook_lock_state
  const lock_token = save_lock_lost ? null : hook_lock_token
  const change_mode = useCallback((next_mode: EditorMode) => on_mode_change(next_mode), [on_mode_change])
  const previous_mode = useRef(mode)
  useEffect(() => {
    if (previous_mode.current === mode) return
    previous_mode.current = mode
    if (mode === 'edit') set_save_lock_lost(null)
  }, [mode])
  useEffect(() => {
    set_progress({ workflow_id, modules: {} })
    if (!visible || mode !== 'monitor') return
    const polling = start_progress_polling({
      load: signal => get_workflow_progress(workflow_id, signal),
      on_result: value => set_progress({ workflow_id, modules: value?.modules ?? {} }),
      is_visible: () => typeof document !== 'undefined' && document.visibilityState === 'visible',
    })
    const on_visibility_change = () => polling.wake()
    if (typeof document !== 'undefined') document.addEventListener('visibilitychange', on_visibility_change)
    return () => {
      if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', on_visibility_change)
      polling.stop()
    }
  }, [mode, visible, workflow_id])

  const progress_context_value = useMemo<ModuleProgressContextValue>(() => ({
    workflow_id,
    modules: mode === 'monitor' && progress.workflow_id === workflow_id ? progress.modules : {},
  }), [workflow_id, mode, progress])

  const handle_saved = useCallback(() => { on_graph_reload(); on_saved?.() }, [on_graph_reload, on_saved])
  if (!graph || !module_types_loaded) return <div className="loading">{graph_loading || !module_types_loaded ? 'Lade Workflow' : 'Kein Graph für diesen Workflow'}</div>
  return (
    <ModuleProgressContext.Provider value={progress_context_value}>
      <ReactFlowProvider>
      <MemoizedEditor key={workflow_id} graph={graph} module_types={module_types} mode={mode} visible={visible} can_edit={can_edit} lock_state={lock_state} lock_token={lock_token} on_lock_retry={stable_retry_lock} on_lock_lost={set_save_lock_lost} on_mode_change={change_mode} on_saved={handle_saved} on_stale={on_graph_reload} header_slots={header_slots} on_dirty_change={on_dirty_change} on_profile_mask_open_change={on_profile_mask_open_change} on_settings_open_change={on_settings_open_change} />
      </ReactFlowProvider>
    </ModuleProgressContext.Provider>
  )
}

function Editor({ graph, module_types, mode, visible, can_edit, lock_state, lock_token, on_lock_retry, on_lock_lost, on_mode_change, on_saved, on_stale, header_slots, on_dirty_change, on_profile_mask_open_change, on_settings_open_change }: { graph: WorkflowGraph; module_types: ModuleType[]; mode: EditorMode; visible: boolean; can_edit: boolean; lock_state: EditLockState; lock_token: string | null; on_lock_retry: () => void; on_lock_lost: (state: EditLockState) => void; on_mode_change: (mode: EditorMode) => void; on_saved: () => void; on_stale: () => void; header_slots: EditorHeaderSlots; on_dirty_change?: (dirty: boolean) => void; on_profile_mask_open_change?: (open: boolean) => void; on_settings_open_change?: (open: boolean) => void }) {
  const [settings_width, set_settings_width] = useState(read_settings_width)
  useEffect(() => {
    try { localStorage.setItem(settings_width_key, String(settings_width)) } catch {}
  }, [settings_width])
  const initial_nodes = to_nodes(graph, module_types)
  const [nodes, set_nodes, on_nodes_change] = useNodesState<ModuleFlowNode>(initial_nodes)
  const inserted_baselines = useRef(new Map<string, WorkflowModule>())
  const checkpoint_baselines = useRef(new Map<string, WorkflowModule>())
  const palette_profiles = useRef(create_palette_profile_updates((ids, signal) => get_profile_refs(ids, { quiet: true, signal }))).current
  const palette_index = useRef(0)
  useLayoutEffect(() => () => palette_profiles.cancel(), [palette_profiles])
  const locked_module_ids = useRef(locked_ids(initial_nodes))
  const initial_edges = lock_edges(to_edges(graph), locked_ids(initial_nodes))
  const [edges, set_edges, on_edges_change] = useEdgesState<Edge>(initial_edges)
  const update_node_internals = useUpdateNodeInternals()
  const previous_output_ids = useRef(new Map(initial_nodes.map(node => [
    node.id,
    module_outputs(node.data.module_type, node.data.module.settings).map(output => output.id),
  ])))
  const reconnecting_edge_id = useRef<string | null>(null)
  const [saved_graph_input, set_saved_graph_input] = useState(() => to_graph_input(graph.version, initial_nodes, initial_edges))
  const current_graph_input = useMemo(() => to_graph_input(graph.version, nodes, edges), [graph.version, nodes, edges])
  const dirty = useMemo(() => graph_changed(current_graph_input, saved_graph_input), [current_graph_input, saved_graph_input])
  useEffect(() => { on_dirty_change?.(dirty) }, [dirty, on_dirty_change])
  useEffect(() => () => { on_dirty_change?.(false) }, [on_dirty_change])
  const [saving, set_saving] = useState(false)
  const [impact, set_impact] = useState<GraphImpact | null>(null)
  const [pending_graph_input, set_pending_graph_input] = useState<GraphInput | null>(null)
  const [activity_node, set_activity_node] = useState<ModuleNodeData | null>(null)
  const [inspected_id, set_inspected_id] = useState<string | null>(null)
  const previous_graph_ref = useRef(graph)
  useEffect(() => {
    if (previous_graph_ref.current === graph) return
    previous_graph_ref.current = graph
    const loaded_nodes = to_nodes(graph, module_types)
    const loaded_locked_ids = locked_ids(loaded_nodes)
    const loaded_edges = lock_edges(to_edges(graph), loaded_locked_ids)
    set_saved_graph_input(to_graph_input(graph.version, loaded_nodes, loaded_edges))
    if (dirty) {
      set_nodes(current_nodes => {
        const merged_modules = merge_preset_info(current_nodes.map(node => node.data.module), graph.modules)
        const merged_by_id = new Map(merged_modules.map(module => [module.id, module]))
        return current_nodes.map(node => {
          const merged_module = merged_by_id.get(node.id)
          if (!merged_module || merged_module.preset === node.data.module.preset) return node
          return { ...node, data: { ...node.data, module: { ...node.data.module, preset: merged_module.preset } } }
        })
      })
      return
    }
    const next_nodes = carry_node_selection(nodes, loaded_nodes)
    const next_locked_ids = locked_ids(next_nodes)
    locked_module_ids.current = next_locked_ids
    set_nodes(next_nodes)
    set_edges(lock_edges(loaded_edges, next_locked_ids))
    set_inspected_id(current => current && next_nodes.some(node => node.id === current) ? current : null)
    set_activity_node(current => current
      ? next_nodes.find(node => node.id === current.module.id)?.data ?? null
      : null)
  }, [dirty, graph, module_types, nodes, set_edges, set_nodes])
  const mode_change_from_editor = useRef(false)
  useEffect(() => {
    if (mode_change_from_editor.current) {
      mode_change_from_editor.current = false
      return
    }
    set_inspected_id(null)
    set_activity_node(null)
  }, [mode])
  const { screenToFlowPosition, getViewport, setViewport } = useReactFlow()
  const viewport_actions_ref = useRef({ getViewport, setViewport })
  viewport_actions_ref.current = { getViewport, setViewport }
  const canvas_ref = useRef<HTMLDivElement>(null)
  const store = useStoreApi<ModuleFlowNode, Edge>()
  const selection_rect = useStore(state => state.userSelectionRect)
  const transform = useStore(state => state.transform)
  const lock_token_ref = useRef<string | null>(null)
  lock_token_ref.current = can_edit && mode === 'edit' && lock_state.status === 'held' ? lock_token : null
  const editing = lock_token_ref.current !== null
  const display_nodes = useMemo(() => view_nodes(nodes, editing), [nodes, editing])
  const record_lock_loss = (error: unknown) => {
    if (error instanceof ApiError && error.status === 409 && is_lock_conflict(error.detail)) {
      on_lock_lost({ status: 'lost', token: null, expires_at: null, message: error.detail, conflict: error.detail.startsWith(lock_held_prefix) })
    }
  }
  useEffect(() => {
    if (mode !== 'monitor') return
    let cancelled = false
    let gate: ReturnType<typeof create_reload_gate> | undefined
    const refresh = async () => {
      try {
        const result = await get_workflow_graph(graph.workflow_id, { quiet: true })
        if (cancelled || result === null) return
        if (result.version !== graph.version) {
          on_stale()
          return
        }
        set_nodes(current => merge_live_counters(current, result.modules) ?? current)
      } catch {
        // Keep current counters; the next live change retries.
      } finally {
        gate?.done()
      }
    }

    gate = create_reload_gate(() => { void refresh() }, 250)
    gate.request()
    const unsubscribe = subscribe_live(['assets', 'jobs', 'workflow_versions', 'workflow_modules', 'workflow_connections'], () => gate?.request())
    return () => {
      cancelled = true
      unsubscribe()
      gate?.dispose()
    }
  }, [mode, graph.workflow_id, graph.version, on_stale, set_nodes])

  useEffect(() => {
    const current_output_ids = new Map<string, string[]>()
    for (const node of nodes) {
      const output_ids = module_outputs(node.data.module_type, node.data.module.settings).map(output => output.id)
      const previous_ids = previous_output_ids.current.get(node.id)
      if (previous_ids && (previous_ids.length !== output_ids.length || previous_ids.some((id, index) => id !== output_ids[index]))) {
        update_node_internals(node.id)
      }
      current_output_ids.set(node.id, output_ids)
    }
    previous_output_ids.current = current_output_ids
  }, [nodes, update_node_internals])

  useEffect(() => {
    if (!(editing && selection_rect && (selection_rect.width > 0 || selection_rect.height > 0))) return
    const ids = covered_node_ids(Array.from(store.getState().nodeLookup.values(), node => ({
      id: node.id,
      selectable: node.selectable,
      hidden: node.hidden,
      rect: {
        x: node.internals.positionAbsolute.x,
        y: node.internals.positionAbsolute.y,
        width: node.measured.width ?? 0,
        height: node.measured.height ?? 0,
      },
    })), to_flow_rect(selection_rect, transform))
    set_nodes(current => current.map(node => {
      const selected = ids.has(node.id)
      return Boolean(node.selected) === selected ? node : { ...node, selected }
    }))
    set_edges(current => current.map(edge => {
      const selected = edge.selectable !== false && (ids.has(edge.source) || ids.has(edge.target))
      return Boolean(edge.selected) === selected ? edge : { ...edge, selected }
    }))
  }, [selection_rect, transform, editing])
  const reconnectable_ids = useMemo(() => reconnectable_edge_ids(edges, locked_ids(nodes)), [edges, nodes])
  const display_edges = useMemo(() => edges.map(edge => (
    edge_view(edge, editing, reconnectable_ids.has(edge.id), false)
  )), [edges, editing, reconnectable_ids])
  const selected_nodes = nodes.filter(node => node.selected)
  const invalid = nodes.filter(node => has_setting_errors(node.data.module_type, node.data.module.settings))
  const notice_store = useContext(LocalHintsContext)?.notice_store ?? null
  const notice_version = useSyncExternalStore(notice_store?.subscribe ?? empty_notice_subscribe, notice_store?.version ?? empty_notice_version)
  const changed_preset_names = useMemo(() => nodes.flatMap(node => {
    const { module, module_type } = node.data
    const hints = notice_hints(module, module_type, notice_store?.get(module, module_type) ?? null)
    return hints.some(hint => hint.kind === 'preset' && hint.accept_revision !== undefined) ? [module.name] : []
  }), [nodes, notice_store, notice_version])
  const inspected_node = nodes.find(node => node.id === inspected_id && node.data.module.locked)
  const settings_open = editing && (selected_nodes.length === 1 || (selected_nodes.length === 0 && inspected_node !== undefined))
  const settings_node = selected_nodes.length === 1 ? selected_nodes[0] : null
  const settings_baseline = settings_node ? module_baseline(graph.modules, inserted_baselines.current, settings_node.id, checkpoint_baselines.current) : null
  const can_discard_settings = Boolean(editing && settings_node && settings_baseline
    && module_discard_changed(settings_node.data.module, settings_baseline))
  const discard_settings = () => {
    if (settings_node && settings_baseline) apply_settings(discard_module(settings_node.data.module, settings_baseline))
  }
  const centering_node_id = centering_target_id(
    mode,
    editing,
    selected_nodes.map(node => node.id),
    inspected_node?.id ?? null,
    activity_node?.module.id ?? null,
  )
  const center_module = (module_id: string) => {
    const flow_node = store.getState().nodeLookup.get(module_id)
    const canvas = canvas_ref.current
    if (!flow_node || !canvas) return
    const bounds = canvas.getBoundingClientRect()
    const overlays = Array.from(canvas.ownerDocument.querySelectorAll<HTMLElement>('.slide-panel, .module-settings'), panel => {
      const rect = panel.getBoundingClientRect()
      return { left: rect.left, top: rect.top, width: rect.width, height: rect.height }
    })
    const area = visible_area({ left: bounds.left, top: bounds.top, width: bounds.width, height: bounds.height }, overlays)
    if (area.width <= 0 || area.height <= 0) return
    const viewport = centered_viewport({
      x: flow_node.internals.positionAbsolute.x,
      y: flow_node.internals.positionAbsolute.y,
      width: flow_node.measured.width ?? flow_node.width ?? 0,
      height: flow_node.measured.height ?? flow_node.height ?? 0,
    }, viewport_actions_ref.current.getViewport().zoom, area)
    void viewport_actions_ref.current.setViewport(viewport, { duration: 300 }).catch(() => {})
  }
  const centering_scheduler_ref = useRef<ReturnType<typeof create_centering_scheduler> | null>(null)
  if (centering_scheduler_ref.current === null) {
    centering_scheduler_ref.current = create_centering_scheduler(
      center_module,
      callback => requestAnimationFrame(callback),
      frame_id => cancelAnimationFrame(frame_id),
    )
  }

  useEffect(() => { on_settings_open_change?.(settings_open) }, [settings_open, on_settings_open_change])
  useEffect(() => () => on_settings_open_change?.(false), [on_settings_open_change])
  useEffect(() => { centering_scheduler_ref.current?.set_target(centering_node_id) }, [centering_node_id])
  useEffect(() => () => centering_scheduler_ref.current?.dispose(), [])

  const save_graph_input = async (input: GraphInput) => {
    const current_token = lock_token_ref.current
    if (!current_token) return
    const module_ids = input.modules.map(module => module.id)
    palette_profiles.begin_save(module_ids)
    let saved = false
    try {
      // Include responses received during impact preview, without waiting for any still pending.
      const modules = input.modules.map(module => ({ ...module, settings: palette_profiles.apply(module.id, module.settings) }))
      const saved_input = { ...input, modules }
      await save_workflow_graph(graph.workflow_id, saved_input, current_token)
      const saved_modules = new Map(saved_input.modules.map(module => [module.id, module] as const))
      set_nodes(current_nodes => current_nodes.map(node => {
        const saved_module = saved_modules.get(node.id)
        return saved_module ? { ...node, data: { ...node.data, module: { ...node.data.module, ...saved_module } } } : node
      }))
      set_saved_graph_input(saved_input)
      saved = true
    } finally {
      palette_profiles.finish_save(module_ids, saved)
    }
    set_impact(null)
    set_pending_graph_input(null)
    checkpoint_baselines.current.clear()
    notify(invalid.length > 0 ? 'Gespeichert. Einstellungen prüfen – so lässt sich der Workflow nicht starten' : 'Gespeichert')
    on_saved()
  }

  const save = async () => {
    if (saving || !lock_token_ref.current) return
    const input = current_graph_input
    set_saving(true)
    try {
      const graph_impact = await get_graph_impact(graph.workflow_id, input)
      if (graph_impact.assets > 0) {
        set_impact(graph_impact)
        set_pending_graph_input(input)
        return
      }
      await save_graph_input(input)
    } catch (error) {
      record_lock_loss(error)
      // The request already displays the error.
    } finally {
      set_saving(false)
    }
  }

  const confirm_save = async () => {
    if (!pending_graph_input || saving || !lock_token_ref.current) return
    set_saving(true)
    try {
      await save_graph_input(pending_graph_input)
    } catch (error) {
      record_lock_loss(error)
      // The request already displays the error.
    } finally {
      set_saving(false)
    }
  }

  const close_impact = () => {
    set_impact(null)
    set_pending_graph_input(null)
  }

  const reset = () => {
    palette_profiles.cancel()
    inserted_baselines.current.clear()
    checkpoint_baselines.current.clear()
    const reset_nodes = to_nodes(graph, module_types)
    const reset_locked_ids = locked_ids(reset_nodes)
    locked_module_ids.current = reset_locked_ids
    set_nodes(reset_nodes)
    const reset_edges = lock_edges(to_edges(graph), reset_locked_ids)
    set_edges(reset_edges)
    set_saved_graph_input(to_graph_input(graph.version, reset_nodes, reset_edges))
    set_inspected_id(null)
  }

  const toggle_lock = (module_id: string) => {
    if (!editing) return
    const { ids, locked } = lock_targets(nodes, module_id)
    if (ids.length === 0) return
    const target_ids = new Set(ids)
    const next_locked_ids = new Set(locked_module_ids.current)
    for (const id of ids) {
      if (locked) next_locked_ids.add(id)
      else next_locked_ids.delete(id)
    }
    locked_module_ids.current = next_locked_ids
    set_nodes(current => current.map(node => target_ids.has(node.id)
      ? apply_lock({ ...node, selected: false, data: { ...node.data, module: { ...node.data.module, locked } } })
      : node))
    set_edges(current => lock_edges(current, next_locked_ids))
    if (!locked) set_inspected_id(current => target_ids.has(current ?? '') ? null : current)
  }

  // Each output carries at most one connection, an input accepts many
  const is_valid_connection: IsValidConnection = connection => editing && check_valid_connection(
    connection,
    locked_ids(nodes),
    edges,
    reconnecting_edge_id.current ?? undefined,
  )

  const on_connect = useCallback((connection: Connection) => {
    if (!editing) return
    set_edges(current => addEdge(create_edge(connection), current))
  }, [editing, set_edges])

  const on_reconnect_start = useCallback((_event: ReactMouseEvent, edge: Edge) => {
    if (!editing) return
    reconnecting_edge_id.current = edge.id
  }, [editing])

  const on_reconnect = useCallback((old_edge: Edge, connection: Connection) => {
    if (!editing) return
    const current_edge = edges.find(edge => edge.id === old_edge.id)
    if (!current_edge) return
    const unchanged = current_edge.source === connection.source
      && (current_edge.sourceHandle ?? null) === (connection.sourceHandle ?? null)
      && current_edge.target === connection.target
      && (current_edge.targetHandle ?? null) === (connection.targetHandle ?? null)
    if (unchanged) return
    set_edges(current => {
      const edge = current.find(item => item.id === old_edge.id)
      return edge ? reconnectEdge(edge, connection, current) : current
    })
  }, [editing, edges, set_edges])

  const on_reconnect_end = useCallback((_event: MouseEvent | TouchEvent, edge: Edge, _handle_type: 'source' | 'target', connection_state: FinalConnectionState) => {
    const started_edge_id = reconnecting_edge_id.current
    reconnecting_edge_id.current = null
    if (!editing || started_edge_id !== edge.id || connection_state.isValid === true || !edges.some(item => item.id === edge.id)) return
    set_edges(current => current.filter(item => item.id !== edge.id))
  }, [editing, edges, set_edges])

  const on_before_delete: OnBeforeDelete<ModuleFlowNode, Edge> = async ({ nodes: delete_nodes, edges: delete_edges }) => {
    if (!editing) return false
    const current_locked_ids = locked_ids(nodes)
    const adjacent_to_locked = new Set(edges.flatMap(edge => {
      if (current_locked_ids.has(edge.source)) return [edge.target]
      if (current_locked_ids.has(edge.target)) return [edge.source]
      return []
    }))
    const safe_nodes = delete_nodes.filter(node => !current_locked_ids.has(node.id) && !adjacent_to_locked.has(node.id))
    const safe_edges = delete_edges.filter(edge => !current_locked_ids.has(edge.source) && !current_locked_ids.has(edge.target))
    if (safe_nodes.length !== delete_nodes.length || safe_edges.length !== delete_edges.length) {
      notify('Module mit Verbindung zu gesperrten Modulen werden nicht gelöscht')
    }
    if (safe_nodes.length === 0 && safe_edges.length === 0) return false
    return { nodes: safe_nodes, edges: safe_edges }
  }

  const add_module = (drag_data: ModulePaletteDragData, position: { x: number; y: number }) => {
    const module_type = module_types.find(type => type.id === drag_data.module_type_id)
    if (!module_type) return
    const preset = drag_data.preset
    if (preset && preset.module_type_id !== module_type.id) return
    let module = new_module(module_type, position, palette_index.current++)
    while (nodes.some(node => node.id === module.id)) module = new_module(module_type, position, palette_index.current++)
    module.name = drag_data.module_name
    module.description = drag_data.module_description
    if (preset) module.settings = new_module_settings(module_type.settings, preset)
    inserted_baselines.current.set(module.id, structuredClone(module))
    set_nodes(current => [...current, create_node(module, module_type)])
    if (!Array.isArray(preset?.locked_keys) || !Array.isArray(preset.hidden_keys)) return
    const rule_keys = [...preset.locked_keys, ...preset.hidden_keys]
    if (rule_keys.some(key => typeof key !== 'string')) return
    const skip_keys = new Set(rule_keys)
    palette_profiles.start(module.id, module_type, module.settings, () => {
      const previous_baseline = inserted_baselines.current.get(module.id)
      const profile_settings = palette_profiles.apply(module.id, module.settings)
      update_inserted_baseline(inserted_baselines.current, module.id, () => profile_settings)
      set_nodes(current => current.map(node => {
        if (node.id !== module.id) return node
        const current_module = node.data.module
        const current_baseline = inserted_baselines.current.get(node.id)
        if (previous_baseline && current_baseline && !module_discard_changed(current_module, previous_baseline)) {
          const restored_module = discard_module(current_module, current_baseline)
          return { ...node, data: { ...node.data, module: restored_module } }
        }
        const settings = palette_profiles.apply(node.id, current_module.settings)
        if (settings === current_module.settings) return node
        return { ...node, data: { ...node.data, module: { ...current_module, settings } } }
      }))
    }, skip_keys)
  }

  const on_drop = (event: DragEvent) => {
    event.preventDefault()
    if (!editing) return
    const drag_data = parse_module_palette_drag_data(event.dataTransfer.getData(drag_mime))
    if (!drag_data) return
    add_module(drag_data, screenToFlowPosition({ x: event.clientX, y: event.clientY }))
  }

  const on_add_module = (entry: ModulePaletteEntry) => {
    if (!editing) return
    const drag_data = parse_module_palette_drag_data(module_palette_drag_data(entry))
    const canvas = canvas_ref.current
    if (!drag_data || !canvas) return
    const bounds = canvas.getBoundingClientRect()
    const center = screenToFlowPosition({ x: bounds.left + bounds.width / 2, y: bounds.top + bounds.height / 2 })
    const rects = Array.from(store.getState().nodeLookup.values())
      .filter(node => !node.hidden)
      .map(node => ({
        x: node.internals.positionAbsolute.x,
        y: node.internals.positionAbsolute.y,
        width: node.measured.width ?? 0,
        height: node.measured.height ?? 0,
      }))
    add_module(drag_data, insert_position(center, rects))
  }

  const apply_settings = (module: WorkflowModule) => {
    if (!editing) return
    const node = nodes.find(item => item.id === module.id)
    if (!node) return
    const output_ids = module_outputs(node.data.module_type, module.settings).map(output => output.id)
    set_edges(current => {
      const retained_ids = new Set(prune_connections(current.map(edge => ({
        id: edge.id,
        source_module_id: edge.source,
        source_output_id: edge.sourceHandle ?? '',
      })), module.id, output_ids).map(connection => connection.id))
      return current.filter(edge => retained_ids.has(edge.id))
    })
    set_nodes(current => current.map(item => (item.id === module.id ? { ...item, data: { ...item.data, module } } : item)))
  }

  const checkpoint_settings = (module: WorkflowModule) => {
    if (!editing) return
    const node = nodes.find(item => item.id === module.id)
    if (!node) return
    set_module_checkpoint(checkpoint_baselines.current, module)
  }

  const on_node_click: NodeMouseHandler<ModuleFlowNode> = (_, module_node) => {
    if (!editing) {
      set_nodes(current => current.map(item => ({ ...item, selected: item.id === module_node.id })))
      set_activity_node(module_node.data)
      return
    }
    if (module_node.data.module.locked) {
      set_nodes(current => current.map(item => item.selected ? { ...item, selected: false } : item))
      set_inspected_id(module_node.id)
      return
    }
    set_inspected_id(null)
    set_nodes(current => current.map(item => ({ ...item, selected: item.id === module_node.id })))
  }

  const on_node_double_click: NodeMouseHandler<ModuleFlowNode> = (_, module_node) => {
    if (editing || !can_edit) return
    set_activity_node(null)
    if (mode !== 'edit') mode_change_from_editor.current = true
    on_mode_change('edit')
    if (module_node.data.module.locked) {
      set_nodes(current => current.map(item => item.selected ? { ...item, selected: false } : item))
      set_inspected_id(module_node.id)
      return
    }
    set_inspected_id(null)
    set_nodes(current => current.map(item => ({ ...item, selected: item.id === module_node.id })))
  }

  return (
    <EditorActionsContext.Provider value={{ toggle_lock }}>
      <EditorModeContext.Provider value={mode}>
        <div className="workflow-editor" inert={!visible || undefined}>
          {mode === 'edit' && <EditLockNotice object_type="workflow" object_id={graph.workflow_id} state={lock_state} on_retry={on_lock_retry} />}
          {header_slots.status && createPortal(
            <>
              {dirty && <span className="chip unsaved" title="ungespeichert">ungespeichert</span>}
              {visible && changed_preset_names.length > 0 && <span className="chip" title={`Preset geändert: ${changed_preset_names.join(', ')}`}>Preset geändert: {changed_preset_names.join(', ')}</span>}
              {visible && editing && invalid.length > 0 && (() => {
                const text = `Einstellungen prüfen: ${invalid.map(node => node.data.module.name).join(', ')}`
                return <span className="chip invalid" title={text}>{text}</span>
              })()}
            </>,
            header_slots.status,
          )}
          {header_slots.actions && can_edit && mode === 'edit' && createPortal(
            <>
              <Button label="Speichern" icon="save" primary on_click={save} disabled={settings_open || !editing || !dirty || saving} title={settings_open ? 'Erst Moduleinstellungen schließen' : undefined} />
              <Button label="Verwerfen" icon="undo" on_click={reset} disabled={settings_open || !editing || !dirty} title={settings_open ? 'Erst Moduleinstellungen schließen' : undefined} />
            </>,
            header_slots.actions,
          )}
          <div className="workflow-editor-body">
            {editing && <ModulePalette module_types={module_types} on_add={on_add_module} />}
            <div ref={canvas_ref} className="workflow-editor-canvas" onDragOver={event => { event.preventDefault(); event.dataTransfer.dropEffect = 'move' }} onDrop={editing ? on_drop : undefined}>
              <EdgeBridgeProvider>
                <ReactFlow
                  colorMode="dark"
                  nodes={display_nodes}
                  edges={display_edges}
                  nodeTypes={node_types}
                  onNodesChange={changes => {
                    const filtered_changes = ignore_select_changes(store.getState().userSelectionRect) ? changes.filter(change => change.type !== 'select') : changes
                    const allowed_changes = editing ? filtered_changes : filtered_changes.filter(change => change.type === 'select' || change.type === 'dimensions')
                    const removed_module_ids = new Set<string>()
                    for (const change of allowed_changes) {
                      if (change.type === 'remove') {
                        removed_module_ids.add(change.id)
                        palette_profiles.cancel(change.id)
                      }
                    }
                    if (removed_module_ids.size > 0) {
                      set_edges(current => prune_module_connections(current, removed_module_ids))
                    }
                    on_nodes_change(allowed_changes)
                  }}
                  onEdgesChange={changes => {
                    const persisted_edge_ids = new Set(edges.map(edge => edge.id))
                    const persisted_changes = changes.filter(change => 'id' in change && persisted_edge_ids.has(change.id))
                    const filtered_changes = ignore_select_changes(store.getState().userSelectionRect) ? persisted_changes.filter(change => change.type !== 'select') : persisted_changes
                    const allowed_changes = editing ? filtered_changes : filtered_changes.filter(change => change.type === 'select')
                    on_edges_change(allowed_changes)
                  }}
                  onConnect={on_connect}
                  onReconnectStart={on_reconnect_start}
                  onReconnect={on_reconnect}
                  onReconnectEnd={on_reconnect_end}
                  edgesReconnectable={editing}
                  elevateNodesOnSelect={false}
                  elevateEdgesOnSelect={false}
                  edgeTypes={edge_types}
                  connectionLineComponent={RimConnectionLine}
                  connectionLineContainerStyle={{ zIndex: 0 }}
                  isValidConnection={is_valid_connection}
                  onNodeClick={on_node_click}
                  onNodeDoubleClick={on_node_double_click}
                  onPaneClick={() => {
                    set_nodes(current => current.map(node => node.selected ? { ...node, selected: false } : node))
                    set_inspected_id(null)
                    if (!editing) set_activity_node(null)
                  }}
                  onSelectionChange={({ nodes: selection }) => { if (selection.length > 0) set_inspected_id(null) }}
                  onBeforeDelete={on_before_delete}
                  nodesDraggable={editing}
                  nodesConnectable={editing}
                  edgesFocusable={editing}
                  deleteKeyCode={editing ? ['Delete', 'Backspace'] : null}
                  selectionOnDrag={editing}
                  selectNodesOnDrag={false}
                  panOnDrag={editing ? [1] : true}
                  selectionMode={SelectionMode.Full}
                  zoomOnDoubleClick={false}
                  fitView
                  fitViewOptions={{ padding: 0.25 }}
                  minZoom={min_zoom}
                  maxZoom={max_zoom}
                  proOptions={pro_options}
                >
                  <Background variant={BackgroundVariant.Dots} gap={18} size={1.2} />
                  <Controls showInteractive={false} />
                  <MiniMap<ModuleFlowNode> pannable zoomable nodeColor={minimap_color} nodeBorderRadius={4} />
                </ReactFlow>
              </EdgeBridgeProvider>
            </div>
            {editing && selected_nodes.length === 1 && (
              <ModuleSettingsPanel key={selected_nodes[0].id} data={selected_nodes[0].data} on_change={apply_settings} width={settings_width} on_width_change={width => set_settings_width(clamp_settings_width(width))} on_profile_mask_open_change={on_profile_mask_open_change} can_discard={can_discard_settings} on_discard={discard_settings} on_checkpoint={checkpoint_settings} />
            )}
            {editing && selected_nodes.length === 0 && inspected_node && (
              <ModuleSettingsPanel key={inspected_node.id} data={inspected_node.data} on_change={apply_settings} width={settings_width} on_width_change={width => set_settings_width(clamp_settings_width(width))} on_profile_mask_open_change={on_profile_mask_open_change} can_discard={false} read_only />
            )}
          </div>
        </div>
        <SlidePanel open={impact !== null} title={<><span className="issue-mark"><Icon name="alert" size="md" /></span> Warnung</>} on_close={close_impact}
          actions={[
            { label: 'Abbrechen', icon: 'close', on_click: close_impact, disabled: saving },
            { label: 'Speichern', icon: 'save', primary: true, on_click: confirm_save, disabled: saving || pending_graph_input === null || !editing },
          ]}>
          {impact && impact_lines(impact).map((line, index) => <p key={index}>{line}</p>)}
        </SlidePanel>
        {activity_node && <ModuleActivityPanel key={activity_node.module.id} workflow_id={graph.workflow_id} data={activity_node} on_close={() => set_activity_node(null)} />}
      </EditorModeContext.Provider>
    </EditorActionsContext.Provider>
  )
}

const MemoizedEditor = memo(Editor)

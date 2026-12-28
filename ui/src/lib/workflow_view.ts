import type { TabItem } from '../components/Tabs'
import type { EditorMode } from '../features/workflow-editor/editor_types'

export type WorkflowView = 'monitor' | 'edit' | 'assets'

export function workflow_view_tabs(can_edit: boolean, asset_total?: number): TabItem[] {
  return [
    { id: 'monitor', label: 'Überwachen', icon: 'activity' },
    ...(can_edit ? [{ id: 'edit', label: 'Bearbeiten', icon: 'pencil' }] : []),
    { id: 'assets', label: 'Assets', icon: 'files', count: asset_total },
  ]
}

export function active_view(tab: string, mode: EditorMode): WorkflowView {
  return tab === 'assets' ? 'assets' : mode
}

export function editor_view(tab: string, mode: EditorMode): { visible: boolean; mode: EditorMode } {
  return tab === 'assets' ? { visible: false, mode: 'monitor' } : { visible: true, mode }
}

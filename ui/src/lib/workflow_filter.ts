import type { Workflow } from '../data/types'
// @ts-expect-error Node's test runner requires the explicit TypeScript extension.
import { workflow_state_meta } from '../theme/status.ts'

export type WorkflowFilter = 'all' | 'active' | 'inactive' | 'scheduled' | 'failed' | 'shared'

export function matches_workflow_filter(workflow: Workflow, filter: WorkflowFilter): boolean {
  if (filter === 'all') return true
  if (filter === 'active') {
    const status = workflow_state_meta(workflow).label
    return status === 'aktiv' || status === 'Wird pausiert'
  }
  if (filter === 'inactive') {
    const status = workflow_state_meta(workflow).label
    return status === 'pausiert' || status === 'gestoppt'
  }
  if (filter === 'scheduled') return Boolean(workflow.schedule)
  if (filter === 'failed') return workflow.asset_counts.failed > 0
  return workflow.shared === true
}

export function workflow_filter_items(workflows: Workflow[]): { id: WorkflowFilter; label: string; color: string; count: number }[] {
  const definitions: { id: WorkflowFilter; label: string; color: string }[] = [
    { id: 'all', label: 'Alle', color: 'var(--text-muted)' },
    { id: 'active', label: 'aktiv', color: workflow_state_meta({ active: true, pausing: false, paused: false }).color },
    { id: 'inactive', label: 'nicht aktiv', color: 'var(--status-offline)' },
    { id: 'scheduled', label: 'geplant', color: 'var(--status-pending)' },
    { id: 'failed', label: 'mit Fehlern', color: 'var(--status-failed)' },
    { id: 'shared', label: 'geteilt', color: 'var(--accent)' },
  ]
  return definitions.map(item => ({ ...item, count: workflows.filter(workflow => matches_workflow_filter(workflow, item.id)).length }))
}

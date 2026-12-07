import { notify } from '../components/Toast'
import { set_workflow_active, stop_workflow } from '../data/api'
import type { Workflow } from '../data/types'
import { can_pause_workflow, can_start_workflow, can_stop_workflow, workflow_action_message } from './workflow_control'
import { split_startable } from './workflow_issues'

export function name_taken(workflows: Workflow[], name: string, own_id: string | null): boolean {
  const normalized_name = name.trim().toLowerCase()
  return normalized_name !== '' && workflows.some(workflow =>
    workflow.id !== own_id && workflow.name.trim().toLowerCase() === normalized_name,
  )
}

export async function set_workflows_active(workflows: Workflow[], active: boolean): Promise<number> {
  const targets = active
    ? split_startable(workflows).startable.filter(can_start_workflow)
    : workflows.filter(can_pause_workflow)
  let completed = 0
  let pausing = false

  for (const workflow of targets) {
    const updated = await set_workflow_active(workflow.id, active)
    completed += 1
    pausing ||= !active && updated.pausing
  }

  if (completed > 0) notify(workflow_action_message(active ? 'start' : 'pause', completed, pausing))
  return completed
}

export async function stop_workflows(workflows: Workflow[]): Promise<number> {
  const targets = workflows.filter(can_stop_workflow)
  let completed = 0

  for (const workflow of targets) {
    await stop_workflow(workflow.id)
    completed += 1
  }

  if (completed > 0) notify(workflow_action_message('stop', completed))
  return completed
}

import type { Workflow } from '../data/types'

export const can_start_workflow = (workflow: Pick<Workflow, 'active'>): boolean => !workflow.active

export const can_pause_workflow = (workflow: Pick<Workflow, 'active'>): boolean => workflow.active

export const can_stop_workflow = (workflow: Pick<Workflow, 'active' | 'pausing' | 'paused'>): boolean =>
  workflow.active || workflow.pausing || workflow.paused

export const open_asset_count = (workflows: Pick<Workflow, 'asset_counts'>[]): number =>
  workflows.reduce((total, workflow) => {
    const counts = workflow.asset_counts
    return total + counts.pending + counts.in_progress + counts.on_hold
  }, 0)

export const workflow_cancel_action_label = 'Abbrechen'
export const workflow_cancel_action_icon = 'jobs-cancel-red'
export const workflow_cancel_back_label = 'Zurück'

export const workflow_cancel_confirm_label = (count: number): string =>
  count === 1 ? 'Workflow abbrechen' : 'Workflows abbrechen'

export const stop_panel_title = (count: number): string =>
  count === 1 ? 'Workflow abbrechen?' : 'Workflows abbrechen?'

export const stop_confirm_text = (count: number): string =>
  count === 1
    ? '1 Asset wird sofort abgebrochen und muss dem Workflow neu zugeführt werden.'
    : `${count} Assets werden sofort abgebrochen und müssen dem Workflow neu zugeführt werden.`

export const workflow_action_message = (action: 'start' | 'pause' | 'stop', count: number, pausing = false): string => {
  if (action === 'start') return count === 1 ? 'Workflow gestartet' : `${count} Workflows gestartet`
  if (action === 'pause') {
    if (count === 1) return pausing ? 'Workflow wird pausiert' : 'Workflow pausiert'
    return `${count} Workflows pausiert`
  }
  return count === 1 ? 'Workflow abgebrochen' : `${count} Workflows abgebrochen`
}

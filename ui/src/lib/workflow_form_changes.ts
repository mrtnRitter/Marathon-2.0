import type { Workflow, WorkflowInput } from '../data/types'

export function workflow_form_changed(form: WorkflowInput, workflow: Workflow): boolean {
  const schedule_changed = form.schedule === null
    ? workflow.schedule != null
    : workflow.schedule == null
      || form.schedule.every !== workflow.schedule.every
      || form.schedule.unit !== workflow.schedule.unit
      || form.schedule.start !== workflow.schedule.start

  return form.name !== workflow.name || form.description !== workflow.description || schedule_changed
}

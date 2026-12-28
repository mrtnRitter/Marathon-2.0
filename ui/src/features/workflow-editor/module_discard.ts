import type { WorkflowModule } from '../../data/types'
// @ts-expect-error Node's native TypeScript loader needs the explicit extension.
import { settings_equal_without_layout } from '../../lib/presets.ts'

/** Finds the checkpoint, persisted module baseline, or original state of an inserted module. */
export function module_baseline(
  saved_modules: readonly WorkflowModule[],
  inserted: ReadonlyMap<string, WorkflowModule>,
  module_id: string,
  checkpoints: ReadonlyMap<string, WorkflowModule> = new Map(),
): WorkflowModule | null {
  return checkpoints.get(module_id) ?? saved_modules.find(module => module.id === module_id) ?? inserted.get(module_id) ?? null
}

/** Stores a copy of a module as its settings discard checkpoint. */
export function set_module_checkpoint(checkpoints: Map<string, WorkflowModule>, module: WorkflowModule): void {
  checkpoints.set(module.id, structuredClone(module))
}

/** Applies late profile revisions to an inserted module baseline when it still exists. */
export function update_inserted_baseline(
  inserted: Map<string, WorkflowModule>,
  module_id: string,
  apply_settings: (settings: WorkflowModule['settings']) => WorkflowModule['settings'],
): void {
  const baseline = inserted.get(module_id)
  if (!baseline) return
  inserted.set(module_id, { ...baseline, settings: apply_settings(baseline.settings) })
}

/** Checks whether user-editable module settings or metadata differ from a baseline. */
export function module_discard_changed(current: WorkflowModule, baseline: WorkflowModule): boolean {
  return !settings_equal_without_layout(current.settings, baseline.settings)
    || current.name !== baseline.name
    || (current.description ?? '') !== (baseline.description ?? '')
}

/** Restores saved module content while retaining its current canvas state. */
export function discard_module(current: WorkflowModule, baseline: WorkflowModule): WorkflowModule {
  return {
    ...current,
    settings: structuredClone(baseline.settings),
    name: baseline.name,
    description: baseline.description,
    preset: baseline.preset,
  }
}

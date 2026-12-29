import type { AvailabilityConfig, PathMapping, Worker, WorkerInput } from '../data/types'
// @ts-expect-error Node's native TypeScript loader needs the explicit file extension.
import { shown_skills } from './skills.ts'
// @ts-expect-error Node's native TypeScript loader needs the explicit file extension.
import { path_mappings_changed } from './worker_path_mappings.ts'

export type WorkerForm = WorkerInput & { availability_config: AvailabilityConfig }

export function worker_form_changed(
  form: WorkerForm,
  editing_worker: Worker,
  initial_path_mappings: PathMapping[],
  path_mappings: PathMapping[],
): boolean {
  return form.name !== editing_worker.name
    || JSON.stringify(form.skills) !== JSON.stringify(shown_skills(editing_worker.skills, editing_worker.capabilities))
    || JSON.stringify(form.availability_config) !== JSON.stringify(editing_worker.availability_config)
    || path_mappings_changed(initial_path_mappings, path_mappings)
}

export type PathLocation = 'network' | 'local'
export interface PathRef { location: PathLocation; worker_id: string | null; path: string }
export type MappedDrive = { drive: string; unc: string }

/** Classifies UNC paths as network paths and all other paths as local. */
export function path_location(path: string): PathLocation {
  return path.trim().startsWith('\\\\') ? 'network' : 'local'
}

/** Converts legacy strings and path objects to the current path reference shape. */
export function to_path_ref(value: unknown): PathRef {
  if (typeof value === 'string') return { location: path_location(value), worker_id: null, path: value }
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    return { location: 'local', worker_id: null, path: '' }
  }
  const candidate = value as Record<string, unknown>
  if (typeof candidate.path !== 'string') return { location: 'local', worker_id: null, path: '' }
  const location = path_location(candidate.path)
  const worker_id = location === 'local' && typeof candidate.worker_id === 'string' && candidate.worker_id.length > 0
    ? candidate.worker_id
    : null
  return { location, worker_id, path: candidate.path }
}

/** Converts typed input to a path reference without associating a worker. */
export function typed_path_ref(text: string): PathRef {
  return to_path_ref(text)
}

/** Translates a mapped drive path to its UNC equivalent, or returns null. */
export function translate_mapped(path: string, mapped: MappedDrive[]): string | null {
  for (const mapping of mapped) {
    if (path.slice(0, 2).toLocaleLowerCase('en-US') !== mapping.drive.toLocaleLowerCase('en-US') || path[2] !== '\\') continue
    const unc = mapping.unc.replace(/\\+$/, '')
    const remainder = path.slice(3)
    return remainder ? `${unc}\\${remainder}` : unc
  }
  return null
}

/** Builds a path reference selected from a worker, translating mapped drives when possible. */
export function selected_path_ref(
  path: string,
  worker?: { worker_id: string },
  mapped: MappedDrive[] = [],
): PathRef {
  if (path_location(path) === 'network') return typed_path_ref(path)
  if (worker) {
    const unc_path = translate_mapped(path, mapped)
    if (unc_path !== null) return { location: 'network', worker_id: null, path: unc_path }
    return { location: 'local', worker_id: worker.worker_id, path }
  }
  return typed_path_ref(path)
}

/** Returns the worker chip label for a local path, or null for network paths. */
export function path_chip(ref: PathRef, worker_names: Record<string, string>): string | null {
  if (ref.location === 'network') return null
  if (ref.worker_id === null) return '[Kein Rechner]'
  if (!Object.prototype.hasOwnProperty.call(worker_names, ref.worker_id)) return '[Unbekannter Rechner]'
  return `[${worker_names[ref.worker_id]}]`
}

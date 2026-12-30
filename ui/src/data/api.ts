import { get_local_presence_headers } from './local_worker'
// Single data access point for all pages; talks to the server API.
import { notify } from '../components/Toast'
import { activity_query, default_activity_windows, type ActivityWindows } from '../lib/activity_rates'
import type { AccessShares, Asset, AssetDetail, AssetStatus, AuthUser, ClientHints, AvailabilityConfig, BackupRestoreCheck, BackupRestoreInput, BackupSettings, BackupStatus, ClientInfo, DashboardData, EntryListing, EditLock, EditLockStatus, GraphImpact, GraphInput, Health, JobStatusReport, ModuleActivity, ModuleNotice, ModuleType, NoticeModuleInput, ObjectEvent, ObjectType, PathMapping, Preset, PresetRevision, Profile, ProfileRef, FieldValue, ReprocessResult, Settings, SettingsInput, FileServerCheckInput, FileServerCheckResult, ShareAccess, SmtpSettings, SmtpSettingsInput, MailSettings, Microsoft365Settings, Microsoft365SettingsInput, Notices, TrashItem, UpdateStatus, UserDirectoryEntry, UserRecord, UserSession, UserRole, UserChanges, InvitationResult, BugReportInput, BugReportStatus, Worker, WorkerInput, WorkerPathMappings, Workflow, WorkflowGraph, WorkflowInput, WorkflowProgress } from './types'

export type LocalPathCheck = { module_id: string; key: string; path: string; status: 'ok' | 'missing' | 'error'; message: string | null }
export type BindLocalWorkerResult = { graph: WorkflowGraph; checks: LocalPathCheck[] }

export class ApiError extends Error {
  readonly status: number
  readonly detail: string
  readonly errors: Record<string, string>

  constructor(status: number, detail: string, errors: Record<string, string> = {}) {
    super(detail)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
    this.errors = errors
  }
}

const api_base = '/api/v1'
let login_redirect_started = false

async function request<T>(path: string, options: { method?: 'GET' | 'POST' | 'PUT' | 'DELETE'; body?: unknown; allow_404?: boolean; quiet?: boolean; headers?: Record<string, string>; signal?: AbortSignal; deadline_signal?: AbortSignal } = {}): Promise<T | null> {
  const { method = 'GET', body, allow_404 = false, quiet = false, headers: extra_headers, deadline_signal, signal = deadline_signal } = options
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  Object.assign(headers, extra_headers)

  let response: Response
  try {
    response = await fetch(`${api_base}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: deadline_signal ?? (signal ? AbortSignal.any([AbortSignal.timeout(15_000), signal]) : AbortSignal.timeout(15_000)),
    })
  } catch {
    if (!quiet && !signal?.aborted) notify('Server nicht erreichbar')
    throw new Error('Server nicht erreichbar')
  }

  if (signal?.aborted) throw new DOMException('Abgebrochen', 'AbortError')
  if (response.status === 404 && allow_404) return null
  const should_redirect_to_login = response.status === 401
    && !['/auth/admin-code', '/auth/request-code', '/auth/confirm'].includes(path.split('?')[0])
    && window.location.pathname !== '/login'
  if (should_redirect_to_login && !login_redirect_started) {
    login_redirect_started = true
    const next = `${window.location.pathname}${window.location.search}`
    window.location.assign(`/login?next=${encodeURIComponent(next)}`)
  }
  if (response.status === 204) return null
  if (!response.ok) {
    let detail = response.statusText
    let errors: Record<string, string> = {}
    try {
      const response_body = await response.json() as { detail?: unknown; errors?: unknown }
      if (typeof response_body.detail === 'string') detail = response_body.detail
      if (response_body.errors && typeof response_body.errors === 'object' && !Array.isArray(response_body.errors)) {
        errors = Object.fromEntries(Object.entries(response_body.errors).filter((item): item is [string, string] => typeof item[1] === 'string'))
      }
    } catch {}
    signal?.throwIfAborted()
    if (!quiet && !should_redirect_to_login) notify(detail)
    throw new ApiError(response.status, detail, errors)
  }
  return await response.json() as T
}

export async function get_health(): Promise<Health | null> {
  return request<Health>('/health', { quiet: true })
}

export const request_auth_code = (email: string): Promise<{ detail: string }> =>
  request<{ detail: string }>('/auth/request-code', { method: 'POST', body: { email }, quiet: true }).then(data => data!)

export const confirm_auth_code = (email: string, code: string, client_hints?: ClientHints | null): Promise<AuthUser> =>
  request<AuthUser>('/auth/confirm', { method: 'POST', body: { email, code, ...(client_hints == null ? {} : { client_hints }) }, quiet: true }).then(data => data!)

export const confirm_admin_code = (code: string, client_hints?: ClientHints | null): Promise<AuthUser> =>
  request<AuthUser>('/auth/admin-code', { method: 'POST', body: { code, ...(client_hints == null ? {} : { client_hints }) }, quiet: true }).then(data => data!)

export const get_auth_me = (): Promise<AuthUser> =>
  request<AuthUser>('/auth/me', { quiet: true }).then(data => data!)

export const set_own_name = (name: string): Promise<AuthUser> =>
  request<AuthUser>('/auth/me', { method: 'PUT', body: { name } }).then(data => data!)

export async function logout(): Promise<void> {
  await request<null>('/auth/logout', { method: 'POST' })
}

export const get_users = (): Promise<UserRecord[]> => request<UserRecord[]>('/users').then(data => data!)

export const get_trash = (): Promise<TrashItem[]> => request<TrashItem[]>('/trash').then(data => data!)

export const restore_trash_item = (type: TrashItem['type'], id: string): Promise<{ id: string; name: string }> =>
  request<{ id: string; name: string }>(`/trash/${encodeURIComponent(type)}/${encodeURIComponent(id)}/restore`, { method: 'POST' }).then(data => data!)

export const purge_trash_item = (type: TrashItem['type'], id: string): Promise<{ id: string; name: string }> =>
  request<{ id: string; name: string }>(`/trash/${encodeURIComponent(type)}/${encodeURIComponent(id)}`, { method: 'DELETE' }).then(data => data!)

export const get_user_directory = (signal?: AbortSignal): Promise<UserDirectoryEntry[]> =>
  request<UserDirectoryEntry[]>('/users/directory', { signal }).then(data => data!)

export const update_user = (id: string, changes: UserChanges): Promise<UserRecord> =>
  request<UserRecord>(`/users/${encodeURIComponent(id)}`, { method: 'PUT', body: changes }).then(data => data!)

export const update_user_role = async (id: string, role: UserRole): Promise<void> => {
  await update_user(id, { role })
}

export const invite_users = (emails: string): Promise<InvitationResult> =>
  request<InvitationResult>('/users/invitations', { method: 'POST', body: { emails } }).then(data => data!)

export async function delete_user(id: string): Promise<void> {
  await request<null>(`/users/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export const get_user_sessions = (id: string): Promise<UserSession[]> =>
  request<UserSession[]>(`/users/${encodeURIComponent(id)}/sessions`).then(data => data!)

export async function delete_user_session(id: string, session_id: string): Promise<void> {
  await request<null>(`/users/${encodeURIComponent(id)}/sessions/${encodeURIComponent(session_id)}`, { method: 'DELETE' })
}

export async function delete_user_sessions(id: string): Promise<void> {
  await request<null>(`/users/${encodeURIComponent(id)}/sessions`, { method: 'DELETE' })
}

export async function unlock_user(id: string): Promise<void> {
  await request<null>(`/users/${encodeURIComponent(id)}/lock`, { method: 'DELETE' })
}

export const get_update = (quiet = false): Promise<UpdateStatus> =>
  request<UpdateStatus>('/update', { quiet }).then(data => data!)

export async function upload_update(file: File, signal?: AbortSignal): Promise<UpdateStatus> {
  let response: Response
  try {
    response = await fetch(`${api_base}/update`, {
      method: 'POST',
      headers: { Accept: 'application/json', 'Content-Type': 'application/octet-stream' },
      body: file,
      signal: signal ? AbortSignal.any([AbortSignal.timeout(600_000), signal]) : AbortSignal.timeout(600_000),
    })
  } catch (error) {
    if (signal?.aborted) throw error
    notify('Server nicht erreichbar')
    throw new Error('Server nicht erreichbar')
  }

  const should_redirect_to_login = response.status === 401
    && window.location.pathname !== '/login'
  if (should_redirect_to_login && !login_redirect_started) {
    login_redirect_started = true
    const next = `${window.location.pathname}${window.location.search}`
    window.location.assign(`/login?next=${encodeURIComponent(next)}`)
  }
  if (!response.ok) {
    let detail = response.statusText
    try {
      const response_body = await response.json() as { detail?: unknown }
      if (typeof response_body.detail === 'string') detail = response_body.detail
    } catch {}
    if (!should_redirect_to_login) notify(detail)
    throw new ApiError(response.status, detail)
  }
  return await response.json() as UpdateStatus
}

export const cancel_update = (): Promise<UpdateStatus> =>
  request<UpdateStatus>('/update', { method: 'DELETE' }).then(data => data!)

export const get_backup = (quiet = false, signal?: AbortSignal): Promise<BackupStatus> =>
  request<BackupStatus>('/backup', { quiet, signal }).then(data => data!)

export const save_backup_settings = (input: BackupSettings): Promise<BackupStatus> =>
  request<BackupStatus>('/backup/settings', { method: 'PUT', body: input }).then(data => data!)

export const set_backup_password = (password: string): Promise<BackupStatus> =>
  request<BackupStatus>('/backup/password', { method: 'PUT', body: { password } }).then(data => data!)

export const remove_backup_password = (): Promise<BackupStatus> =>
  request<BackupStatus>('/backup/password', { method: 'DELETE' }).then(data => data!)

export const check_restore_backup = (path: string, signal?: AbortSignal): Promise<BackupRestoreCheck> =>
  request<BackupRestoreCheck>('/backup/restore/check', { method: 'POST', body: { path }, quiet: true, signal }).then(data => data!)

export const run_backup = (): Promise<BackupStatus> =>
  request<BackupStatus>('/backup/run', { method: 'POST' }).then(data => data!)

export const restore_backup = (input: BackupRestoreInput): Promise<BackupStatus> =>
  request<BackupStatus>('/backup/restore', { method: 'POST', body: input }).then(data => data!)

export async function restart_server(): Promise<void> {
  await request<{ detail: string }>('/server/restart', { method: 'POST' })
}

export const get_workflows = (): Promise<Workflow[]> => request<Workflow[]>('/workflows').then(data => data!)

export const set_workflow_active = (id: string, active: boolean): Promise<Workflow> =>
  request<Workflow>(`/workflows/${encodeURIComponent(id)}/active`, { method: 'PUT', body: { active } }).then(data => data!)

export function stop_workflow(id: string): Promise<Workflow> {
  return request<Workflow>(`/workflows/${encodeURIComponent(id)}/stop`, { method: 'POST' }).then(data => data!)
}

export const get_workflow = (id: string): Promise<Workflow | null> =>
  request<Workflow>(`/workflows/${encodeURIComponent(id)}`, { allow_404: true })

export function get_access_shares(type: ObjectType, id: string, signal?: AbortSignal): Promise<AccessShares> {
  return request<AccessShares>(`/access/${type}/${encodeURIComponent(id)}/shares`, { signal }).then(data => data!)
}

export function set_access_shares(
  type: ObjectType, id: string, shares: { user_id: string | null; access: ShareAccess }[],
  options?: { signal?: AbortSignal },
): Promise<AccessShares> {
  const signal = options?.signal
  return request<AccessShares>(`/access/${type}/${encodeURIComponent(id)}/shares`, {
    method: 'PUT', body: { shares }, signal, deadline_signal: signal,
  }).then(data => data!)
}

export type BatchShareBody = {
  objects: { object_type: 'preset' | 'profile'; object_id: string }[]
  set: { user_id: string | null; access: 'use' }[]
  remove: (string | null)[]
}

export type ShareImpact = {
  workflow_shares: { workflow_id: string; workflow_name: string; user_id: string | null; display_name: string }[]
}

export const batch_access_shares = (
  body: BatchShareBody,
  signal?: AbortSignal,
): Promise<{ objects: AccessShares[] }> => request<{ objects: AccessShares[] }>('/access/shares/batch', {
  method: 'POST', body, signal, deadline_signal: signal,
}).then(data => data!)

export async function post_share_impact(
  body: BatchShareBody & { owner_user_id?: string },
  signal?: AbortSignal,
): Promise<ShareImpact> {
  return request<ShareImpact>('/access/shares/impact', {
    method: 'POST', body, signal, deadline_signal: signal,
  }).then(data => data!)
}

export const set_access_owner = (type: ObjectType, id: string, user_id: string | null, signal?: AbortSignal): Promise<AccessShares> =>
  request<AccessShares>(`/access/${type}/${encodeURIComponent(id)}/owner`, {
    method: 'PUT', body: { user_id }, signal, deadline_signal: signal,
  }).then(data => data!)

export const get_access_events = (type: ObjectType, id: string): Promise<ObjectEvent[]> =>
  request<{ events: ObjectEvent[] }>(`/access/${type}/${encodeURIComponent(id)}/events`).then(data => data!.events)

export const acquire_edit_lock = (type: ObjectType, id: string, token?: string): Promise<EditLock> =>
  request<EditLock>(`/access/${type}/${encodeURIComponent(id)}/lock`, {
    method: 'POST',
    quiet: true,
    ...(token ? { headers: { 'X-Edit-Lock': token } } : {}),
  }).then(data => data!)

export const get_edit_lock = (type: ObjectType, id: string): Promise<EditLockStatus> =>
  request<EditLockStatus>(`/access/${type}/${encodeURIComponent(id)}/lock`).then(data => data!)

export async function release_edit_lock(type: ObjectType, id: string, token: string): Promise<void> {
  await request<null>(`/access/${type}/${encodeURIComponent(id)}/lock`, {
    method: 'DELETE',
    quiet: true,
    headers: { 'X-Edit-Lock': token },
  })
}

export async function break_edit_lock(type: ObjectType, id: string): Promise<void> {
  await request<null>(`/access/${type}/${encodeURIComponent(id)}/lock?force=true`, { method: 'DELETE' })
}

export const get_workflow_graph = (id: string, options: { quiet?: boolean } = {}): Promise<WorkflowGraph | null> => request<WorkflowGraph>(`/workflows/${encodeURIComponent(id)}/graph`, { allow_404: true, quiet: options.quiet })

export const get_workflow_progress = (workflow_id: string, signal?: AbortSignal): Promise<WorkflowProgress> =>
  request<WorkflowProgress>('/workflows/' + encodeURIComponent(workflow_id) + '/progress', { quiet: true, signal }).then(data => data!)

export const bind_local_worker = (workflow_id: string, worker_id: string): Promise<BindLocalWorkerResult> =>
  request<BindLocalWorkerResult>(`/workflows/${encodeURIComponent(workflow_id)}/bind-local-worker`, {
    method: 'POST',
    body: { worker_id },
    headers: get_local_presence_headers(),
    quiet: true,
  }).then(data => data!)

export const get_module_types = (): Promise<ModuleType[]> => request<ModuleType[]>('/module-types').then(data => data!)

export const list_presets = (module_type_id?: string): Promise<Preset[]> => {
  const query = module_type_id === undefined ? '' : `?module_type_id=${encodeURIComponent(module_type_id)}`
  return request<{ presets: Preset[] }>(`/presets${query}`).then(data => data!.presets)
}

export const get_presets = (): Promise<Preset[]> => list_presets()

export const list_profiles = (module_type_id?: string): Promise<Profile[]> => {
  const query = module_type_id === undefined ? '' : `?module_type_id=${encodeURIComponent(module_type_id)}`
  return request<{ profiles: Profile[] }>(`/profiles${query}`).then(data => data!.profiles)
}

/** Load profile metadata, optionally without notifications and with caller cancellation. */
export const get_profile_refs = async (
  ids: string[], options: { quiet?: boolean; signal?: AbortSignal } = {},
): Promise<Record<string, ProfileRef>> => {
  if (ids.length === 0) return {}
  const query = new URLSearchParams({ ids: ids.join(',') })
  return request<{ refs: Record<string, ProfileRef> }>(`/profiles/refs?${query}`, options).then(data => data!.refs)
}

export type CreateProfileInput = { module_type_id: string; kind: string; name: string; values: Record<string, unknown> }
export type UpdateProfileInput = { name: string; values: Record<string, unknown> }

/** Validate profile values without saving or displaying a request notification. */
export function validate_profile_values(body: { module_type_id: string; kind: string; values: Record<string, unknown> }, signal?: AbortSignal): Promise<Record<string, string>> {
  return request<{ errors: Record<string, string> }>('/profiles/validate', { method: 'POST', body, quiet: true, signal }).then(data => data!.errors)
}

export const create_profile = (body: CreateProfileInput, signal?: AbortSignal): Promise<Profile> =>
  request<Profile>('/profiles', { method: 'POST', body, quiet: true, deadline_signal: signal }).then(data => data!)

export const update_profile = (id: string, body: UpdateProfileInput, signal?: AbortSignal): Promise<Profile> =>
  request<Profile>(`/profiles/${encodeURIComponent(id)}`, { method: 'PUT', body, quiet: true, deadline_signal: signal }).then(data => data!)

export const delete_profile = async (id: string): Promise<void> => {
  await request<null>(`/profiles/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export const get_profile_revision = (id: string, revision: number, signal?: AbortSignal, quiet = false): Promise<{ profile_id: string; revision: number; name: string; values: Record<string, unknown> }> =>
  request<{ profile_id: string; revision: number; name: string; values: Record<string, unknown> }>(`/profiles/${encodeURIComponent(id)}/revisions/${revision}`, { deadline_signal: signal, quiet }).then(data => data!)

export const get_preset_shares = (id: string, signal?: AbortSignal): Promise<AccessShares> => get_access_shares('preset' as ObjectType, id, signal)

export const set_preset_shares = (id: string, shares: { user_id: string | null; access: 'use' }[]): Promise<AccessShares> =>
  set_access_shares('preset' as ObjectType, id, shares)

export type CreatePresetInput = {
  name: string
  description: string
  module_type_id?: string | null
  base_preset_id?: string
  settings?: Record<string, FieldValue>
  locked_keys?: string[]
  hidden_keys?: string[]
}

export function create_preset(body: CreatePresetInput, signal?: AbortSignal): Promise<Preset>
export function create_preset(name: string, description: string): Promise<Preset>
export function create_preset(body_or_name: CreatePresetInput | string, description_or_signal?: string | AbortSignal): Promise<Preset> {
  const description = typeof description_or_signal === 'string' ? description_or_signal : ''
  const body = typeof body_or_name === 'string' ? { name: body_or_name, description } : body_or_name
  const signal = typeof body_or_name !== 'string' && typeof description_or_signal !== 'string' ? description_or_signal : undefined
  return request<Preset>('/presets', { method: 'POST', body, quiet: true, signal, deadline_signal: signal }).then(data => data!)
}

export const update_preset = (id: string, body: {
  name: string
  description: string
  settings: Record<string, FieldValue>
  locked_keys: string[]
  hidden_keys?: string[]
}, signal?: AbortSignal): Promise<Preset> =>
  request<Preset>(`/presets/${encodeURIComponent(id)}`, { method: 'PUT', body, quiet: true, signal, deadline_signal: signal }).then(data => data!)

export const delete_preset = async (id: string): Promise<void> => {
  await request<null>(`/presets/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

/** Load a preset revision; with a caller-owned deadline, the caller presents errors. */
export const get_preset_revision = (
  id: string, revision: number, options?: { signal?: AbortSignal; deadline_signal?: AbortSignal },
): Promise<PresetRevision> =>
  request<PresetRevision>(`/presets/${encodeURIComponent(id)}/revisions/${revision}`, { ...options, quiet: Boolean(options?.deadline_signal) }).then(data => data!)

export const find_preset_revision = (id: string, revision: number, signal?: AbortSignal): Promise<PresetRevision | null> =>
  request<PresetRevision>(`/presets/${encodeURIComponent(id)}/revisions/${revision}`, { signal, allow_404: true })

export const list_entries = (path: string, include_files = true, signal?: AbortSignal): Promise<EntryListing> =>
  request<EntryListing>(`/fs/entries?path=${encodeURIComponent(path)}&include_files=${include_files}`, { quiet: true, signal }).then(data => data!)

export const get_module_activity = (workflow_id: string, module_id: string, windows: ActivityWindows = default_activity_windows): Promise<ModuleActivity> =>
  request<ModuleActivity>(`/workflows/${encodeURIComponent(workflow_id)}/modules/${encodeURIComponent(module_id)}/activity${activity_query(windows)}`).then(data => data!)

export const reprocess_assets = (asset_ids: string[], target_workflow_id: string | null): Promise<ReprocessResult> =>
  request<ReprocessResult>('/assets/reprocess', { method: 'POST', body: { asset_ids, target_workflow_id } }).then(data => data!)

export function get_assets(filter: { workflow_id?: string; status?: AssetStatus } = {}): Promise<Asset[]> {
  const params = new URLSearchParams()
  if (filter.workflow_id) params.set('workflow_id', filter.workflow_id)
  if (filter.status) params.set('status', filter.status)
  const query = params.toString()
  return request<Asset[]>(`/assets${query ? `?${query}` : ''}`).then(data => data!)
}

export function get_asset_detail(id: string): Promise<AssetDetail | null> {
  return request<AssetDetail>(`/assets/${encodeURIComponent(id)}`, { allow_404: true })
}

export const get_worker_path_mappings = (id: string): Promise<WorkerPathMappings> =>
  request<WorkerPathMappings>(`/workers/${encodeURIComponent(id)}/path-mappings`).then(data => data!)

export const update_worker_path_mappings = (id: string, mappings: PathMapping[]): Promise<WorkerPathMappings> =>
  request<WorkerPathMappings>(`/workers/${encodeURIComponent(id)}/path-mappings`, { method: 'PUT', body: { mappings } }).then(data => data!)

export const get_workers = (): Promise<Worker[]> => request<Worker[]>('/workers').then(data => data!)

export const update_worker = (id: string, input: WorkerInput): Promise<Worker> =>
  request<Worker>(`/workers/${encodeURIComponent(id)}`, { method: 'PUT', body: input }).then(data => data!)

export const start_worker = (id: string): Promise<Worker> =>
  request<Worker>(`/workers/${encodeURIComponent(id)}/start`, { method: 'POST' }).then(data => data!)

export const stop_drain_worker = (id: string): Promise<Worker> =>
  request<Worker>(`/workers/${encodeURIComponent(id)}/stop-drain`, { method: 'POST' }).then(data => data!)

export const stop_now_worker = (id: string): Promise<Worker> =>
  request<Worker>(`/workers/${encodeURIComponent(id)}/stop-now`, { method: 'POST' }).then(data => data!)

export const approve_worker = (id: string): Promise<Worker> =>
  request<Worker>(`/workers/${encodeURIComponent(id)}/approve`, { method: 'POST' }).then(data => data!)

export async function delete_worker(id: string): Promise<void> {
  await request<{ ok: true }>(`/workers/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export const update_worker_availability = (id: string, config: AvailabilityConfig): Promise<Worker> =>
  request<Worker>(`/workers/${encodeURIComponent(id)}/availability`, { method: 'PUT', body: config }).then(data => data!)

export const get_client_info = (): Promise<ClientInfo> => request<ClientInfo>('/client').then(data => data!)

export const client_download_url = `${api_base}/client/download`

export const get_settings = (): Promise<Settings> => request<Settings>('/settings').then(data => data!)

export const save_settings = (input: SettingsInput): Promise<Settings> =>
  request<Settings>('/settings', { method: 'PUT', body: input }).then(data => data!)

export async function check_file_server(input: FileServerCheckInput, signal?: AbortSignal): Promise<FileServerCheckResult> {
  try {
    const result = await request<FileServerCheckResult>('/settings/file-servers/check', { method: 'POST', body: input, quiet: true, signal })
    return result ?? { reachable: false, detail: 'Prüfung fehlgeschlagen' }
  } catch (error) {
    return { reachable: false, detail: error instanceof ApiError ? error.detail : 'Prüfung fehlgeschlagen' }
  }
}

export const get_smtp_settings = (): Promise<SmtpSettings> =>
  request<SmtpSettings>('/settings/smtp').then(data => data!)

export const save_smtp_settings = (input: SmtpSettingsInput): Promise<SmtpSettings> =>
  request<SmtpSettings>('/settings/smtp', { method: 'PUT', body: input }).then(data => data!)

export const send_smtp_test = (address: string): Promise<{ detail: string }> =>
  request<{ detail: string }>('/settings/smtp/test', { method: 'POST', body: { address } }).then(data => data!)

export const get_mail_settings = (): Promise<MailSettings> =>
  request<MailSettings>('/settings/mail').then(data => data!)

export const save_mail_settings = (input: MailSettings): Promise<MailSettings> =>
  request<MailSettings>('/settings/mail', { method: 'PUT', body: input }).then(data => data!)

export const get_microsoft365_settings = (): Promise<Microsoft365Settings> =>
  request<Microsoft365Settings>('/settings/microsoft365').then(data => data!)

export const save_microsoft365_settings = (input: Microsoft365SettingsInput): Promise<Microsoft365Settings> =>
  request<Microsoft365Settings>('/settings/microsoft365', { method: 'PUT', body: input }).then(data => data!)

export const disconnect_microsoft365 = async (): Promise<void> => {
  await request<null>('/settings/microsoft365/connection', { method: 'DELETE' })
}

export const generate_microsoft365_certificate = (years: 1 | 2 | 3): Promise<Microsoft365Settings> =>
  request<Microsoft365Settings>('/settings/microsoft365/certificate', { method: 'POST', body: { years } }).then(data => data!)

export const activate_microsoft365_certificate = (): Promise<Microsoft365Settings> =>
  request<Microsoft365Settings>('/settings/microsoft365/certificate/activate', { method: 'POST' }).then(data => data!)

export const delete_microsoft365_certificate = (slot: 'active' | 'pending'): Promise<Microsoft365Settings> =>
  request<Microsoft365Settings>(`/settings/microsoft365/certificate?slot=${slot}`, { method: 'DELETE' }).then(data => data!)

export function microsoft365_certificate_url(slot: 'active' | 'pending'): string {
  return `${api_base}/settings/microsoft365/certificate?slot=${slot}`
}

export const microsoft365_connect_url = `${api_base}/settings/microsoft365/connect`

export const get_notices = (): Promise<Notices> =>
  request<Notices>('/notices', { quiet: true }).then(data => data!)

export const get_dashboard = (): Promise<DashboardData> => request<DashboardData>('/dashboard').then(data => data!)

export function get_job_status_report(filter: { start: string; end: string; workflow_id?: string }): Promise<JobStatusReport> {
  const params = new URLSearchParams({ start: filter.start, end: filter.end })
  if (filter.workflow_id) params.set('workflow_id', filter.workflow_id)
  return request<JobStatusReport>(`/reports/job-status?${params}`).then(data => data!)
}

export function job_status_csv_url(filter: { start: string; end: string; workflow_id?: string }): string {
  const params = new URLSearchParams({ start: filter.start, end: filter.end })
  if (filter.workflow_id) params.set('workflow_id', filter.workflow_id)
  return `/api/v1/reports/job-status.csv?${params}`
}

export const workflow_name_taken_detail = 'Ein Workflow mit diesem Namen existiert bereits'

export const create_workflow = (input: WorkflowInput, options: { quiet?: boolean } = {}): Promise<Workflow> =>
  request<Workflow>('/workflows', { method: 'POST', body: input, quiet: options.quiet }).then(data => data!)

export const update_workflow = (id: string, input: WorkflowInput, options: { quiet?: boolean } = {}, lock_token?: string): Promise<Workflow> =>
  request<Workflow>(`/workflows/${encodeURIComponent(id)}`, {
    method: 'PUT',
    body: input,
    quiet: options.quiet,
    ...(lock_token ? { headers: { 'X-Edit-Lock': lock_token } } : {}),
  }).then(data => data!)

export const duplicate_workflow = (id: string): Promise<Workflow> =>
  request<Workflow>(`/workflows/${encodeURIComponent(id)}/duplicate`, { method: 'POST' }).then(data => data!)

export const delete_workflow = async (id: string): Promise<void> => {
  await request<null>(`/workflows/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export const get_graph_impact = (id: string, input: GraphInput): Promise<GraphImpact> =>
  request<GraphImpact>(`/workflows/${encodeURIComponent(id)}/graph/impact`, { method: 'POST', body: input }).then(data => data!)

export const post_workflow_notices = (
  id: string, modules: NoticeModuleInput[], options: { quiet?: boolean; signal?: AbortSignal } = {},
): Promise<Record<string, ModuleNotice[]>> =>
  request<{ modules: Record<string, ModuleNotice[]> }>(`/workflows/${encodeURIComponent(id)}/notices`, { method: 'POST', body: { modules }, ...options })
    .then(data => data!.modules)

export const save_workflow_graph = (id: string, input: GraphInput, lock_token?: string): Promise<WorkflowGraph> =>
  request<WorkflowGraph>(`/workflows/${encodeURIComponent(id)}/graph`, {
    method: 'PUT',
    body: input,
    ...(lock_token ? { headers: { 'X-Edit-Lock': lock_token } } : {}),
  }).then(data => data!)

export const get_bug_report_status = (signal?: AbortSignal): Promise<BugReportStatus> =>
  request<BugReportStatus>('/bug-reports/status', { quiet: true, signal }).then(data => data!)

export const send_bug_report = (input: BugReportInput): Promise<{ detail: string }> =>
  request<{ detail: string }>('/bug-reports', { method: 'POST', body: input, quiet: true }).then(data => data!)

import type { BrowserEntry } from '../lib/file_browser'
import type { PathRef } from '../lib/path_ref'
import type { WorkflowNotice } from '../lib/workflow_issues'
// Data contract between UI and the server API (/api/v1). Field names match the Python side.

export type AssetStatus = 'pending' | 'in_progress' | 'done' | 'failed' | 'on_hold' | 'cancelled'
export type StepStatus = 'waiting' | 'running'
export type WorkerStatus = 'ready' | 'draining' | 'stopping' | 'stopped'
export type AvailabilityDay = 'mon' | 'tue' | 'wed' | 'thu' | 'fri' | 'sat' | 'sun'

export interface AvailabilityConfig {
  schedule: { enabled: boolean; days: Record<AvailabilityDay, { start: string; end: string }[]> }
  idle: { enabled: boolean; minutes: number; max_cpu_percent: number; max_ram_percent: number; max_gpu_percent: number }
  blocked_processes: string[]
}

export interface Health {
  status: string
  app: string
  version: string
  instance_role: 'dev' | 'prod'
}

export interface UpdateStatus {
  installed_version: string
  pending: { version: string; state: 'waiting' | 'installing'; requested_at: string } | null
  last_result: { version: string; ok: boolean; message: string; finished_at: string } | null
}

export interface BackupSettings {
  path: string
  every: number | null
  unit: ScheduleUnit | null
  start: string | null
  keep: number
}

export interface BackupResult {
  trigger: 'auto' | 'manual'
  ok: boolean
  message: string
  file: string | null
  size: number | null
  started_at: string
  finished_at: string
}

export interface BackupStatus {
  settings: BackupSettings
  password_set: boolean
  auto: { active: boolean; reason: string | null }
  next_run_at: string | null
  running: { trigger: 'auto' | 'manual'; started_at: string } | null
  last_result: BackupResult | null
  restore: { state: 'preparing' | 'restarting'; requested_at: string } | null
  last_restore: { ok: boolean; message: string; finished_at: string } | null
}

export interface BackupRestoreCheck {
  encrypted: boolean
  role: string
  version: string
  created_at: string
}

export interface BackupRestoreInput {
  path: string
  password: string
  restore_settings: boolean
  restore_data: boolean
  use_password: boolean
}

export interface ClientInfo {
  available: boolean
  version: string | null
  file_name: string
  detail: string | null
}
export type JobStatus = 'open' | 'assigned' | 'running' | 'cancelling' | 'succeeded' | 'failed' | 'cancelled' | 'interrupted'
export type LogLevel = 'debug' | 'info' | 'warn' | 'error'
export interface PrioEntry { name: string; metadata: Record<string, unknown> }

export type UserRole = 'user' | 'admin'

export interface ClientHints {
  brands: string[]
  platform: string
  platform_version: string
}

export interface InvitationResult {
  invited: string[]
  existing: string[]
}

export interface UserChanges {
  role?: UserRole
  name?: string
  email?: string
}

export interface WorkflowOwner {
  id: string
  email: string
  display_name: string
}

export type ObjectType = 'workflow' | 'preset' | 'profile'

export interface TrashItem {
  type: 'workflow' | 'preset' | 'profile'
  id: string
  name: string
  owner: string
  deleted_at: string
  purge_at: string
}
export type Access = 'view' | 'use' | 'edit' | 'owner'
export type ShareAccess = 'view' | 'use' | 'edit'

export interface AccessShare {
  user_id: string | null
  email: string
  display_name: string
  access: ShareAccess
}

export interface AccessShares {
  owner: WorkflowOwner | null
  shares: AccessShare[]
  share_blocked?: boolean
}

export interface ObjectEvent {
  ts: string
  actor: string
  text: string
}

export interface EditLock {
  token: string
  expires_at: string
  heartbeat_s: number
}

export interface EditLockStatus {
  holder: WorkflowOwner | null
  expires_at: string | null
}

export interface UserDirectoryEntry {
  id: string
  email: string
  display_name: string
}

export interface AuthUser {
  id: string
  email: string
  display_name: string
  role: UserRole
}

export interface UserRecord extends AuthUser {
  protected: boolean
  created_at: string
  last_login_at: string | null
  session_count: number
  locked_until: string | null
}

export interface UserSession {
  id: string
  device: string
  user_agent: string | null
  created_at: string
  last_seen_at: string
  expires_at: string
  current: boolean
}

export type FieldValue = string | number | boolean | PrioEntry[] | RowValue[] | { id: string; revision: number } | PathRef
export type ModuleNotice = { kind: 'preset' | 'profile'; id: string; name: string; current_revision: number | null; deleted: boolean; unavailable?: boolean }
export type NoticeModuleInput = { id: string; type_id: string; settings: Record<string, FieldValue> }
export type RowCellValue = string | ProfileReference | PathRef | null
export type RowValue = Record<string, RowCellValue>

export interface EntryListing {
  path: string
  parent: string | null
  entries: BrowserEntry[]
  total_count: number
  truncated: boolean
}

export interface ModuleSettingColumn {
  key: string
  label: string
  type: 'text' | 'select' | 'profile' | 'path'
  required?: boolean
  pattern?: boolean
  placeholders?: string[]
  default?: RowCellValue
  options?: string[]
  help?: string
  profile_kind?: string
  profile_kind_from?: string
}

export interface FieldSpec {
  key: string
  label: string
  type: 'text' | 'number' | 'select' | 'boolean' | 'path' | 'extensions' | 'priolist' | 'rows'
  required?: boolean
  layout?: 'blocks'
  max_rows?: number
  pattern?: boolean
  placeholders?: string[]
  columns?: ModuleSettingColumn[]
  row_id?: boolean
  add_label?: string
  default?: FieldValue
  options?: string[]
  help?: string
  min?: number
  max?: number
  unit?: string
  exclusive_with?: string
  list_label?: string
}

export type ModuleSetting = FieldSpec

export interface ModuleOutput {
  id: string
  label: string
  description: string
  data?: boolean
  fail_unconnected?: boolean
}

export interface ProfileFieldSpec {
  key: string
  label: string
  type: 'text' | 'number' | 'bool' | 'select' | 'info'
  visible_if?: Record<string, unknown[]>
  section?: string
  placement?: 'top'
  row?: string
  advanced?: boolean
  text_from?: string
  texts?: Record<string, string>
  required?: boolean
  min?: number
  max?: number
  default?: string | number | boolean | null
  options?: string[]
  options_if?: { if: Record<string, unknown[]>; options: string[] }[]
  help?: string
  unit?: string
}

export interface ProfileKind {
  kind: string
  label: string
  fields: ProfileFieldSpec[]
}

export interface ProfileRef {
  name: string
  kind: string
  module_type_id: string
  current_revision: number
  deleted: boolean
}

export interface ProfileReference {
  id: string
  revision: number
}

export interface Profile {
  id: string
  module_type_id: string
  kind: string
  name: string
  owner: WorkflowOwner | null
  revision: number
  values: Record<string, unknown>
  updated_at: string
  shared: string | null
  can_edit: boolean
  can_derive: boolean
  can_share: boolean
}

export interface ModuleType {
  id: string
  name: string
  category: string
  icon: string
  description: string
  has_input: boolean
  outputs: ModuleOutput[]
  outputs_from?: { setting: string; label_key: string; description: string } | null
  settings: ModuleSetting[]
  profiles?: ProfileKind[]
}

export interface Preset {
  id: string
  name: string
  description: string
  owner: WorkflowOwner | null
  updated_at: string
  module_type_id: string | null
  module_type_name: string | null
  revision: number
  settings: Record<string, FieldValue>
  locked_keys: string[]
  hidden_keys: string[]
  base_locked_keys: string[]
  base_hidden_keys: string[]
  can_derive: boolean
  share_blocked: boolean
  is_standard: boolean
  can_edit: boolean
  can_share: boolean
}

export interface PresetRevision {
  preset_id: string
  revision: number
  settings: Record<string, FieldValue>
  locked_keys: string[]
}

export interface ModuleCounters {
  waiting: number
  running: number
  done: number
  failed: number
  discovered: number
  new: number
  outputs?: Record<string, number>
}

export interface WorkflowModule {
  id: string
  type_id: string
  name: string
  description: string
  position: { x: number; y: number }
  settings: Record<string, FieldValue>
  locked: boolean
  counters: ModuleCounters
  preset?: { id: string; name: string; revision: number; current_revision: number; locked_keys: string[] } | null
}

export interface WorkflowConnection {
  id: string
  source_module_id: string
  source_output_id: string
  target_module_id: string
}

export interface WorkflowGraph {
  workflow_id: string
  version: number
  modules: WorkflowModule[]
  connections: WorkflowConnection[]
}

export interface JobProgressEntry {
  kind: 'job'
  running: number
  done: number | null
  rate: number | null
  unit: 'MB/s' | 'fps' | 'x' | null
  eta_s: number | null
}

export interface WaitProgressEntry {
  kind: 'wait'
  running: number
  remaining_s: number
  done: number
}

export interface ScanProgressEntry {
  kind: 'scan'
  elapsed_s: number
}

export type ProgressEntry = JobProgressEntry | WaitProgressEntry | ScanProgressEntry

export interface WorkflowProgress {
  modules: Record<string, ProgressEntry>
}

export type ScheduleUnit = 'minutes' | 'hours' | 'days' | 'weeks' | 'months'

export interface ScheduleInput {
  every: number
  unit: ScheduleUnit
  start: string
}

export interface WorkflowSchedule extends ScheduleInput {
  next_run_at: string
}

export interface AssetRetention {
  mode: 'default' | 'days' | 'unlimited'
  days: number | null
}

export interface Workflow {
  id: string
  owner: WorkflowOwner | null
  access: Access
  name: string
  description: string
  active: boolean
  pausing: boolean
  paused: boolean
  shared: boolean
  issues: string[]
  notices?: WorkflowNotice[]
  version: number
  schedule?: WorkflowSchedule | null
  asset_retention: AssetRetention
  asset_counts: Record<AssetStatus, number>
}

export type ActivityWindow = 'start' | 'day' | 'hour' | 'minute'

export interface Asset {
  id: string
  workflow_id: string
  name: string
  status: AssetStatus
  current_module: string | null
  current_module_id: string | null
  step_status: StepStatus | null
  updated_at: string
  rate?: number | null
  unit?: string | null
}

export interface TimelineEntry {
  module_id: string
  module_name: string
  job_id: string
  status: JobStatus
  attempts: number
  worker: string
  started_at: string
  duration_s: number
  output_label: string | null
}

export interface AssetMessage {
  ts: string
  kind: 'success' | 'error' | 'info'
  text: string
}

export interface LogLine {
  ts: string
  level: LogLevel
  text: string
  asset?: string | null
  worker?: string | null
}

export interface AssetReportFailure {
  criterion?: string
  expected?: string
  actual?: string
  stream?: string | number
  channel?: string | number
  tc?: string | number
}

export interface AssetReportCheck {
  tool: string
  profile: string
  status: string
  failures: AssetReportFailure[]
  info: string[]
}

export interface AssetAnalyseReport {
  passed: boolean
  checks: AssetReportCheck[]
}

export interface AssetReport {
  job_id: string
  module_id: string
  module_name: string
  finished_at: string
  report: AssetAnalyseReport
}

export interface AssetDetail extends Asset {
  created_at: string
  metadata: Record<string, string>
  timeline: TimelineEntry[]
  reports: AssetReport[]
  messages: AssetMessage[]
  log: LogLine[]
}

export interface Job {
  id: string
  module_id: string
  status: JobStatus
  worker: string | null
  attempt: number
  progress: number
  asset_ids: string[]
  rate?: number | null
  unit?: string | null
}

export interface Worker {
  id: string
  platform: string
  name: string
  status: WorkerStatus
  approved: boolean
  available: boolean
  availability_reason: string
  availability_config: AvailabilityConfig
  availability_revision: number
  online: boolean
  capabilities: string[]
  skills: string[]
  running_jobs: number
  client_version: string
  last_seen: string
  ip_address: string | null
  avg_rate?: number | null
  unit?: string | null
}

export interface ModuleActivity {
  jobs: Job[]
  assets: Asset[]
  workers: Worker[]
  logs: LogLine[]
}

export interface DashboardData {
  workflows: Workflow[]
  totals: Record<AssetStatus, number>
  workers: Worker[]
}

export interface JobStatusCounts {
  counts: Record<JobStatus, number>
  total: number
}

export interface JobStatusReportRow extends JobStatusCounts {
  workflow_id: string
  workflow_name: string
}

export interface JobStatusReport {
  start: string
  end: string
  rows: JobStatusReportRow[]
  totals: JobStatusCounts
}

export interface GraphImpact {
  removed_modules: { id: string; name: string; assets: number; jobs: number }[]
  assets: number
  jobs: number
  outcomes: { rerouted: number; done: number; failed: number }
}

export interface PathMapping {
  share: string
  local: string
}

export interface WorkerPathMappings {
  worker_id: string
  platform: string
  mappings: PathMapping[]
}

export interface WorkerInput {
  name: string
  skills: string[]
}

export interface FileServerSettings {
  name: string
  address: string
  username: string
  has_password: boolean
}

export interface FileServerSettingsInput {
  name: string
  address: string
  username: string
  password?: string
}

export interface FileServerCheckInput {
  address: string
  username: string
  password: string | null
  stored_address: string | null
}

export interface FileServerCheckResult {
  reachable: boolean
  detail: string
}

export interface Settings {
  folder_dialog: { servers: FileServerSettings[] }
  proxy: { public_url: string; builtin: boolean; trusted_proxies: string[] }
  auth: { allowed_domains: string[] }
}

export interface SettingsInput {
  folder_dialog: { servers: FileServerSettingsInput[] }
  proxy: { public_url: string; builtin: boolean; trusted_proxies: string[] }
  auth: { allowed_domains: string[] }
}

export type SmtpEncryption = 'none' | 'starttls' | 'tls'

export interface SmtpSettings {
  host: string
  port: number
  username: string
  encryption: SmtpEncryption
  from_address: string
  from_name: string
  password_set: boolean
}

export interface SmtpSettingsInput extends Omit<SmtpSettings, 'password_set'> {
  password: string | null
}

export type MailMethod = 'smtp' | 'microsoft365'

export interface MailSettings {
  method: MailMethod
}

export interface Microsoft365Certificate {
  thumbprint: string
  expires_at: string
}

export interface Microsoft365Settings {
  tenant_id: string
  client_id: string
  redirect_uri: string
  account: string
  connected: boolean
  error: string | null
  certificate: Microsoft365Certificate | null
  pending_certificate: Microsoft365Certificate | null
}

export interface Microsoft365SettingsInput {
  tenant_id: string
  client_id: string
}

export interface Notices {
  mail_certificate_expires_at: string | null
}

export interface WorkflowInput {
  name: string
  description: string
  schedule: ScheduleInput | null
  asset_retention: AssetRetention
  confirm_asset_retention_shortening?: boolean
}

export interface ReprocessResult {
  asset_ids: string[]
}

export type ModuleInput = Omit<WorkflowModule, 'counters'>
export type ConnectionInput = Omit<WorkflowConnection, 'id'>

export interface GraphInput {
  base_version: number
  modules: ModuleInput[]
  connections: ConnectionInput[]
}

export interface BugReportStatus {
  available: boolean
  detail: string | null
}

export interface BugReportInput {
  subject: string
  goal: string
  expected: string
  actual: string
}

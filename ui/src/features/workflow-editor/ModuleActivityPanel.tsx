import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { DataTable, type Column } from '../../components/DataTable'
import { LogView } from '../../components/LogView'
import { SlidePanel } from '../../components/SlidePanel'
import { Spinner } from '../../components/Spinner'
import { StatusTabs } from '../../components/StatusTabs'
import { StatusBadge } from '../../components/StatusBadge'
import { ProgressBar } from '../../components/StatusBar'
import { Tabs } from '../../components/Tabs'
import { get_module_activity } from '../../data/api'
import type { ActivityWindow, Asset, Job, Worker } from '../../data/types'
import { use_data } from '../../data/use_data'
import { use_server_connected } from '../../data/use_connection'
import { activity_query, activity_window_options, activity_windows_key, default_activity_windows, parse_activity_windows, rate_cell, type ActivityTab, type ActivityWindows } from '../../lib/activity_rates'
import { format_relative } from '../../lib/format'
import { asset_status_meta, job_status_meta, shown_worker_status, step_status_meta, worker_status_meta } from '../../theme/status'
import type { ModuleNodeData } from './editor_types'
import { ModuleSettingsForm } from './ModuleSettingsPanel'

const job_columns: Column<Job>[] = [
  { key: 'id', label: 'Job' },
  { key: 'status', label: 'Status', render: row => <StatusBadge meta={job_status_meta[row.status]} /> },
  { key: 'worker', label: 'Worker', render: row => row.worker ?? <span className="dim">–</span> },
  { key: 'attempt', label: 'Versuch', align: 'right' },
  { key: 'progress', label: 'Fortschritt', render: row => <ProgressBar value={row.progress} /> },
  { key: 'asset_ids', label: 'Assets', render: row => row.asset_ids.length, align: 'right' },
  { key: 'rate', label: 'Tempo', render: row => rate_cell(row.rate, row.unit), align: 'right' },
]

const activity_window_colors: Record<ActivityWindow, string> = {
  start: 'var(--text-muted)',
  day: 'var(--status-done)',
  hour: 'var(--status-offline)',
  minute: 'var(--status-pending)',
}

const asset_columns = (open_asset: (row: Asset) => void): Column<Asset>[] => [
  { key: 'name', label: 'Name', render: row => (
    <button type="button" className="list-name" onClick={event => { event.stopPropagation(); open_asset(row) }}
      onDoubleClick={event => event.stopPropagation()}>{row.name}</button>
  ) },
  { key: 'status', label: 'Gesamtstatus', render: row => <StatusBadge meta={asset_status_meta[row.status]} /> },
  { key: 'step_status', label: 'Schritt', render: row => (row.step_status ? <StatusBadge meta={step_status_meta[row.step_status]} /> : '–') },
  { key: 'updated_at', label: 'Geändert', render: row => format_relative(row.updated_at) },
  { key: 'rate', label: 'Tempo', render: row => rate_cell(row.rate, row.unit), align: 'right' },
]

/** Module view in monitor mode: jobs, affected assets, involved workers and logs. */
export function ModuleActivityPanel({ workflow_id, data, on_close }: { workflow_id: string; data: ModuleNodeData; on_close: () => void }) {
  const navigate = useNavigate()
  const open_asset = (row: Asset) => navigate(`/assets/${row.id}`)
  const [tab, set_tab] = useState<'jobs' | 'assets' | 'workers' | 'logs' | 'settings'>('jobs')
  const tabs_ref = useRef<HTMLDivElement>(null)
  const [panel_width, set_panel_width] = useState(320)
  const [windows, set_windows] = useState<ActivityWindows>(() => {
    try {
      return parse_activity_windows(window.localStorage.getItem(activity_windows_key))
    } catch {
      return default_activity_windows
    }
  })
  const connected = use_server_connected()
  const { data: activity, loading } = use_data(() => get_module_activity(workflow_id, data.module.id, windows), [workflow_id, data.module.id, windows, activity_query(windows)], { live: ['jobs', 'job_assets', 'assets', 'workers', 'log_lines'] })
  useLayoutEffect(() => {
    const tabs = tabs_ref.current
    const body = tabs?.parentElement
    const panel = tabs?.closest('.slide-panel')
    if (!tabs || !body || !panel) return
    const body_style = window.getComputedStyle(body)
    const panel_style = window.getComputedStyle(panel)
    const spacing = ['paddingLeft', 'paddingRight'].reduce((total, property) => total + Number.parseFloat(body_style[property as 'paddingLeft' | 'paddingRight']), 0)
      + Number.parseFloat(panel_style.borderLeftWidth) + Number.parseFloat(panel_style.borderRightWidth)
    const width = Math.max(320, Math.ceil(tabs.getBoundingClientRect().width + spacing))
    set_panel_width(current => current === width ? current : width)
  }, [activity?.jobs.length, activity?.assets.length, activity?.workers.length, activity?.logs.length])
  const change_window = (activity_tab: ActivityTab, value: string) => {
    const next_windows = { ...windows, [activity_tab]: value as ActivityWindow }
    set_windows(next_windows)
    try {
      window.localStorage.setItem(activity_windows_key, JSON.stringify(next_windows))
    } catch {}
  }
  const worker_columns = useMemo<Column<Worker>[]>(() => [
    { key: 'name', label: 'Name' },
    { key: 'status', label: 'Status', render: row => <StatusBadge meta={worker_status_meta[shown_worker_status(row, connected)]} /> },
    { key: 'running_jobs', label: 'Jobs', render: row => row.running_jobs },
    { key: 'client_version', label: 'Version' },
    { key: 'avg_rate', label: 'Tempo', render: row => rate_cell(row.avg_rate, row.unit), align: 'right' },
  ], [connected])
  return (
    <SlidePanel open title={data.module.name} icon={data.module_type.icon} on_close={on_close} width={panel_width} click_through body_class_name="module-activity-panel-body">
      <div ref={tabs_ref} className="module-activity-tabs">
        <Tabs active={tab} on_change={id => set_tab(id as typeof tab)} items={[
          { id: 'jobs', label: 'Jobs', icon: 'activity', count: activity?.jobs.length },
          { id: 'assets', label: 'Assets', icon: 'files', count: activity?.assets.length },
          { id: 'workers', label: 'Worker', icon: 'server', count: activity?.workers.length },
          { id: 'logs', label: 'Logs', icon: 'cpu', count: activity?.logs.length },
          { id: 'settings', label: 'Einstellungen', icon: 'settings' },
        ]} />
      </div>
      <div className={`module-activity-body${tab === 'logs' ? ' logs-active' : ''}`}>
        {tab === 'settings' ? <ModuleSettingsForm data={data} read_only /> : <>
          <StatusTabs
            compact
            items={activity_window_options.map(option => ({ id: option.value, label: option.label, color: activity_window_colors[option.value] }))}
            active={windows[tab]}
            on_change={value => change_window(tab, value)}
          />
          {!activity ? (loading ? <div className="module-activity-loading"><Spinner active={loading} /></div> : <div className="loading">Lade</div>) : ({
            jobs: <DataTable columns={job_columns} rows={activity.jobs} row_key={row => row.id} empty_text="Keine Jobs an diesem Modul" />,
            assets: <DataTable columns={asset_columns(open_asset)} rows={activity.assets} row_key={row => row.id} on_row_open={open_asset} empty_text="Keine Assets an diesem Modul" />,
            workers: <DataTable columns={worker_columns} rows={activity.workers} row_key={row => row.id} empty_text="Keine Worker beteiligt" />,
            logs: <LogView lines={activity.logs} live={data.module.counters.running > 0} module_log />,
          }[tab])}
        </>}
      </div>
    </SlidePanel>
  )
}

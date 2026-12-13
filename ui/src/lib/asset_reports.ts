import type { AssetAnalyseReport } from '../data/types'

export interface AssetReportRow {
  id: string
  check: string
  status: string
  criterion: string
  expected: string
  actual: string
  stream: string | number | null
  channel: string | number | null
  tc: string | number | null
}

export interface PreparedAssetReport {
  rows: AssetReportRow[]
  info: string[]
}

/** Flatten analysis checks into table rows while retaining all report information lines. */
export function prepare_asset_report(report: AssetAnalyseReport): PreparedAssetReport {
  const rows: AssetReportRow[] = []
  const info: string[] = []

  report.checks.forEach((check, check_index) => {
    info.push(...check.info)
    const failures = check.failures.length ? check.failures : [null]
    failures.forEach((failure, failure_index) => {
      rows.push({
        id: `${check_index}-${failure_index}`,
        check: `${check.tool}(${check.profile})`,
        status: check.status,
        criterion: failure?.criterion ?? '',
        expected: failure?.expected ?? '',
        actual: failure?.actual ?? '',
        stream: failure?.stream ?? null,
        channel: failure?.channel ?? null,
        tc: failure?.tc ?? null,
      })
    })
  })

  return { rows, info }
}

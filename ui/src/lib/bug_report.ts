import type { BugReportInput, BugReportStatus } from '../data/types'

export const bug_report_questions = [
  { key: 'goal', label: 'Was wolltest Du machen?' },
  { key: 'expected', label: 'Was hast Du erwartet?' },
  { key: 'actual', label: 'Was ist passiert?' },
] as const

/** Whether the report can be sent with the current form and availability state. */
export function can_send_bug_report(input: BugReportInput, status: BugReportStatus | null, sending: boolean): boolean {
  return !sending
    && status?.available !== false
    && Boolean(input.subject.trim())
    && bug_report_questions.some(({ key }) => input[key].trim() !== '')
}

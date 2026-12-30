import { useEffect, useRef, useState } from 'react'
import { AutoTextarea } from './AutoTextarea'
import { SlidePanel } from './SlidePanel'
import { notify } from './Toast'
import { ApiError, get_bug_report_status, send_bug_report } from '../data/api'
import type { BugReportInput, BugReportStatus } from '../data/types'
import { bug_report_questions, can_send_bug_report } from '../lib/bug_report'

function error_detail(error: unknown): string {
  return error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error)
}

export function BugReportPanel({ open, on_close }: { open: boolean; on_close: () => void }) {
  const run_id_ref = useRef(0)
  const [subject, set_subject] = useState('')
  const [answers, set_answers] = useState<Pick<BugReportInput, 'goal' | 'expected' | 'actual'>>({ goal: '', expected: '', actual: '' })
  const [status, set_status] = useState<BugReportStatus | null>(null)
  const [sending, set_sending] = useState(false)
  const [panel_error, set_panel_error] = useState('')

  useEffect(() => {
    if (!open) {
      set_subject('')
      set_answers({ goal: '', expected: '', actual: '' })
      set_status(null)
      set_sending(false)
      set_panel_error('')
      return
    }

    const run_id = ++run_id_ref.current
    const controller = new AbortController()
    set_subject('')
    set_answers({ goal: '', expected: '', actual: '' })
    set_status(null)
    set_sending(false)
    set_panel_error('')
    void get_bug_report_status(controller.signal)
      .then(result => {
        if (run_id_ref.current === run_id) set_status(result)
      })
      .catch(() => {})
    return () => {
      controller.abort()
      if (run_id_ref.current === run_id) run_id_ref.current++
    }
  }, [open])

  const input: BugReportInput = { subject, ...answers }
  const can_send = can_send_bug_report(input, status, sending)

  const send = async () => {
    if (!can_send) return
    const run_id = run_id_ref.current
    set_sending(true)
    set_panel_error('')
    try {
      const response = await send_bug_report(input)
      if (run_id_ref.current !== run_id) {
        notify(response.detail)
        return
      }
      notify(response.detail)
      on_close()
    } catch (error) {
      if (run_id_ref.current !== run_id) {
        notify(error_detail(error))
        return
      }
      set_panel_error(error_detail(error))
    } finally {
      if (run_id_ref.current === run_id) set_sending(false)
    }
  }

  return (
    <SlidePanel
      open={open}
      title="Bug melden"
      icon="cat"
      on_close={on_close}
      actions={[
        { label: 'Abbrechen', icon: 'close', on_click: on_close },
        { label: 'Senden', icon: 'send', primary: true, on_click: () => { void send() }, disabled: !can_send },
      ]}
    >
      {panel_error && <div className="form-field-error" role="alert">{panel_error}</div>}
      {status?.available === false && status.detail && <div className="form-field-error" role="alert">{status.detail}</div>}
      <div className="form-field form-field-stacked">
        <label htmlFor="field-bug_subject" className="form-field-label">Betreff</label>
        <div className="form-field-control">
          <input id="field-bug_subject" className="input" value={subject} disabled={sending}
            onChange={event => set_subject(event.target.value)} />
        </div>
      </div>
      {bug_report_questions.map(question => (
        <div className="form-field form-field-stacked" key={question.key}>
          <label htmlFor={`field-${question.key}`} className="form-field-label">{question.label}</label>
          <div className="form-field-control">
            <AutoTextarea
              id={`field-${question.key}`}
              value={answers[question.key]}
              on_change={value => set_answers(current => ({ ...current, [question.key]: value }))}
              disabled={sending}
              rows={5}
            />
          </div>
        </div>
      ))}
    </SlidePanel>
  )
}

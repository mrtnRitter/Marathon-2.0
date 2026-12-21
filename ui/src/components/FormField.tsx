import { useEffect, useState, type ReactNode } from 'react'
import { get_workers } from '../data/api'
import { PrioListField } from './PrioListField'
import { FileBrowserDialog } from './FileBrowserDialog'
import { Icon } from './Icon'
import type { FieldSpec, FieldValue, PrioEntry } from '../data/types'
import { path_chip, selected_path_ref, to_path_ref, typed_path_ref } from '../lib/path_ref'
import './FormField.css'

interface Props {
  spec: FieldSpec
  value: FieldValue | undefined
  on_change: (value: FieldValue) => void
  disabled?: boolean
  error?: string | null
  addon?: ReactNode
}

/** One form row generated from a field description. */
export function FormField({ spec, value, on_change, disabled = false, error, addon }: Props) {
  const current = value ?? spec.default ?? (spec.type === 'boolean' ? false : spec.type === 'priolist' ? [] : '')
  const [folder_dialog_open, set_folder_dialog_open] = useState(false)
  const [worker_names, set_worker_names] = useState<Record<string, string> | null>(null)
  const path_ref = spec.type === 'path' ? to_path_ref(current) : null
  const path_chip_label = path_ref === null || (path_ref.worker_id !== null && worker_names === null)
    ? null
    : path_chip(path_ref, worker_names ?? {})

  useEffect(() => {
    if (spec.type !== 'path') {
      set_worker_names(null)
      return
    }
    let active = true
    set_worker_names(null)
    void get_workers()
      .then(workers => {
        if (active) set_worker_names(Object.fromEntries(workers.map(({ id, name }) => [id, name])))
      })
      .catch(() => {})
    return () => { active = false }
  }, [spec.type])
  if (spec.type === 'rows') return null
  const id = `field-${spec.key}`
  const has_error = Boolean(error)
  const control_class = has_error ? 'input input-error' : 'input'
  const control = spec.type === 'priolist'
    ? <PrioListField value={Array.isArray(current) ? current as PrioEntry[] : []} on_change={on_change} disabled={disabled} />
    : {
    text: <input id={id} className={control_class} aria-invalid={has_error || undefined} value={String(current)} disabled={disabled} onChange={event => on_change(event.target.value)} />,
    path: (
      <>
        <div className="form-field-row form-field-path-row">
          {path_chip_label !== null && <span className="form-field-path-chip">{path_chip_label}</span>}
          <input id={id} className={control_class} aria-invalid={has_error || undefined} value={path_ref?.path ?? ''} disabled={disabled} onChange={event => on_change(typed_path_ref(event.target.value))} placeholder="D:\Ingest oder \\fileserver\media" />
          {!disabled && <button type="button" className="button" title="Ordner wählen" aria-label="Ordner wählen" onClick={() => set_folder_dialog_open(true)}><Icon name="folder-open" /></button>}
        </div>
        <FileBrowserDialog open={folder_dialog_open} mode="folder" initial_path={path_ref?.path} on_select={(path, worker) => on_change(selected_path_ref(path, worker))} on_close={() => set_folder_dialog_open(false)} />
      </>
    ),
    extensions: <input id={id} className={control_class} aria-invalid={has_error || undefined} value={String(current)} disabled={disabled} onChange={event => on_change(event.target.value)} placeholder=".mxf, .mov" />,
    number: <input id={id} className={control_class} aria-invalid={has_error || undefined} type="number" min={spec.min} max={spec.max} value={current === '' ? '' : String(current)} disabled={disabled} onChange={event => on_change(event.target.value === '' ? '' : Number(event.target.value))} />,
    select: (
      <select id={id} className={control_class} aria-invalid={has_error || undefined} value={String(current)} disabled={disabled} onChange={event => on_change(event.target.value)}>
        {spec.options?.map(option => <option key={option}>{option}</option>)}
      </select>
    ),
    boolean: (
      <label className="form-switch">
        <input id={id} type="checkbox" checked={Boolean(current)} disabled={disabled} onChange={event => on_change(event.target.checked)} />
        <span className="form-switch-track" />
      </label>
    ),
  }[spec.type]
  const unit = spec.type === 'number' ? spec.unit : undefined
  const has_addon = addon !== undefined && addon !== null && addon !== false
  return (
    <div className="form-field">
      <label htmlFor={id} className="form-field-label">{spec.label}</label>
      <div className="form-field-control" aria-disabled={disabled || undefined}>
        {has_addon || unit ? (
          <div className="form-field-row">
            {control}
            {unit && <span className="form-field-unit">{unit}</span>}
            {addon}
          </div>
        ) : control}
        {has_error && <div className="form-field-error">{error}</div>}
        {spec.help && <div className="form-field-help">{spec.help}</div>}
      </div>
    </div>
  )
}

export function FormSection({ title, id, children }: { title: string; id?: string; children: ReactNode }) {
  return (
    <section className="form-section" id={id}>
      <h3>{title}</h3>
      {children}
    </section>
  )
}

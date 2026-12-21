import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import type { ChangeEvent, KeyboardEvent, MouseEvent } from 'react'
import { atomic_selection, display_offset, edit_range, match_placeholders, move_caret, pattern_parts, replace_placeholder } from '../lib/pattern_input'
import type { EditRange } from '../lib/pattern_input'
import './PatternInput.css'

export interface PatternInputProps {
  value: string
  on_change: (value: string) => void
  placeholders: readonly string[]
  read_only?: boolean
  invalid?: boolean
  aria_label: string
  id?: string
}

type Draft = {
  value: string
  selection: EditRange
  range: EditRange
  prefix: string
  highlight: number
}

type InputEdit = EditRange & { text: string }

function _input_edit(previous: string, next: string, caret: number, selection: EditRange): InputEdit {
  const suffix = next.slice(caret)
  const end = previous.length - suffix.length
  if (end >= 0 && previous.endsWith(suffix)) {
    const { start } = selection
    if (end === selection.end && start <= caret && next.slice(0, start) === previous.slice(0, start)) {
      return { start, end, text: next.slice(start, caret) }
    }
    let shared = 0
    while (shared < Math.min(caret, end) && previous[shared] === next[shared]) shared += 1
    return { start: shared, end, text: next.slice(shared, caret) }
  }
  let start = 0
  while (start < Math.min(previous.length, next.length) && previous[start] === next[start]) start += 1
  let tail = 0
  while (tail < Math.min(previous.length, next.length) - start && previous.at(-1 - tail) === next.at(-1 - tail)) tail += 1
  return { start, end: previous.length - tail, text: next.slice(start, next.length - tail) }
}

/** Edits a one-line pattern and completes or replaces its atomic placeholders. */
export function PatternInput({ value, on_change, placeholders, read_only, invalid, aria_label, id }: PatternInputProps) {
  const input_ref = useRef<HTMLInputElement>(null)
  const mirror_ref = useRef<HTMLDivElement>(null)
  const active_option_ref = useRef<HTMLDivElement>(null)
  const selection_ref = useRef<EditRange>({ start: 0, end: 0 })
  const list_id = useId()
  const [draft_state, set_draft] = useState<Draft | null>(null)
  const [pending_selection, set_pending_selection] = useState<EditRange | null>(null)
  const [over_token, set_over_token] = useState(false)
  const draft = !read_only && draft_state?.value === value ? draft_state : null
  const parts = pattern_parts(value)
  let offset = 0
  const segments = parts.map((part) => {
    const start = offset
    offset += part.text.length
    return { ...part, visible_start: start, visible_end: offset }
  })
  const base = parts.map((part) => part.text).join('')
  const prefix_start = draft ? draft.selection.start + 1 : 0
  const prefix_end = prefix_start + (draft?.prefix.length ?? 0)
  const display = draft ? `${base.slice(0, draft.selection.start)}<${draft.prefix}${base.slice(draft.selection.end)}` : base
  const matches = draft ? match_placeholders(placeholders, draft.prefix) : []
  const highlighted = draft && matches.length ? Math.min(draft.highlight, matches.length - 1) : -1

  function sync_scroll() {
    if (mirror_ref.current && input_ref.current) mirror_ref.current.scrollLeft = input_ref.current.scrollLeft
  }

  function set_selection(input: HTMLInputElement, selection: EditRange, direction?: 'forward' | 'backward' | 'none') {
    selection_ref.current = selection
    if (input.selectionStart !== selection.start || input.selectionEnd !== selection.end || (direction && input.selectionDirection !== direction)) {
      input.setSelectionRange(selection.start, selection.end, direction)
    }
    sync_scroll()
  }

  useLayoutEffect(() => {
    if (pending_selection && input_ref.current) set_selection(input_ref.current, pending_selection)
  }, [pending_selection])

  useLayoutEffect(sync_scroll)
  useLayoutEffect(() => {
    active_option_ref.current?.scrollIntoView?.({ block: 'nearest' })
  }, [highlighted, draft?.prefix])

  useEffect(() => {
    if (draft_state && !draft) set_draft(null)
  }, [draft_state, draft])

  function schedule_caret(position: number) {
    set_pending_selection({ start: position, end: position })
  }

  function open_draft(start: number, end: number, prefix = '') {
    const selection = atomic_selection(parts, start, end)
    set_draft({ value, selection, range: edit_range(parts, selection.start, selection.end), prefix, highlight: 0 })
    schedule_caret(selection.start + 1 + prefix.length)
  }

  function close_draft(restore: boolean) {
    if (restore && draft) set_pending_selection({ ...draft.selection })
    set_draft(null)
  }

  function commit(next: string, caret: number) {
    const clean = next.replaceAll('<', '')
    const clean_caret = next.slice(0, caret).replaceAll('<', '').length
    schedule_caret(display_offset(pattern_parts(clean), clean_caret))
    if (clean !== value) on_change(clean)
  }

  function choose(key: string) {
    if (!draft) return
    const next = replace_placeholder(value, draft.range.start, draft.range.end, key)
    close_draft(false)
    commit(next.value, next.caret)
  }

  function constrain_selection(input: HTMLInputElement) {
    const start = input.selectionStart ?? 0
    const end = input.selectionEnd ?? start
    const selection = draft
      ? { start: Math.max(prefix_start, Math.min(prefix_end, start)), end: Math.max(prefix_start, Math.min(prefix_end, end)) }
      : atomic_selection(parts, start, end)
    set_selection(input, selection, input.selectionDirection ?? undefined)
  }

  function handle_change(event: ChangeEvent<HTMLInputElement>) {
    if (read_only) return
    const input = event.currentTarget
    const edit = _input_edit(display, input.value, input.selectionStart ?? input.value.length, selection_ref.current)
    if (draft) {
      if (edit.start < prefix_start || edit.end > prefix_end) {
        schedule_caret(prefix_end)
        return
      }
      const text = edit.text.replaceAll('<', '')
      const prefix = draft.prefix.slice(0, edit.start - prefix_start) + text + draft.prefix.slice(edit.end - prefix_start)
      set_draft({ ...draft, prefix, highlight: 0 })
      schedule_caret(edit.start + text.length)
      return
    }
    if (edit.text === '<') {
      open_draft(edit.start, edit.end)
      return
    }
    const range = edit_range(parts, edit.start, edit.end)
    commit(value.slice(0, range.start) + edit.text + value.slice(range.end), range.start + edit.text.length)
  }

  function handle_key_down(event: KeyboardEvent<HTMLInputElement>) {
    const input = event.currentTarget
    constrain_selection(input)
    if (read_only || event.nativeEvent.isComposing) return
    const { start, end } = selection_ref.current
    const { key, shiftKey, altKey, ctrlKey, metaKey } = event
    if (draft) {
      if (key === 'Escape' || (key === 'Backspace' && !draft.prefix)) {
        event.preventDefault()
        event.stopPropagation()
        close_draft(true)
      } else if (key === 'Enter') {
        event.preventDefault()
        event.stopPropagation()
        if (highlighted >= 0) choose(matches[highlighted])
      } else if ((key === 'Tab' || key === 'ArrowDown' || key === 'ArrowUp') && matches.length) {
        event.preventDefault()
        const backwards = key === 'ArrowUp' || (key === 'Tab' && shiftKey)
        set_draft({ ...draft, highlight: (highlighted + (backwards ? -1 : 1) + matches.length) % matches.length })
      }
      return
    }
    if (key === '<') {
      event.preventDefault()
      open_draft(start, end)
      return
    }
    if (altKey || ctrlKey || metaKey) return
    if (key === 'ArrowLeft' || key === 'ArrowRight') {
      if (!shiftKey && start !== end) return
      const direction = key === 'ArrowLeft' ? -1 : 1
      const backwards = input.selectionDirection === 'backward'
      const focus = backwards ? start : end
      const anchor = backwards ? end : start
      const next = move_caret(parts, focus, direction)
      if (Math.abs(next - focus) <= 1) return
      event.preventDefault()
      set_selection(input, shiftKey ? { start: Math.min(anchor, next), end: Math.max(anchor, next) } : { start: next, end: next }, next < anchor ? 'backward' : 'forward')
    }
  }

  function token_at(event: MouseEvent<HTMLInputElement>) {
    if (read_only || draft) return
    return Array.from(mirror_ref.current?.querySelectorAll<HTMLElement>('[data-pattern-token]') ?? []).find((node) => {
      const rect = node.getBoundingClientRect()
      return event.clientX >= rect.left && event.clientX < rect.right && event.clientY >= rect.top && event.clientY < rect.bottom
    })
  }

  function handle_click(event: MouseEvent<HTMLInputElement>) {
    if (event.detail !== 1 || event.shiftKey || event.currentTarget.selectionStart !== event.currentTarget.selectionEnd) return
    const token = token_at(event)
    if (token) {
      set_over_token(false)
      const segment = segments[Number(token.dataset.patternToken)]
      open_draft(segment.visible_start, segment.visible_end)
    }
  }

  function render_segments(start: number, end: number, section: string) {
    return segments.map((part, index) => {
      if (part.visible_end <= start || part.visible_start >= end) return null
      return (
        <span
          key={`${section}-${part.start}`}
          className={part.kind === 'placeholder' ? 'pattern-input-token' : undefined}
          data-pattern-token={part.kind === 'placeholder' ? index : undefined}
        >{part.text.slice(Math.max(0, start - part.visible_start), end - part.visible_start)}</span>
      )
    })
  }

  return (
    <div className="pattern-input" aria-disabled={read_only || undefined}>
      <input
        ref={input_ref}
        className={`input pattern-input-field${over_token && !read_only && !draft ? ' pattern-input-field-over-token' : ''}`}
        id={id}
        role={read_only ? undefined : 'combobox'}
        aria-label={aria_label}
        aria-invalid={invalid || undefined}
        aria-autocomplete={read_only ? undefined : 'list'}
        aria-expanded={read_only ? undefined : draft !== null}
        aria-controls={draft ? list_id : undefined}
        aria-activedescendant={highlighted >= 0 ? `${list_id}-${highlighted}` : undefined}
        autoComplete="off"
        spellCheck={false}
        readOnly={read_only}
        value={display}
        onChange={handle_change}
        onKeyDown={handle_key_down}
        onSelect={(event) => constrain_selection(event.currentTarget)}
        onScroll={sync_scroll}
        onClick={handle_click}
        onMouseMove={(event) => set_over_token(Boolean(token_at(event)))}
        onMouseLeave={() => set_over_token(false)}
        onBlur={() => close_draft(false)}
      />
      <div className="pattern-input-mirror" ref={mirror_ref} aria-hidden="true">
        {render_segments(0, draft?.selection.start ?? base.length, 'before')}
        {draft && <><span className="pattern-input-draft">{'<'}{draft.prefix}</span>{render_segments(draft.selection.end, base.length, 'after')}</>}
      </div>
      {draft && (
        <div className="pattern-input-popup">
          <div id={list_id} role="listbox" aria-label="Platzhalter" className="pattern-input-options">
            {matches.map((key, index) => (
              <div
                key={`${key}-${index}`}
                id={`${list_id}-${index}`}
                ref={index === highlighted ? active_option_ref : undefined}
                role="option"
                aria-selected={index === highlighted}
                className="pattern-input-option"
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => choose(key)}
              >{key}</div>
            ))}
          </div>
          {!matches.length && <div className="pattern-input-empty" role="status">Keine passenden Platzhalter</div>}
        </div>
      )}
    </div>
  )
}

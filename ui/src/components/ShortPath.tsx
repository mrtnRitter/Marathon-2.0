import { useLayoutEffect, useRef, useState, type JSX } from 'react'
import { shorten_path } from '../lib/output_path'

let context: CanvasRenderingContext2D | null | undefined

function _measure_path(el: HTMLSpanElement, path: string): string {
  const width = el.clientWidth
  if (!width) return path
  if (context === undefined) context = document.createElement('canvas').getContext('2d')
  const ctx = context
  if (!ctx) return path
  const style = getComputedStyle(el)
  ctx.font = `${style.fontStyle} ${style.fontWeight} ${style.fontSize} ${style.fontFamily}`
  return shorten_path(path, (text) => ctx.measureText(text).width <= width)
}

/** Displays a path shortened in the middle to fit the available width. */
export function ShortPath({ path, className }: { path: string; className?: string }): JSX.Element {
  const ref = useRef<HTMLSpanElement>(null)
  const [text, set_text] = useState(path)

  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const update = () => set_text(_measure_path(el, path))
    update()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(update)
    observer.observe(el)
    return () => observer.disconnect()
  }, [path])

  return (
    <span
      ref={ref}
      className={`short-path${className ? ' ' + className : ''}`}
      style={{ display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
    >
      {text}
    </span>
  )
}

import { useId, useRef } from 'react'
import type { ReactNode } from 'react'

const viewportMargin = 8

/**
 * Show a hover and focus tooltip above its trigger, shifted to stay inside the viewport.
 * The trigger receives the tooltip id for aria-describedby.
 */
export function Tooltip({ content, children }: {
  content: ReactNode
  children: (describedBy: string | undefined) => ReactNode
}) {
  const id = useId()
  const tooltip = useRef<HTMLSpanElement>(null)

  function fit() {
    const element = tooltip.current
    if (!element) return
    element.style.setProperty('--tooltip-shift', '0px')
    const { left, right } = element.getBoundingClientRect()
    const limit = document.documentElement.clientWidth - viewportMargin
    const shift = left < viewportMargin ? viewportMargin - left : right > limit ? limit - right : 0
    element.style.setProperty('--tooltip-shift', shift + 'px')
  }

  if (!content) return children(undefined)
  return (
    <span className="tooltip-anchor" onPointerEnter={fit} onFocus={fit}>
      {children(id)}
      <span className="tooltip" ref={tooltip} id={id} role="tooltip">{content}</span>
    </span>
  )
}

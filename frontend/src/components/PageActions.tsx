import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useShell } from '../hooks/shell.ts'
import { useMediaQuery } from '../hooks/useMediaQuery.ts'

/** Render a page's actions on the right of the shared page header, or above the content on phones. */
export function PageActions({ children }: { children: ReactNode }) {
  const { actionsSlot } = useShell()
  const narrow = useMediaQuery('(width < 640px)')
  if (narrow) return <div className="page-actions page-actions-inline">{children}</div>
  return actionsSlot ? createPortal(children, actionsSlot) : null
}

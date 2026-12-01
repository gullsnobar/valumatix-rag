import { useOutletContext } from 'react-router'
import type { Notify } from './notices.ts'
import type { Conversation } from './useConversation.ts'
import type { UploadQueue } from './useUploadQueue.ts'

export interface ShellContext {
  ownerId: string
  userEmail: string
  uploads: UploadQueue
  conversation: Conversation
  notify: Notify
  draft: string
  setDraft: (value: string) => void
  addingSamples: boolean
  loadSamples: () => void
  pickFiles: () => void
  /** Element in the top bar where a page renders its actions. */
  actionsSlot: HTMLElement | null
}

export function useShell() {
  return useOutletContext<ShellContext>()
}

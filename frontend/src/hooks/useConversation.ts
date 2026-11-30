import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { streamAsk } from '../api/stream.ts'
import type { AskResponse } from '../api/types.ts'
import { errorNotice } from './notices.ts'
import type { Notify } from './notices.ts'

export const QUESTION_LIMIT = 1000

export interface Turn {
  id: string
  question: string
  status: 'running' | 'complete' | 'stopped' | 'error'
  result?: AskResponse
  duration?: number
}

export interface LiveProgress {
  stages: string[]
  draft: string
}

/** Stages and streamed text of the running turn, read only by the component that shows it. */
export interface LiveStore {
  get: () => LiveProgress
  subscribe: (listener: () => void) => () => void
}

const idle: LiveProgress = { stages: [], draft: '' }

function createLiveStore(): LiveStore & { set: (next: LiveProgress) => void } {
  let state = idle
  const listeners = new Set<() => void>()
  return {
    get: () => state,
    subscribe: (listener) => {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    set: (next) => {
      state = next
      listeners.forEach((listener) => listener())
    },
  }
}

export function useConversation(ownerId: string, notify: Notify) {
  const [turns, setTurns] = useState<Turn[]>([])
  const [activeId, setActiveId] = useState<string | null>(null)
  const [live] = useState(createLiveStore)
  const active = useRef<AbortController | null>(null)
  const client = useQueryClient()

  useEffect(() => () => active.current?.abort(), [])

  const ask = useCallback(async function run(question: string, retryId?: string): Promise<void> {
    const clean = question.trim()
    if (!clean || clean.length > QUESTION_LIMIT || active.current) return
    const controller = new AbortController()
    active.current = controller
    const id = retryId ?? crypto.randomUUID()
    const settle = (changes: Partial<Turn>) => setTurns((current) =>
      current.map((turn) => turn.id === id ? { ...turn, ...changes } : turn))
    const turn: Turn = { id, question: clean, status: 'running' }
    live.set(idle)
    setTurns((current) => retryId ? current.map((entry) => entry.id === id ? turn : entry) : [...current, turn])
    setActiveId(id)
    const started = performance.now()
    try {
      // Per-token updates go to the live store, so finished turns never re-render while streaming.
      const result = await streamAsk({ question: clean }, {
        onStage: (stage) => live.set({ ...live.get(), stages: [...live.get().stages, stage] }),
        onToken: (text) => live.set({ ...live.get(), draft: live.get().draft + text }),
      }, controller.signal)
      controller.signal.throwIfAborted()
      settle({ status: 'complete', result, duration: performance.now() - started })
      void client.invalidateQueries({ queryKey: ['metrics', ownerId] })
      void client.invalidateQueries({ queryKey: ['metrics-recent', ownerId] })
    } catch (error) {
      if (controller.signal.aborted) {
        settle({ status: 'stopped' })
      } else {
        settle({ status: 'error' })
        notify(errorNotice(error, () => { void run(clean, id) }))
      }
    } finally {
      active.current = null
      setActiveId(null)
    }
  }, [client, live, notify, ownerId])

  const stop = useCallback(() => active.current?.abort(), [])

  return { turns, activeId, live: live as LiveStore, ask, stop }
}

export type Conversation = ReturnType<typeof useConversation>

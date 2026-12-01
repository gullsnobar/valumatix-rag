import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ApiError, uploadDocument } from '../api/client.ts'
import type { DocumentListOut } from '../api/types.ts'
import { documentKey } from './useDocuments.ts'
import { useLimits } from './useLimits.ts'

export interface UploadRow {
  id: string
  name: string
  status: 'queued' | 'uploading' | 'uploaded' | 'error'
  progress: number
  chunks?: number
  error?: string
  requestId?: string | null
}

interface Task {
  id: string
  file: File
}

function uploadError(error: unknown): { error: string; requestId?: string | null } {
  if (!(error instanceof ApiError)) return { error: 'Upload failed. Please try again.' }
  // A 409 is either a duplicate or the document limit, so messages are chosen by error code.
  const messages: Record<string, string> = {
    duplicate_document: 'Already uploaded.',
    unsupported_file_type: 'Unsupported file type.',
  }
  return {
    error: error.status
      ? `${error.status} · ${messages[error.code] ?? error.message}`
      : error.message,
    requestId: error.requestId,
  }
}

export function useUploadQueue(ownerId: string) {
  const client = useQueryClient()
  const maxUploadMb = useLimits().data?.max_upload_mb
  const [rows, setRows] = useState<UploadRow[]>([])
  const tasks = useRef<Task[]>([])
  const active = useRef<AbortController | null>(null)

  useEffect(() => () => {
    tasks.current = []
    active.current?.abort()
  }, [])

  function update(id: string, changes: Partial<UploadRow>) {
    setRows((current) => current.map((row) => row.id === id ? { ...row, ...changes } : row))
  }

  async function drain() {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    try {
      while (tasks.current.length && !controller.signal.aborted) {
        const task = tasks.current.shift()
        if (!task) break
        update(task.id, { status: 'uploading' })
        try {
          // Reject early: a body above the host's limit never reaches the API to get a clear error.
          if (maxUploadMb !== undefined && task.file.size > maxUploadMb * 1024 * 1024) {
            throw new ApiError(413, 'file_too_large', `File exceeds the ${maxUploadMb} MB limit.`)
          }
          const document = await uploadDocument(task.file, (progress) => update(task.id, { progress }), controller.signal)
          if (controller.signal.aborted) return
          update(task.id, { chunks: document.num_chunks, progress: 100, status: 'uploaded' })
          await client.cancelQueries({ queryKey: documentKey(ownerId) })
          client.setQueryData<DocumentListOut>(documentKey(ownerId), (current) => {
            const documents = [document, ...(current?.documents ?? []).filter((entry) => entry.id !== document.id)]
            return { documents, total: documents.length }
          })
          void client.invalidateQueries({ queryKey: documentKey(ownerId) })
        } catch (error) {
          if (controller.signal.aborted) return
          update(task.id, { ...uploadError(error), status: 'error' })
          if (error instanceof ApiError && error.status === 401) return
        }
      }
    } finally {
      active.current = null
    }
  }

  function enqueue(files: File[]) {
    if (!files.length) return
    const next = files.map((file) => ({ id: crypto.randomUUID(), file }))
    tasks.current.push(...next)
    setRows((current) => [
      ...current.filter((row) => row.status === 'queued' || row.status === 'uploading'),
      ...next.map<UploadRow>(({ id, file }) => ({ id, name: file.name, progress: 0, status: 'queued' })),
    ])
    void drain()
  }

  return { rows, enqueue, maxUploadMb }
}

export type UploadQueue = ReturnType<typeof useUploadQueue>

import { useRef, useState } from 'react'
import type { DragEvent } from 'react'
import type { UploadQueue } from '../hooks/useUploadQueue.ts'
import { Card } from './ui/Card.tsx'

export function UploadZone({ queue, compact }: { queue: UploadQueue; compact: boolean }) {
  const dragCount = useRef(0)
  const [dragging, setDragging] = useState(false)

  function drop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    dragCount.current = 0
    setDragging(false)
    queue.enqueue(Array.from(event.dataTransfer.files))
  }

  const className = 'drop-zone' + (compact ? ' drop-zone-compact' : '') + (dragging ? ' drop-active' : '')
  return <div className={className}
    onDragOver={(event) => {
      if (!event.dataTransfer.types.includes('Files')) return
      event.preventDefault()
      event.dataTransfer.dropEffect = 'copy'
    }}
    onDragEnter={(event) => {
      if (!event.dataTransfer.types.includes('Files')) return
      event.preventDefault()
      dragCount.current++
      setDragging(true)
    }}
    onDragLeave={() => {
      dragCount.current = Math.max(0, dragCount.current - 1)
      if (!dragCount.current) setDragging(false)
    }}
    onDrop={drop}>
    <p className="drop-zone-title">Drop files here</p>
    <p className="text-sm">
      PDF, DOCX, PPTX, MD, TXT{queue.maxUploadMb !== undefined && <> · up to <span className="tabular">{queue.maxUploadMb}</span> MB per file</>}
    </p>
  </div>
}

export function SampleProgress() {
  return <Card padded className="sample-progress" role="status">
    <p className="field-label">Adding sample documents…</p>
    <p className="muted text-sm">PolicyDesk RAG is preparing each file for search. This takes a moment.</p>
    <div className="progress progress-indeterminate" aria-hidden="true"><span /></div>
  </Card>
}

export function UploadRows({ queue }: { queue: UploadQueue }) {
  if (!queue.rows.length) return null
  return (
    <Card as="section" className="upload-list" aria-label="Uploads">
      <ul aria-live="polite">
        {queue.rows.map((row) => <li key={row.id} className="upload-row">
          <p className="upload-name" title={row.name}>{row.name}</p>
          {row.status === 'queued' && <p className="upload-status">Queued</p>}
          {row.status === 'uploading' && <>
            <div className="progress" role="progressbar" aria-label={`Upload progress for ${row.name}`}
              aria-valuemin={0} aria-valuemax={100} aria-valuenow={row.progress}>
              <span style={{ width: row.progress + '%' }} />
            </div>
            <p className="upload-status tabular">{row.progress === 100 ? 'Processing file…' : row.progress + '%'}</p>
          </>}
          {row.status === 'uploaded' && <p className="upload-status tabular">Uploaded · {row.chunks} chunks</p>}
          {row.status === 'error' && <>
            <p className="upload-status error">{row.error}</p>
            {row.requestId && <p className="upload-status">Request <code>{row.requestId}</code></p>}
          </>}
        </li>)}
      </ul>
    </Card>
  )
}

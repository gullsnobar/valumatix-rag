import { useId, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Trash2 } from 'lucide-react'
import { api } from '../api/client.ts'
import type { DocumentListOut, DocumentOut } from '../api/types.ts'
import { errorNotice } from '../hooks/notices.ts'
import type { Notify } from '../hooks/notices.ts'
import { documentKey } from '../hooks/useDocuments.ts'
import { Popover } from './Popover.tsx'
import { Button } from './ui/Button.tsx'

export function DeleteDocument({ document, ownerId, notify }: { document: DocumentOut; ownerId: string; notify: Notify }) {
  const id = useId()
  const [open, setOpen] = useState(false)
  const client = useQueryClient()
  const mutation = useMutation({
    mutationFn: () => api.deleteDocument(document.id),
    onSuccess: () => {
      setOpen(false)
      client.setQueryData<DocumentListOut>(documentKey(ownerId), (data) => {
        if (!data) return data
        const documents = data.documents.filter((record) => record.id !== document.id)
        return { documents, total: documents.length }
      })
      void client.invalidateQueries({ queryKey: documentKey(ownerId) })
      notify({ kind: 'success', message: 'Document deleted.' })
    },
    onError: (error) => notify(errorNotice(error)),
  })
  return (
    <div className="popover-anchor">
      <Button variant="ghost" size="sm" icon={Trash2} aria-label={`Delete ${document.filename}`} title="Delete document"
        aria-expanded={open} aria-controls={open ? id : undefined} disabled={mutation.isPending}
        onClick={() => setOpen(!open)} />
      {open && <Popover id={id} label="Confirm document deletion" busy={mutation.isPending} onClose={() => setOpen(false)}>
        <p className="popover-title">Delete document?</p>
        <p className="muted text-sm">{document.filename}</p>
        {mutation.isError && <p className="field-error">Deletion failed. You can try again.</p>}
        <div className="popover-actions">
          <Button size="sm" disabled={mutation.isPending} onClick={() => setOpen(false)}>Cancel</Button>
          <Button size="sm" variant="danger" loading={mutation.isPending} onClick={() => mutation.mutate()}>Delete</Button>
        </div>
      </Popover>}
    </div>
  )
}

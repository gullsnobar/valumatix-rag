import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Trash2 } from 'lucide-react'
import { api } from '../api/client.ts'
import type { DocumentListOut, DocumentOut } from '../api/types.ts'
import { errorNotice } from '../hooks/notices.ts'
import type { Notify } from '../hooks/notices.ts'
import { documentKey } from '../hooks/useDocuments.ts'
import { Button } from './ui/Button.tsx'
import { ConfirmDialog } from './ui/ConfirmDialog.tsx'

export function DeleteDocument({ document, ownerId, notify }: { document: DocumentOut; ownerId: string; notify: Notify }) {
  // The button that opened the dialog, so focus can return to it. Null while closed.
  const [opener, setOpener] = useState<HTMLButtonElement | null>(null)
  const client = useQueryClient()
  const mutation = useMutation({
    mutationFn: () => api.deleteDocument(document.id),
    onSuccess: () => {
      setOpener(null)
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
    <>
      <Button variant="ghost" size="sm" icon={Trash2} aria-label={`Delete ${document.filename}`}
        title="Delete document" aria-haspopup="dialog" disabled={mutation.isPending}
        onClick={(event) => { mutation.reset(); setOpener(event.currentTarget) }} />
      {opener && <ConfirmDialog title="Delete this document?"
        description={<>“{document.filename}” and its passages will be removed from your documents. This can’t be undone.</>}
        confirmLabel="Delete" busy={mutation.isPending}
        error={mutation.isError ? 'Deletion failed. You can try again.' : null}
        returnFocusTo={opener} onClose={() => setOpener(null)} onConfirm={() => mutation.mutate()} />}
    </>
  )
}

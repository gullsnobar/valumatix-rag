import { useState } from 'react'
import { Upload } from 'lucide-react'
import { useShell } from '../hooks/shell.ts'
import { useDocuments } from '../hooks/useDocuments.ts'
import { DeleteDocument } from './DeleteDocument.tsx'
import { PageActions } from './PageActions.tsx'
import { SampleProgress, UploadRows, UploadZone } from './UploadZone.tsx'
import { Badge } from './ui/Badge.tsx'
import { Button } from './ui/Button.tsx'
import { Card } from './ui/Card.tsx'
import { EmptyState } from './ui/EmptyState.tsx'
import { Input } from './ui/Input.tsx'
import { SkeletonLine } from './ui/Skeleton.tsx'
import { Tooltip } from './ui/Tooltip.tsx'

const uploadDay = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short' })
const uploadTime = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit' })
const uploadTitle = new Intl.DateTimeFormat(undefined, { dateStyle: 'full', timeStyle: 'long' })
const columns = 7

function UploadedAt({ value }: { value: string }) {
  const date = new Date(value)
  return <time dateTime={value} title={uploadTitle.format(date)}>{uploadDay.format(date)}, {uploadTime.format(date)}</time>
}

function fileSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return (bytes / 1024 / 1024).toFixed(1) + ' MB'
  if (bytes >= 1024) return (bytes / 1024).toFixed(1) + ' KB'
  return bytes + ' B'
}

function Warnings({ warnings }: { warnings: string[] }) {
  if (!warnings.length) return null
  const hidden = warnings.some((warning) => warning.toLowerCase().includes('hidden text'))
  const label = hidden ? 'Hidden text' : warnings.length + (warnings.length === 1 ? ' warning' : ' warnings')
  return (
    <Tooltip content={warnings.join('\n')}>
      {(describedBy) => <Badge tone="warning" tabIndex={0} aria-describedby={describedBy}>{label}</Badge>}
    </Tooltip>
  )
}

export function DocumentsPage() {
  const { ownerId, uploads, notify, pickFiles, addingSamples, loadSamples } = useShell()
  const [search, setSearch] = useState('')
  const query = useDocuments(ownerId)
  const documents = query.data?.documents ?? []
  const term = search.trim().toLowerCase()
  const visible = documents.filter((document) => document.filename.toLowerCase().includes(term))

  return (
    <div className="page-container standard-page">
      <PageActions>
        <Button size="sm" loading={addingSamples} onClick={loadSamples}>Load samples</Button>
        <Button size="sm" variant="primary" icon={Upload} onClick={pickFiles}>Upload</Button>
      </PageActions>
      <div className="documents-toolbar">
        <label className="document-search">
          <span className="sr-only">Search documents</span>
          <Input type="search" placeholder="Search documents" value={search}
            onChange={(event) => setSearch(event.currentTarget.value)} />
        </label>
        {query.isSuccess && <p className="document-count tabular" aria-live="polite">
          {term ? `${visible.length} of ${documents.length}` : documents.length} {documents.length === 1 ? 'document' : 'documents'}
        </p>}
      </div>
      <UploadZone queue={uploads} compact={!query.isSuccess || documents.length > 0} />
      {addingSamples && <SampleProgress />}
      <UploadRows queue={uploads} />
      {query.isError
        ? <EmptyState tone="error" title="Could not load documents."
          actions={<Button size="sm" onClick={() => { void query.refetch() }}>Retry</Button>} />
        : <Card className="table-card">
          <table className="data-table">
            <caption className="sr-only">Uploaded documents</caption>
            <thead><tr>
              <th scope="col">Filename</th>
              <th scope="col" className="col-type">Type</th>
              <th scope="col" className="col-size cell-number">Size</th>
              <th scope="col" className="col-chunks cell-number">Chunks</th>
              <th scope="col" className="col-uploaded">Uploaded</th>
              <th scope="col" className="col-warnings">Warnings</th>
              <th scope="col" className="col-actions"><span className="sr-only">Actions</span></th>
            </tr></thead>
            <tbody>
              {query.isPending && Array.from({ length: 4 }, (_, index) => <tr key={index}>
                <td colSpan={columns}><SkeletonLine width={index % 2 ? '60%' : '80%'} />
                  {index === 0 && <span className="sr-only">Loading documents</span>}</td>
              </tr>)}
              {visible.map((document) => <tr key={document.id}>
                <td>
                  <p className="cell-filename" title={document.filename}>{document.filename}</p>
                  {document.warnings.length > 0 && <div className="cell-warnings-inline"><Warnings warnings={document.warnings} /></div>}
                </td>
                <td className="col-type"><Badge>{document.file_type.toUpperCase()}</Badge></td>
                <td className="cell-number muted">{fileSize(document.size_bytes)}</td>
                <td className="cell-number">{document.num_chunks}</td>
                <td className="col-uploaded muted"><UploadedAt value={document.created_at} /></td>
                <td className="col-warnings"><Warnings warnings={document.warnings} /></td>
                <td className="col-actions"><DeleteDocument document={document} ownerId={ownerId} notify={notify} /></td>
              </tr>)}
              {query.isSuccess && visible.length === 0 && <tr>
                <td colSpan={columns}>
                  {documents.length
                    ? <EmptyState title="No documents match your search" description="Try a different part of the file name." />
                    : <EmptyState title="No documents yet" description="Upload your own files or load the samples to get started."
                      actions={<>
                        <Button variant="primary" icon={Upload} onClick={pickFiles}>Upload</Button>
                        <Button loading={addingSamples} onClick={loadSamples}>Load samples</Button>
                      </>} />}
                </td>
              </tr>}
            </tbody>
          </table>
        </Card>}
    </div>
  )
}

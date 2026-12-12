import { Eye, FileText, Trash2, TriangleAlert, Upload } from "lucide-react"

import { indexing, useDeleteDocument, type Doc } from "@/api/queries"
import { Preview } from "@/components/preview"
import { Failed } from "@/components/states"
import {
  Attachment,
  AttachmentAction,
  AttachmentActions,
  AttachmentContent,
  AttachmentDescription,
  AttachmentGroup,
  AttachmentMedia,
  AttachmentTitle,
} from "@/components/ui/attachment"
import { Spinner } from "@/components/ui/spinner"

/** Backend document states, in the vocabulary the Attachment component already speaks. */
const SHOWN = {
  uploaded: "uploading",
  processing: "processing",
  indexed: "done",
  failed: "error",
} as const

const SAYS = {
  uploaded: "Queued",
  processing: "Indexing",
  indexed: "Ready",
  failed: "Failed",
} as const

/** Show each series newest first, including failed and superseded uploads. */
export function Documents({
  projectid, docs, choose, busy,
}: {
  projectid: string
  docs: Doc[]
  choose: (id: string) => void
  busy: boolean
}) {
  const remove = useDeleteDocument(projectid)
  const groups = new Map<string, Doc[]>()
  for (const doc of docs) {
    const versions = groups.get(doc.series) ?? []
    versions.push(doc)
    groups.set(doc.series, versions)
  }
  return (
    <>
      {remove.error && <Failed title="Could not delete the document" failure={remove.error} />}
      {Array.from(groups, ([series, versions]) => {
        versions.sort((left, right) => right.version - left.version)
        const current = versions.find((doc) => doc.state === "indexed")
        return (
          <AttachmentGroup key={series} className="flex-col overflow-x-visible *:data-[slot=attachment]:w-full">
            {versions.map((doc) => (
              <Version
                key={doc.id}
                doc={doc}
                archived={doc.state === "indexed" && doc !== current}
                upload={doc === versions[0] ? () => choose(doc.id) : undefined}
                uploading={busy}
                busy={remove.isPending && remove.variables === doc.id}
                remove={() => remove.mutate(doc.id)}
              />
            ))}
          </AttachmentGroup>
        )
      })}
    </>
  )
}

/** Preview or delete just this version. */
function Version({ doc, archived, upload, uploading, busy, remove }: {
  doc: Doc
  archived: boolean
  upload?: () => void
  uploading: boolean
  busy: boolean
  remove: () => void
}) {
  const title = `${doc.filename} · v${doc.version}`
  return (
    <Attachment state={SHOWN[doc.state]} className="flex-nowrap rounded-2xl bg-muted/70 p-3!">
      <AttachmentMedia className="bg-background text-primary">
        {indexing(doc) ? (
          <Spinner />
        ) : doc.state === "failed" ? (
          <TriangleAlert />
        ) : (
          <FileText />
        )}
      </AttachmentMedia>
      <AttachmentContent>
        <AttachmentTitle title={title}>{doc.filename}</AttachmentTitle>
        <AttachmentDescription>
          v{doc.version} · {archived ? "Previous version" : doc.error ?? SAYS[doc.state]}
        </AttachmentDescription>
      </AttachmentContent>
      <AttachmentActions className="gap-1 text-muted-foreground">
        {upload && (
          <AttachmentAction
            size="sm"
            aria-label={`Upload version of ${doc.filename}`}
            title="Upload version"
            onClick={upload}
            disabled={uploading}
          >
            <Upload /><span className="hidden sm:inline">Upload version</span>
          </AttachmentAction>
        )}
        {doc.state === "indexed" && (
          <Preview id={doc.id} title={title}>
            <Eye className="m-2 size-4" />
          </Preview>
        )}
        <AttachmentAction
          size="icon"
          aria-label={`Delete ${title}`}
          disabled={busy}
          onClick={() => {
            if (window.confirm(`Delete ${title} and its saved citations?`)) remove()
          }}
        >
          <Trash2 className="size-4" />
        </AttachmentAction>
      </AttachmentActions>
    </Attachment>
  )
}

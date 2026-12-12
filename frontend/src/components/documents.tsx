import { Eye, FileText, Trash2, TriangleAlert, Upload } from "lucide-react"

import { indexing, useDeleteDocument, type Doc } from "@/api/queries"
import { Preview } from "@/components/preview"
import { Failed } from "@/components/states"
import { Button } from "@/components/ui/button"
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
  indexed: "Ready to answer questions",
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
          <section key={series} className="flex flex-col gap-1">
            <Button
              variant="ghost"
              size="xs"
              className="self-end"
              disabled={busy}
              onClick={() => choose(versions[0].id)}
            >
              <Upload /> Upload version
            </Button>
            <AttachmentGroup className="flex-col overflow-x-visible *:data-[slot=attachment]:w-full">
              {versions.map((doc) => (
                <Version
                  key={doc.id}
                  doc={doc}
                  archived={doc.state === "indexed" && doc !== current}
                  busy={remove.isPending && remove.variables === doc.id}
                  remove={() => remove.mutate(doc.id)}
                />
              ))}
            </AttachmentGroup>
          </section>
        )
      })}
    </>
  )
}

/** Preview or delete just this version. */
function Version({ doc, archived, busy, remove }: {
  doc: Doc
  archived: boolean
  busy: boolean
  remove: () => void
}) {
  const title = `${doc.filename} · v${doc.version}`
  return (
    <Attachment state={SHOWN[doc.state]}>
      <AttachmentMedia>
        {indexing(doc) ? (
          <Spinner />
        ) : doc.state === "failed" ? (
          <TriangleAlert />
        ) : (
          <FileText />
        )}
      </AttachmentMedia>
      <AttachmentContent>
        <AttachmentTitle>{title}</AttachmentTitle>
        <AttachmentDescription>
          {archived ? "Previous version" : doc.error ?? SAYS[doc.state]}
        </AttachmentDescription>
      </AttachmentContent>
      <AttachmentActions>
        {doc.state === "indexed" && (
          <Preview id={doc.id} title={title}>
            <Eye className="mx-1 size-4" />
          </Preview>
        )}
        <AttachmentAction
          aria-label={`Delete ${title}`}
          disabled={busy}
          onClick={() => {
            if (window.confirm(`Delete ${title} and its saved citations?`)) remove()
          }}
        >
          <Trash2 />
        </AttachmentAction>
      </AttachmentActions>
    </Attachment>
  )
}

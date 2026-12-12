import { useRef, useState } from "react"
import { Upload } from "lucide-react"
import { useParams } from "react-router"

import { useDocuments, useUpload } from "@/api/queries"
import { Documents } from "@/components/documents"
import { Failed, Loading } from "@/components/states"
import { Button } from "@/components/ui/button"
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty"

export function DocumentsPage() {
  const { projectid = "" } = useParams()
  const docs = useDocuments(projectid)
  const [previous, setPrevious] = useState<string>()
  const upload = useUpload(projectid, previous)
  const picker = useRef<HTMLInputElement>(null)

  /** Reuse the upload picker for a new file or a selected version history. */
  function choose(id?: string) {
    setPrevious(id)
    picker.current?.click()
  }

  return (
    <section className="mx-auto flex min-h-0 w-full max-w-3xl flex-1 flex-col gap-4 overflow-y-auto px-5 py-6 sm:py-10">
      <div className="flex items-center justify-between">
        <h1 className="font-heading text-3xl font-medium tracking-tight sm:text-4xl">Documents</h1>
        <Button disabled={upload.isPending} onClick={() => choose()}>
          <Upload /> Upload
        </Button>
        <input
          ref={picker}
          type="file"
          className="sr-only"
          tabIndex={-1}
          aria-hidden="true"
          onChange={(event) => {
            const file = event.target.files?.[0]
            if (file) upload.mutate(file)
            event.target.value = ""
          }}
        />
      </div>

      {upload.error && <Failed title="Upload rejected" failure={upload.error} />}
      {docs.isPending && <Loading label="Loading documents" />}
      {docs.error && <Failed title="Could not load documents" failure={docs.error} />}

      {docs.data?.length === 0 ? (
        <Empty>
          <EmptyHeader>
            <EmptyMedia variant="icon" className="size-14 rounded-2xl bg-accent text-primary">
              <Upload />
            </EmptyMedia>
            <EmptyTitle className="text-2xl">No documents yet</EmptyTitle>
            <EmptyDescription>
              Upload a file to make it available in project chat.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        docs.data && (
          <Documents projectid={projectid} docs={docs.data} choose={choose} busy={upload.isPending} />
        )
      )}
    </section>
  )
}

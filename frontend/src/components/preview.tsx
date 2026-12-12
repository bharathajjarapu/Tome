import { useState, type ReactNode } from "react"

import { usePreview } from "@/api/queries"
import { Failed, Loading } from "@/components/states"
import { Button } from "@/components/ui/button"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet"

type Target = { id: string; chunk?: string }

/** Open a document at its first passage or at the exact chunk used in an answer. */
export function Preview({
  id,
  chunk,
  title,
  children,
}: Target & { title: string; children: ReactNode }) {
  return (
    <Sheet>
      <SheetTrigger
        aria-label={`Preview ${title}`}
        className="cursor-pointer rounded text-left font-medium underline-offset-4 hover:underline"
      >
        {children}
      </SheetTrigger>
      <SheetContent className="w-full sm:max-w-lg">
        <SheetHeader className="border-b pr-12">
          <SheetTitle className="break-words">{title}</SheetTitle>
          <SheetDescription>Indexed text · overlapping passages</SheetDescription>
        </SheetHeader>
        <Reader id={id} chunk={chunk} />
      </SheetContent>
    </Sheet>
  )
}

/** Keep extracted file content inert, including any HTML or remote images. */
function Reader({ id, chunk }: Target) {
  const [page, setPage] = useState<string | number>(chunk ?? 1)
  const preview = usePreview(id, page)
  if (preview.isPending) return <Loading label="Loading passage" />
  if (preview.error) return <Failed title="Could not open passage" failure={preview.error} />

  const { section, position, total, text, chunk_id } = preview.data
  return (
    <>
      <article key={chunk_id} className="min-h-0 flex-1 overflow-y-auto px-5 leading-7 break-words">
        {section && <h3 className="mb-3 font-medium">{section}</h3>}
        <p className="whitespace-pre-wrap">
          {chunk === chunk_id ? (
            <mark className="bg-amber-200/60 text-inherit dark:bg-amber-500/25">{text}</mark>
          ) : text}
        </p>
      </article>
      <div className="flex items-center justify-between border-t p-4 text-xs text-muted-foreground">
        {position && total ? (
          <>
            <Button size="sm" variant="outline" disabled={position === 1} onClick={() => setPage(position - 1)}>
              Previous
            </Button>
            Passage {position} of {total}
            <Button size="sm" variant="outline" disabled={position === total} onClick={() => setPage(position + 1)}>
              Next
            </Button>
          </>
        ) : (
          "Single excerpt · this file was indexed before passage numbering."
        )}
      </div>
    </>
  )
}

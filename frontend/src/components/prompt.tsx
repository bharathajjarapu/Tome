import { useRef, useState } from "react"
import { ArrowUp, Paperclip } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"

/** Keep drafts editable during indexing and while a response streams. */
export function Prompt({
  ready, busy, uploading, onsend, onattach,
}: {
  ready: boolean
  busy: boolean
  uploading: boolean
  onsend: (question: string) => void
  onattach: (file: File) => void
}) {
  const [question, setQuestion] = useState("")
  const picker = useRef<HTMLInputElement>(null)
  const enabled = ready && !busy && !!question.trim()

  function send() {
    if (!enabled) return
    onsend(question.trim())
    setQuestion("")
  }

  return (
    <form
      className="rounded-3xl bg-muted p-3 transition-colors focus-within:bg-accent/65"
      onSubmit={(event) => {
        event.preventDefault()
        send()
      }}
    >
      <Textarea
        value={question}
        aria-label="Question"
        placeholder="Ask about your documents…"
        className="max-h-48 min-h-12 px-2 py-1"
        onChange={(event) => setQuestion(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault()
            send()
          }
        }}
      />
      <div className="mt-2 flex items-center justify-between gap-2">
        <Button type="button" variant="ghost" size="sm" className="h-9 rounded-full text-muted-foreground"
          disabled={uploading} onClick={() => picker.current?.click()}>
          {uploading ? <Spinner /> : <Paperclip />} {uploading ? "Uploading…" : "Attach file"}
        </Button>
        <input
          ref={picker} type="file" hidden
          onChange={(event) => {
            const file = event.target.files?.[0]
            if (file) onattach(file)
            event.target.value = ""
          }}
        />
        <Button type="submit" size="icon-lg" className="rounded-full" disabled={!enabled} aria-label="Send question">
          {busy ? <Spinner /> : <ArrowUp className="size-5" />}
        </Button>
      </div>
    </form>
  )
}

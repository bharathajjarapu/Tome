import "streamdown/styles.css"
import { useCallback, useMemo } from "react"
import { Files, ListChecks, ScanText } from "lucide-react"
import { Link, useNavigate, useParams } from "react-router"

import { indexing, useConversation, useDocuments, useUpload, type Message as Turn } from "@/api/queries"
import { useChat } from "@/hooks/chat"
import { Answer, Feedback, Sources } from "@/components/answer"
import { Prompt } from "@/components/prompt"
import { Failed, Loading } from "@/components/states"
import { Bubble, BubbleContent } from "@/components/ui/bubble"
import { Button } from "@/components/ui/button"
import { Marker, MarkerContent, MarkerIcon } from "@/components/ui/marker"
import { Message, MessageContent } from "@/components/ui/message"
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from "@/components/ui/scroller"
import { Spinner } from "@/components/ui/spinner"

/** Open the saved transcript or start an empty conversation. */
export default function Chat() {
  const { projectid = "", conversationid } = useParams()
  const stored = useConversation(conversationid)

  if (conversationid && stored.isPending) return <Loading label="Loading conversation" />
  if (conversationid && stored.error)
    return (
      <div className="p-6">
        <Failed title="Conversation not found" failure={stored.error} />
      </div>
    )

  return (
    // Remounting on a thread change is what resets the transcript; there is no reset to write.
    <Thread
      key={conversationid ?? "new"}
      projectid={projectid}
      conversationid={conversationid}
      saved={stored.data?.messages ?? []}
    />
  )
}

function Thread({
  projectid,
  conversationid,
  saved,
}: {
  projectid: string
  conversationid: string | undefined
  saved: Turn[]
}) {
  const navigate = useNavigate()
  const docs = useDocuments(projectid)
  const upload = useUpload(projectid)
  const started = useCallback(
    (id: string) => navigate(`/projects/${projectid}/c/${id}`, { replace: true }),
    [navigate, projectid],
  )
  const { pending, error, ask } = useChat(projectid, conversationid, started)
  // Keep the exchange visible until the cache delivers its saved copy.
  const live = pending.filter((turn) => !saved.some((message) => message.id === turn.id))
  const turns = [...saved, ...live]
  const streaming = live.length > 0

  // Stored citations carry a document id; the live ones carry the name. This covers both.
  const names = useMemo(
    () => new Map(docs.data?.map((doc) => [doc.id, `${doc.filename} · v${doc.version}`])),
    [docs.data],
  )
  const queued = docs.data?.filter(indexing).length
  const ready = docs.data?.some((doc) => doc.state === "indexed")
  const empty = turns.length === 0

  return (
    <>
      {empty ? (
        <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-4 overflow-y-auto px-5 py-6 text-center">
          <img alt="" src="/favicon.svg" className="mb-2 size-12" />
          <h1 className="font-heading text-3xl font-medium tracking-tight sm:text-[2.6rem]">
            {ready ? "What would you like to know?" : queued ? "Reading your documents" : "Start with a document"}
          </h1>
          {docs.error ? <Failed title="Documents unavailable" failure={docs.error} /> : (
            <p className="max-w-sm text-sm leading-6 text-muted-foreground">
              {ready ? "Ask a question and follow the citations back to your sources."
                : queued ? "You can ask a question as soon as indexing finishes."
                : "Attach a file below to ask questions and get answers with citations."}
            </p>
          )}
          {ready && (
            <div className="mt-2 flex flex-wrap justify-center gap-2">
              <Button variant="secondary" className="rounded-full" onClick={() => ask("Summarize the main points in these documents.")}>
                <ScanText /> Summarize
              </Button>
              <Button variant="secondary" className="rounded-full" onClick={() => ask("What action items are mentioned in these documents?")}>
                <ListChecks /> Find action items
              </Button>
            </div>
          )}
        </div>
      ) : (
        <MessageScrollerProvider autoScroll defaultScrollPosition="end">
          <MessageScroller className="min-h-0 flex-1">
            <MessageScrollerViewport aria-label="Conversation">
              <MessageScrollerContent className="mx-auto w-full max-w-3xl px-4 py-6">
                {turns.map((turn, index) => (
                  <MessageScrollerItem key={turn.id} messageId={turn.id}>
                    <Message align={turn.role === "user" ? "end" : "start"}>
                      <MessageContent>
                        <Bubble
                          align={turn.role === "user" ? "end" : "start"}
                          variant={turn.role === "user" ? "secondary" : "ghost"}
                        >
                          <BubbleContent className="text-[15px] leading-7">
                            {turn.role === "user" ? (
                              turn.content
                            ) : turn.content ? (
                              <Answer content={turn.content} sources={turn.citations} names={names} />
                            ) : (
                              streaming && (
                                <Marker>
                                  <MarkerIcon>
                                    <Spinner />
                                  </MarkerIcon>
                                  <MarkerContent>Reading the documents</MarkerContent>
                                </Marker>
                              )
                            )}
                          </BubbleContent>
                        </Bubble>
                        {turn.role === "assistant" && (
                          <>
                            <Sources content={turn.content} sources={turn.citations} names={names} />
                            {conversationid && index < saved.length && (
                              <Feedback thread={conversationid} reply={turn} />
                            )}
                          </>
                        )}
                      </MessageContent>
                    </Message>
                  </MessageScrollerItem>
                ))}
              </MessageScrollerContent>
            </MessageScrollerViewport>
            <MessageScrollerButton />
          </MessageScroller>
        </MessageScrollerProvider>
      )}

      <div className="mx-auto flex w-full max-w-3xl shrink-0 flex-col gap-2 px-4 pb-5 sm:pb-7">
        {ready && !queued && (
          <Link to={`/projects/${projectid}/documents`} className="flex items-center gap-1.5 self-start rounded-md px-2 py-1 text-xs text-muted-foreground hover:text-primary">
            <Files className="size-3.5" /> Project documents
          </Link>
        )}
        {error && (
          <div className="flex items-center gap-2">
            <Failed title="The answer stopped" failure={new Error(error.message)} />
            <Button variant="secondary" onClick={() => ask(error.question, error.stored)}>Try again</Button>
          </div>
        )}
        {upload.error && <Failed title="Upload rejected" failure={upload.error} />}
        {!!queued && (
          <Marker>
            <MarkerIcon>
              <Spinner />
            </MarkerIcon>
            <MarkerContent>
              Indexing {queued} {queued === 1 ? "document" : "documents"}
            </MarkerContent>
          </Marker>
        )}
        <Prompt ready={!!ready} busy={streaming} uploading={upload.isPending} onsend={ask} onattach={(file) => upload.mutate(file)} />
      </div>
    </>
  )
}

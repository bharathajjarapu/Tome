import { Children, memo, useMemo, type ComponentProps, type ReactNode } from "react"
import { ThumbsDown, ThumbsUp } from "lucide-react"
import { Streamdown } from "streamdown"

import { useFeedback, type Message, type Source } from "@/api/queries"
import { Preview } from "@/components/preview"
import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"

type Evidence = { sources: Source[]; names: Map<string, string> }

/** Use the exact version when the project list has loaded. */
function title(source: Source, names: Map<string, string>) {
  return names.get(source.document_id) ?? source.document_name ?? "Document"
}

/** Show every retrieved passage, including those the model did not cite. */
export const Sources = memo(function Sources({ sources, names, content }: Evidence & { content: string }) {
  if (!sources.length) return null
  return (
    <Collapsible>
      <CollapsibleTrigger
        render={<Button variant="ghost" size="xs" className="text-muted-foreground" />}
      >
        Inspect retrieval · {sources.length} {sources.length === 1 ? "passage" : "passages"}
      </CollapsibleTrigger>
      <CollapsibleContent className="mt-1 flex flex-col gap-2">
        {sources.map((source) => {
          const name = title(source, names)
          const label = source.number ? `【${source.number}】` : ""
          return (
            <figure key={source.chunk_id} className="rounded-xl bg-muted px-4 py-3 text-xs">
              <figcaption>
                <Preview id={source.document_id} title={name} chunk={source.chunk_id}>
                  {label} {name}
                  {source.section && ` — ${source.section}`}
                  {source.page != null && ` — page ${source.page}`}
                </Preview>
              </figcaption>
              <blockquote className="my-1 text-muted-foreground">{source.snippet}</blockquote>
              {label && (
                <p className="tabular-nums">
                  {content.includes(label) ? "Cited" : "Retrieved only"}
                  {source.rank != null && ` · Search #${source.rank}`}
                  {source.score != null && ` → Reranked #${source.number} · Score ${source.score.toFixed(2)}`}
                </p>
              )}
            </figure>
          )
        })}
      </CollapsibleContent>
    </Collapsible>
  )
})

/** Resolve markers against this reply's sources without rewriting Markdown or code. */
function renderers(names: Map<string, string>, sources: Source[]): ComponentProps<typeof Streamdown>["components"] {
  function cite(children: ReactNode) {
    return Children.map(children, (child) => {
      if (typeof child !== "string") return child
      return child.split(/(【[0-9]+】)/).map((part, index) => {
        if (index % 2 === 0) return part
        const source = sources.find((item) => part === `【${item.number}】`)
        if (!source) return part
        return (
          <Preview
            key={index}
            id={source.document_id}
            title={title(source, names)}
            chunk={source.chunk_id}
          >
            <sup className="rounded bg-accent px-1 text-xs text-primary">{source.number}</sup>
          </Preview>
        )
      })
    })
  }

  return {
    // Remote images in model output could leak document content without a click.
    img: () => null,
    p: ({ children }) => <p>{cite(children)}</p>,
    li: ({ children }) => <li>{cite(children)}</li>,
    strong: ({ children }) => <strong>{cite(children)}</strong>,
    em: ({ children }) => <em>{cite(children)}</em>,
    th: ({ children }) => <th className="border p-2 text-left">{cite(children)}</th>,
    td: ({ children }) => <td className="border p-2">{cite(children)}</td>,
    h1: ({ children }) => <h1 className="text-2xl font-semibold">{cite(children)}</h1>,
    h2: ({ children }) => <h2 className="text-xl font-semibold">{cite(children)}</h2>,
    h3: ({ children }) => <h3 className="text-lg font-semibold">{cite(children)}</h3>,
    h4: ({ children }) => <h4 className="font-semibold">{cite(children)}</h4>,
    h5: ({ children }) => <h5 className="font-semibold">{cite(children)}</h5>,
    h6: ({ children }) => <h6 className="font-semibold">{cite(children)}</h6>,
  }
}

/** Keep an open preview mounted while more tokens arrive. */
export const Answer = memo(function Answer({ content, names, sources }: Evidence & { content: string }) {
  const components = useMemo(() => renderers(names, sources), [names, sources])
  return (
    <Streamdown mode="streaming" className="space-y-3" components={components}>
      {content}
    </Streamdown>
  )
})

/** Click the selected rating again to clear it. */
export function Feedback({ thread, reply }: { thread: string; reply: Message }) {
  const vote = useFeedback(thread, reply.id)
  return (
    <div className="flex items-center gap-1 text-muted-foreground">
      {[true, false].map((helpful) => {
        const selected = reply.helpful === helpful
        const label = helpful ? "Helpful" : "Not helpful"
        return (
          <Button
            key={label}
            aria-label={label}
            aria-pressed={selected}
            title={label}
            variant={selected ? "secondary" : "ghost"}
            size="icon-xs"
            disabled={vote.isPending}
            onClick={() => vote.mutate(selected ? null : helpful)}
          >
            {helpful ? <ThumbsUp /> : <ThumbsDown />}
          </Button>
        )
      })}
      {vote.error && <span role="alert" className="text-xs">Could not save rating</span>}
    </div>
  )
}

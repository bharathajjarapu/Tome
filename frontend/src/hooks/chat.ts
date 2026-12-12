import { useCallback, useEffect, useRef, useState } from "react"
import { useQueryClient } from "@tanstack/react-query"

import { post, type Schemas } from "@/api/client"
import type { Conversation, Message, Source } from "@/api/queries"
import { sse } from "@/api/stream"

/** Keep only the in-flight exchange outside the saved conversation. */
export function useChat(
  projectid: string,
  conversationid: string | undefined,
  onstarted: (conversationid: string) => void,
) {
  const client = useQueryClient()
  const [pending, setPending] = useState<Message[]>([])
  const [error, setError] = useState<{ message: string; question: string; stored?: Schemas["ChatOut"] }>()
  const inflight = useRef<AbortController | null>(null)

  useEffect(() => () => inflight.current?.abort(), [])

  const ask = useCallback(
    async (question: string, stored?: Schemas["ChatOut"]) => {
      if (inflight.current) return
      setError(undefined)
      let prompt: Message = { id: "prompt", role: "user", content: question, citations: [] }
      let reply: Message = { id: "reply", role: "assistant", content: "", citations: [] }
      setPending([prompt, reply])
      const controller = new AbortController()
      inflight.current = controller
      let thread = conversationid
      let paint: number | undefined
      try {
        // A failed stream can reuse the saved question without posting it twice.
        stored ??= await post<Schemas["ChatOut"]>(`/projects/${projectid}/chat`, {
          question,
          conversation_id: thread ?? null,
        })
        thread = stored.conversation_id
        prompt = { ...prompt, id: stored.message_id }
        let saved: string | undefined
        for await (const frame of sse(
          `/projects/${projectid}/chat/stream?message_id=${prompt.id}`,
          controller.signal,
        )) {
          const data: unknown = JSON.parse(frame.data)
          if (frame.event === "message_start") {
            const { reply_id } = data as { reply_id?: string }
            reply = { ...reply, id: reply_id ?? reply.id }
          } else if (frame.event === "token") {
            reply = { ...reply, content: reply.content + (data as { text: string }).text }
          } else if (frame.event === "citation") {
            reply = { ...reply, citations: [...reply.citations, data as Source] }
          } else if (frame.event === "error") {
            throw new Error((data as { detail?: string }).detail || "The answer could not be generated")
          } else if (frame.event === "message_end") {
            saved = (data as { message_id: string }).message_id
            reply = { ...reply, id: saved }
          }
          // Coalesce bursts of tokens and citations into one update per display frame.
          paint ??= requestAnimationFrame(() => {
            paint = undefined
            setPending([prompt, reply])
          })
        }
        if (!saved) throw new Error("The answer ended before it was finished")

        setPending([prompt, reply])
        const id = thread
        client.setQueryData<Conversation>(["conversation", id], (current) => ({
          id,
          project_id: projectid,
          messages: [...(current?.messages ?? []).filter((turn) => turn.id !== prompt.id), prompt, reply],
        }))
        if (!conversationid) client.invalidateQueries({ queryKey: ["conversations", projectid] })
        onstarted(thread)
      } catch (failure) {
        if (!controller.signal.aborted) {
          setError({
            message: failure instanceof Error ? failure.message : "The answer could not be streamed",
            question,
            stored,
          })
        }
        if (thread) client.invalidateQueries({ queryKey: ["conversation", thread] })
        client.invalidateQueries({ queryKey: ["conversations", projectid] })
        setPending([])
      } finally {
        inflight.current = null
        if (paint !== undefined) cancelAnimationFrame(paint)
      }
    },
    [client, conversationid, onstarted, projectid],
  )

  return { pending, error, ask }
}

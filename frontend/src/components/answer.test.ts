import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { expect, test } from "vitest"

import { Answer } from "@/components/answer"

test("only a matching source opens a preview, even after an earlier version is deleted", () => {
  const html = renderToStaticMarkup(createElement(Answer, {
    content: "Old claim 【1】. Current claim 【2】. Unknown 【9】. Example `【2】`.",
    sources: [{ document_id: "guide", chunk_id: "retention", number: 2, snippet: "90 days" }],
    names: new Map([["guide", "Guide · v2"]]),
  }))
  expect(html.match(/aria-label="Preview Guide · v2"/g)).toHaveLength(1)
  expect(html).toContain("【1】")
  expect(html).toContain("【9】")
})

test("markers work inside emphasis, headings and tables", () => {
  const html = renderToStaticMarkup(createElement(Answer, {
    content: "## Notes 【1】\n\n**Bold 【1】** and *italic 【1】*\n\n| Title 【1】 |\n| --- |\n| Row 【1】 |",
    sources: [{ document_id: "guide", chunk_id: "first", number: 1, snippet: "Notes" }],
    names: new Map([["guide", "Guide"]]),
  }))
  expect(html.match(/aria-label="Preview Guide"/g)).toHaveLength(5)
})

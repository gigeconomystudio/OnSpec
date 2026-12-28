// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import { test } from "node:test"
import assert from "node:assert/strict"
import { SOURCE_RELEASE, suggestionBody, validateSuggestion } from "../src/validate.js"

export function goodSource(over = {}) {
  return {
    release: SOURCE_RELEASE,
    version: "OnSpec 0.2.0 (abc1234)",
    source: {
      part: "Arturia KeyStep", match: "usb 1c75:0288", kind: "maker-download",
      url: "https://www.arturia.com/support/downloads-manuals/product/keystep",
      version: "1.1.0.28", before: "1.0.1", after: "1.1.0.28", result: "updated", platform: "Windows",
      steps: ["Installed MIDI Control Center.", "Chose Device > Firmware Update."],
      fix: "MIDI Control Center from https://www.arturia.com installs it.",
      checked_by: "ChatGPT GPT-5",
      ...over.source,
    },
    ...Object.fromEntries(Object.entries(over).filter(([k]) => k !== "source")),
  }
}

const refused = (s) => assert.notEqual(validateSuggestion(s), null, JSON.stringify(s).slice(0, 300))

test("an agent's report is accepted", () => {
  assert.equal(validateSuggestion(goodSource()), null)
  assert.equal(validateSuggestion(goodSource({ source: { match: "", result: "not-updated", after: "" } })), null)
})

const TODAYS_LINES = ["OnSpec 0.5.4 (2675e71)", "OnSpec 0.5.4 (2675e71), 1 file changed",
  "OnSpec 0.5.4 (2675e71), 12 files changed, with firmware versions from GitHub at 1a2b3c4",
  "OnSpec 0.5.3 (fca96cd), with firmware versions from GitHub at 1a2b3c4"]
const BAD_LINES = ["OnSpec 0.5.4 (2675e71), banana", "OnSpec 0.5.4, 1 files changed http://x"]

test("today's version lines are accepted from an agent's report", () => {
  for (const version of TODAYS_LINES) assert.equal(validateSuggestion(goodSource({ version })), null, version)
  for (const version of BAD_LINES) refused(goodSource({ version }))
})

test("the release, version and every field are checked", () => {
  refused(goodSource({ release: "yes" }))
  refused(goodSource({ version: "OnSpec banana" }))
  refused(goodSource({ source: { kind: "forum" } }))
  refused(goodSource({ source: { url: "http://insecure.example/x" } }))
  refused(goodSource({ source: { url: "https://two.example https://links.example" } }))
  refused(goodSource({ source: { result: "maybe" } }))
  refused(goodSource({ source: { result: "updated", after: "" } }))
  refused(goodSource({ source: { fix: "" } }))
  refused(goodSource({ source: { checked_by: "" } }))
  refused(goodSource({ source: { match: "usb nope" } }))
  refused(goodSource({ source: { steps: Array(13).fill("a step") } }))
  refused(goodSource({ source: { steps: ["x".repeat(201)] } }))
  refused(goodSource({ source: { extra: "field" } }))
  refused(goodSource({ source: { fix: "```" } }))
  refused(goodSource({ source: { part: "line\nbreak" } }))
})

test("links only where they can't become clickable spam", () => {
  refused(goodSource({ source: { part: "see https://spam.example" } }))
  refused(goodSource({ source: { checked_by: "www.spam.example" } }))
  refused(goodSource({ source: { platform: "http://spam.example" } }))
})

test("the issue fences the link, the steps and the fix", () => {
  const body = suggestionBody(goodSource())
  assert.match(body, /### Link\n\n```\nhttps:\/\/www\.arturia\.com\/support\/downloads-manuals\/product\/keystep\n```/)
  assert.match(body, /### What happened\n\nupdated, 1\.0\.1 → 1\.1\.0\.28, on Windows/)
  assert.match(body, /```\n1\. Installed MIDI Control Center\.\n2\. Chose Device > Firmware Update\.\n```/)
  assert.ok(body.endsWith(`- [x] ${SOURCE_RELEASE}\n`))
})

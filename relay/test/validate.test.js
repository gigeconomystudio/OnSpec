// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import { test } from "node:test"
import assert from "node:assert/strict"
import { RELEASE, issueBody, validate } from "../src/validate.js"

export function good(over = {}) {
  return {
    title: "Hardware: 2 parts without a profile (ROG STRIX B550-I GAMING)",
    release: RELEASE,
    fields: {
      parts: "- cpu: AMD Ryzen 9 5900X 12-Core Processor: matches AMD Ryzen 9 5900X (Zen 3, Vermeer)\n" +
             "- device: Evision RGB Keyboard: no profile yet",
      profiles: 'schema = 1\nkind = "usb"\nname = "Evision RGB Keyboard"\n\n[match]\nusb = ["320f:5000"]',
      results: "pass memory.speed: 3600 MT/s (spec up to 3600 MT/s)",
      version: "OnSpec 0.1.0 (87df29e)",
      ...over.fields,
    },
    ...Object.fromEntries(Object.entries(over).filter(([k]) => k !== "fields")),
  }
}

const refused = (sub) => assert.notEqual(validate(sub), null, JSON.stringify(sub).slice(0, 200))

const TODAYS_LINES = ["OnSpec 0.5.4 (2675e71)", "OnSpec 0.5.4 (2675e71), 1 file changed",
  "OnSpec 0.5.4 (2675e71), 12 files changed, with firmware versions from GitHub at 1a2b3c4",
  "OnSpec 0.5.3 (fca96cd), with firmware versions from GitHub at 1a2b3c4"]
const BAD_LINES = ["OnSpec 0.5.4 (2675e71), banana", "OnSpec 0.5.4, 1 files changed http://x"]

test("a real submission is accepted", () => {
  assert.equal(validate(good()), null)
  assert.equal(validate(good({ fields: { notes: "The BIOS row looks wrong" } })), null)
})

test("the public domain release is required, word for word", () => {
  refused(good({ release: undefined }))
  refused(good({ release: "yes" }))
})

test("the title must be a hardware title on one line", () => {
  refused(good({ title: "Buy cheap watches" }))
  refused(good({ title: "Hardware: x\nmore" }))
  refused(good({ title: "Hardware: " + "x".repeat(300) }))
})

test("only the form's fields, as text, with parts and version required", () => {
  refused(good({ fields: { extra: "x" } }))
  refused(good({ fields: { parts: undefined } }))
  refused(good({ fields: { version: undefined } }))
  refused(good({ fields: { results: 5 } }))
  refused({ title: good().title, release: RELEASE, fields: "parts" })
  refused(null)
})

test("parts lines must look like OnSpec's", () => {
  refused(good({ fields: { parts: "hello there" } }))
  refused(good({ fields: { parts: "- spaceship: Warp core: no profile yet" } }))
  refused(good({ fields: { parts: "" } }))
})

test("the version must be OnSpec's", () => {
  refused(good({ fields: { version: "Totally 9" } }))
  assert.equal(validate(good({ fields: { version: "OnSpec 0.1.0" } })), null)
})

test("today's version lines: changed files and GitHub's firmware versions", () => {
  for (const version of TODAYS_LINES) assert.equal(validate(good({ fields: { version } })), null, version)
  for (const version of BAD_LINES) refused(good({ fields: { version } }))
})

test("no links anywhere", () => {
  refused(good({ fields: { notes: "see https://spam.example" } }))
  refused(good({ fields: { notes: "visit www.spam.example" } }))
  refused(good({ fields: { results: "pass x: http://a.b" } }))
  refused(good({ title: "Hardware: https://x.y" }))
})

test("notes are short, and nothing can break out of its code block", () => {
  refused(good({ fields: { notes: "x".repeat(501) } }))
  refused(good({ fields: { notes: "```\n# Title" } }))
  refused(good({ fields: { profiles: "x".repeat(40000) } }))
})

test("the issue body matches what onspec submit writes", () => {
  const body = issueBody(good({ fields: { notes: "hi" } }).fields)
  assert.match(body, /^### Parts\n\n```\n- cpu: /)
  assert.match(body, /### Anything else\n\n```\nhi\n```/)
  assert.ok(body.endsWith(`### Public domain\n\n- [x] ${RELEASE}\n`))
  assert.ok(body.indexOf("### Draft profiles") < body.indexOf("### Check results"))
})

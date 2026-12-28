// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// What the relay accepts: an OnSpec hardware submission and nothing else.
// Mirrors engine/onspec/submit.py (RELEASE, FIELDS, HEADINGS and the issue body).

export const RELEASE = "I release this hardware submission to the public domain (CC0 1.0)"
const FIELDS = ["parts", "profiles", "results", "version", "notes"]
const HEADINGS = { parts: "Parts", profiles: "Draft profiles for parts without one", results: "Check results",
                   version: "OnSpec version", notes: "Anything else" }
const LIMITS = { parts: 8000, profiles: 30000, results: 20000, version: 100, notes: 500 }
const KINDS = ["cpu", "board", "memory", "gpu", "storage", "display", "network", "device"]
const PART_LINE = new RegExp(`^- (${KINDS.join("|")}): .+$`)
// "OnSpec 0.5.4 (2675e71)", then how many files were changed, then the commit of GitHub's firmware versions
const VERSION = /^OnSpec \d+\.\d+\.\d+( \([0-9a-f]{4,40}\))?(, \d+ files? changed)?(, with firmware versions from GitHub at [0-9a-f]{4,40})?$/
const LINK = /https?:|www\./i

// null when acceptable, otherwise why not.
export function validate(sub) {
  if (!sub || typeof sub !== "object" || Array.isArray(sub)) return "not a submission"
  if (sub.release !== RELEASE) return "the public domain release is missing"
  const { title, fields } = sub
  if (typeof title !== "string" || !title.startsWith("Hardware: ") || title.length > 200 || /[\r\n]/.test(title))
    return "bad title"
  if (LINK.test(title)) return "links are not accepted"
  if (!fields || typeof fields !== "object" || Array.isArray(fields)) return "no fields"
  for (const key of Object.keys(fields)) {
    if (!FIELDS.includes(key)) return `unknown field ${key}`
    const value = fields[key]
    if (typeof value !== "string") return `${key} is not text`
    if (value.length > LIMITS[key]) return `${key} is too long`
    if (value.includes("```")) return `${key} can't contain code fences`
    if (LINK.test(value)) return "links are not accepted"
  }
  if (!fields.parts || !fields.version) return "parts and version are required"
  const lines = fields.parts.split("\n")
  if (lines.length > 100 || !lines.every((line) => PART_LINE.test(line))) return "parts don't look like OnSpec's"
  if (!VERSION.test(fields.version)) return "not an OnSpec version"
  return null
}

export function issueBody(fields) {
  const sections = FIELDS.filter((k) => k in fields).map((k) => `### ${HEADINGS[k]}\n\n\`\`\`\n${fields[k]}\n\`\`\``)
  return sections.join("\n\n") + `\n\n### Public domain\n\n- [x] ${RELEASE}\n`
}

// An agent's update report (Fix With Agent): mirrors engine/onspec/suggest.py.
export const SOURCE_RELEASE = "I release this suggestion to the public domain (CC0 1.0)"
const SOURCE_KINDS = {
  "maker-page": "The maker's page that lists the newest firmware",
  "maker-download": "The maker's updater or firmware download",
  "linux-package": "A Linux package that updates it (Arch repository or AUR)",
  "fwupd": "fwupd's catalog (LVFS)",
  "maker-repo": "The maker's own code repository (GitHub, GitLab…)",
  "none-published": "The maker says no firmware updates exist for it",
}
const RESULTS = ["updated", "already-newest", "not-updated"]
const SOURCE_FIELDS = ["part", "match", "kind", "url", "version", "before", "after", "result", "platform", "steps",
                       "fix", "checked_by"]
const ONE_LINE = { part: 120, match: 20, version: 60, before: 60, after: 60, platform: 60, checked_by: 80 }
const SOURCE_URL = /^https:\/\/[^\s<>"'`]{4,400}$/
const USB_MATCH = /^(usb [0-9a-f]{4}:[0-9a-f]{4})?$/

// null when acceptable, otherwise why not.
export function validateSuggestion(s) {
  if (!s || typeof s !== "object" || Array.isArray(s)) return "not a suggestion"
  if (s.release !== SOURCE_RELEASE) return "the public domain release is missing"
  if (typeof s.version !== "string" || !VERSION.test(s.version)) return "not an OnSpec version"
  const f = s.source
  if (!f || typeof f !== "object" || Array.isArray(f)) return "no report"
  for (const key of Object.keys(f)) if (!SOURCE_FIELDS.includes(key)) return `unknown field ${key}`
  for (const [key, limit] of Object.entries(ONE_LINE)) {
    const v = f[key] ?? ""
    if (typeof v !== "string" || v.length > limit || /[\r\n]/.test(v)) return `${key} is not one short line`
    if (LINK.test(v)) return "links are not accepted there"
  }
  if (typeof f.fix !== "string" || !f.fix || f.fix.length > 500) return "fix is required, up to 500 characters"
  if (!Array.isArray(f.steps) || f.steps.length > 12 ||
      !f.steps.every((x) => typeof x === "string" && x.length <= 200 && !/[\r\n]/.test(x))) return "bad steps"
  if ([f.fix, ...f.steps, ...Object.keys(ONE_LINE).map((k) => f[k] ?? "")].some((v) => v.includes("```")))
    return "no code fences"
  if (!f.part || !f.checked_by) return "part and checked_by are required"
  if (!USB_MATCH.test(f.match ?? "")) return "match must be a USB id or blank"
  if (!(f.kind in SOURCE_KINDS)) return "unknown kind"
  if (typeof f.url !== "string" || !SOURCE_URL.test(f.url)) return "url must be one https link"
  if (!RESULTS.includes(f.result)) return "unknown result"
  if (f.result === "updated" && !f.after) return "an update needs the version after it"
  return null
}

export function suggestionBody(s) {
  const f = s.source
  const fenced = (text) => "```\n" + text + "\n```"
  const versions = f.after ? `, ${f.before || "?"} → ${f.after}` : (f.before ? `, from ${f.before}` : "")
  const outcome = f.result + versions + (f.platform ? `, on ${f.platform}` : "")
  const steps = f.steps.map((x, i) => `${i + 1}. ${x.replace(/^\d+[.)]\s*/, "")}`).join("\n") || "(none)"
  const sections = [["Part", f.part], ["OnSpec's id for it", f.match || "_No response_"],
                    ["What the link is", SOURCE_KINDS[f.kind]], ["Link", fenced(f.url)],
                    ["Newest version it shows", f.version || "_No response_"], ["What happened", outcome],
                    ["Steps", fenced(steps)], ["Fix for OnSpec", fenced(f.fix)], ["Checked by", f.checked_by],
                    ["OnSpec version", s.version]]
  return sections.map(([h, v]) => `### ${h}\n\n${v}`).join("\n\n") + `\n\n### Public domain\n\n- [x] ${SOURCE_RELEASE}\n`
}

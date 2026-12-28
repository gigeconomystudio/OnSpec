// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// OnSpec's submission relay: lets people without a GitHub account share their hardware.
// It accepts two things, an OnSpec hardware submission (/submit) and an agent's update report
// (/suggest, from Fix With Agent), and files each as an issue from the OnSpec bot GitHub App. A
// hardware submission is also kept in the relay's own store (the shares table), which the profile
// database is built from; past the day's ceiling for issues it is kept there only.
// Each request is written to a private log (Cloudflare D1, binding LOG): the sender's address, the
// time, what was asked and what happened, and the OnSpec version line (which names the plugin's
// commit). A plugin's request for the profile database's manifest (GET /v1/manifest.json) is
// counted there too, one row per address per month. The log is for the maintainers' technical
// review, is never published and never goes to GitHub. After LOG_DAYS its rows are deleted, and a
// kept share loses its address. The address also feeds Cloudflare's per-address rate limit.
// Separately the relay stores a fingerprint of each parts list (30 days, so repeats are dropped)
// and a count of today's issues (the daily ceiling). The repeat marker for a share is a hash of its
// parts list with the sender's network; nothing there holds the address itself. Kept shares are
// counted from the store: so many a day in all, and so many from one network.
import { fileIssue } from "./github.js"
import { issueBody, suggestionBody, validate, validateSuggestion } from "./validate.js"

const MAX_BYTES = 65536
const SEEN_DAYS = 30
// The LOG database's tables, made once by the maintainers' deploy script:
//   requests  (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, address TEXT, path TEXT, status INTEGER,
//              outcome TEXT, fingerprint TEXT, url TEXT, version TEXT)
//   refreshes (month TEXT, address TEXT, count INTEGER, first_at TEXT, last_at TEXT, version TEXT,
//              PRIMARY KEY (month, address))
//   shares    (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, address TEXT, network TEXT, fingerprint TEXT,
//              title TEXT, body TEXT, version TEXT, url TEXT; one row per fingerprint and network)
export const LOG_DAYS = 365

const reply = (status, data) => Response.json(data, { status })

// An address as its network: every address in one IPv6 /64 (one home or office) is one sender.
// An IPv4 address, also when written inside an IPv6 one, stands alone.
export function network(address) {
  const text = String(address || "").toLowerCase()
  const mapped = /^::ffff:(\d+\.\d+\.\d+\.\d+)$/.exec(text)
  if (mapped) return mapped[1]
  if (!text.includes(":")) return text
  const [head, tail = ""] = text.split("::")
  const left = head ? head.split(":") : []
  const right = text.includes("::") ? (tail ? tail.split(":") : []) : []
  const groups = [...left, ...Array(Math.max(0, 8 - left.length - right.length)).fill("0"), ...right]
  if (groups.length !== 8 || !groups.every((g) => /^[0-9a-f]{1,4}$/.test(g))) return text
  return groups.slice(0, 4).map((g) => g.replace(/^0+(?=.)/, "")).join(":") + "::/64"
}

async function fingerprint(text) {
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text))
  return [...new Uint8Array(hash)].map((b) => b.toString(16).padStart(2, "0")).join("")
}

async function answer(request, env, deps, note) {
  const fetch = deps.fetch || globalThis.fetch
  const path = deps.path ?? new URL(request.url).pathname
  const kind = { "/submit": "hardware", "/suggest": "source" }[path]
  if (!kind) return reply(404, { error: "not found" })
  if (request.method !== "POST") return reply(405, { error: "POST a submission" })
  if (Number(request.headers.get("content-length") || 0) > MAX_BYTES) return reply(413, { error: "too large" })
  const raw = await request.text()
  if (raw.length > MAX_BYTES) return reply(413, { error: "too large" })

  const { success } = await env.PER_ADDRESS.limit({ key: note.network })
  if (!success) return reply(429, { error: "too many submissions; try again later" })

  let sub
  try { sub = JSON.parse(raw) } catch { return reply(400, { error: "not JSON" }) }
  note.version = oneLine(kind === "hardware" ? sub?.fields?.version : sub?.version)
  const problem = kind === "hardware" ? validate(sub) : validateSuggestion(sub)
  if (problem) return reply(400, { error: problem })

  const seen = kind === "hardware" ? sub.fields.parts.split("\n").sort().join("\n")
    : ["source", sub.source.part, sub.source.match, sub.source.url, sub.source.result, sub.source.after].join("\n")
  note.fingerprint = await fingerprint(seen)
  // A repeat is the same parts from the same network. From another network it is a second computer
  // of that model, which counts. (An agent's report is the same whoever sends it.)
  const seenKey = kind === "hardware" ? `seen:${await fingerprint(`${seen}\n${note.network}`)}` : `seen:${note.fingerprint}`
  if (await env.SEEN.get(seenKey)) return reply(200, { sent: true, url: "", duplicate: true })

  const full = () => reply(503, { error: "the relay is full for today" })
  const day = note.now.toISOString().slice(0, 10)
  const dayKey = `day:${day}`
  const today = Number(await env.SEEN.get(dayKey)) || 0
  const issues = today < Number(env.DAILY_CAP || 50)       // GitHub takes only so many issues a day

  if (kind !== "hardware") {
    if (!issues) return full()
    const url = await fileIssue(env, `Update source: ${sub.source.part}`, suggestionBody(sub), fetch,
                                ["update-source", "via-relay"])
    if (url === null) return reply(502, { error: "GitHub didn't take it" })
    await env.SEEN.put(seenKey, "1", { expirationTtl: SEEN_DAYS * 86400 })
    await env.SEEN.put(dayKey, String(today + 1), { expirationTtl: 2 * 86400 })
    note.url = url
    return reply(200, { sent: true, url })
  }

  // A hardware share is kept in the relay's own store, which the profile database is built from,
  // and is also filed as an issue while the day's issues last. Kept is enough: an issue is for
  // people to read. The store has its own, larger, ceiling.
  let room = false
  if (env.LOG) {
    try {      // counted from the store itself: a counter beside it could lag behind requests arriving together
      const since = `${day}T00:00:00.000Z`
      const count = (sql, ...args) => env.LOG.prepare(sql).bind(...args).first()
      const all = await count("SELECT COUNT(*) AS n FROM shares WHERE at >= ?", since)
      if (all.n >= Number(env.STORE_CAP || 1000)) return full()
      const mine = await count("SELECT COUNT(*) AS n FROM shares WHERE at >= ? AND network = ?", since, note.network)
      if (mine.n >= Number(env.NETWORK_CAP || 20)) return reply(429, { error: "too many shares from this network today" })
      room = true
    } catch { /* the store can't be read: an issue or nothing */ }
  }
  const body = issueBody(sub.fields)
  const url = issues ? await fileIssue(env, sub.title, body, fetch) : null
  const kept = room && await keep(env, note, sub.title, body, url || "")
  if (!url && !kept) return issues ? reply(502, { error: "GitHub didn't take it" }) : full()
  await env.SEEN.put(seenKey, "1", { expirationTtl: SEEN_DAYS * 86400 })
  if (url) await env.SEEN.put(dayKey, String(today + 1), { expirationTtl: 2 * 86400 })
  note.url = url || ""
  if (!url) note.outcome = "kept"
  return reply(200, { sent: true, url: url || "" })
}

// One row per accepted hardware share in the store. False when it couldn't be written.
async function keep(env, note, title, body, url) {
  if (!env.LOG) return false
  try {
    // OR IGNORE: the store holds one share per parts list per network (its unique index), so two
    // requests arriving together leave one row.
    await env.LOG.prepare("INSERT OR IGNORE INTO shares (at, address, network, fingerprint, title, body, version, url) " +
                          "VALUES (?, ?, ?, ?, ?, ?, ?, ?)")
      .bind(note.now.toISOString(), note.address, note.network, note.fingerprint, title, body, note.version, url).run()
    return true
  } catch { return false }
}

const oneLine = (v) => (typeof v === "string" ? v.replace(/[\r\n]/g, " ").slice(0, 100) : "")

// The profile database's manifest and its signature, passed on from where the database is hosted
// (DATABASE_ORIGIN), so each plugin's refresh is one logged request. The shards a plugin fetches
// next come straight from the host and are not logged: the log shows that a computer refreshed,
// never which parts it has.
const MANIFEST = /^\/v1\/manifest\.json(\.sig)?$/

async function manifest(request, env, deps, note) {
  note.version = oneLine(request.headers.get("user-agent"))
  note.outcome = "manifest"
  if (!env.DATABASE_ORIGIN) return reply(404, { error: "not found" })
  // Its own per-address limit (a refresh is two requests), so refreshes and shares don't crowd each
  // other out. A refused request asks the host nothing and leaves no log row.
  if (env.MANIFEST_LIMIT && !(await env.MANIFEST_LIMIT.limit({ key: note.network })).success) {
    note.skipLog = true
    return reply(429, { error: "too many requests; try again later" })
  }
  // Through the database Worker's binding when there is one: Cloudflare refuses a plain fetch from
  // one Worker to another on the same account's workers.dev address.
  const fetch = env.DATABASE ? (url) => env.DATABASE.fetch(url) : deps.fetch || globalThis.fetch
  let res
  try { res = await fetch(env.DATABASE_ORIGIN.replace(/\/+$/, "") + note.path) } catch { res = null }
  if (!res || !res.ok) {
    note.outcome = "manifest unavailable"
    return reply(502, { error: "the database is unavailable" })
  }
  // A refresh asks for the manifest and its signature: counted once, on the manifest.
  if (note.path.endsWith(".sig")) note.skipLog = true
  else note.refresh = true
  return new Response(res.body, { status: 200, headers: {
    "content-type": note.path.endsWith(".sig") ? "text/plain" : "application/json", "cache-control": "no-store" } })
}

// One row per request in the private log. A log that can't be written never stops a submission.
async function record(env, note, res, now) {
  if (!env.LOG || note.skipLog) return
  let outcome = note.outcome || ""
  if (!outcome) try {
    const data = await res.clone().json()
    outcome = data.error || (data.duplicate ? "duplicate" : data.sent ? "filed" : "")
  } catch { /* not JSON: leave the outcome empty */ }
  try {
    if (note.refresh) {
      // A database refresh: one row per address per month, counted up, so this part of the log
      // grows with the number of computers and not with how often they ask.
      await env.LOG.prepare("INSERT INTO refreshes (month, address, count, first_at, last_at, version) " +
                            "VALUES (?, ?, 1, ?, ?, ?) ON CONFLICT (month, address) DO UPDATE SET " +
                            "count = count + 1, last_at = excluded.last_at, version = excluded.version")
        .bind(now.toISOString().slice(0, 7), note.address, now.toISOString(), now.toISOString(), note.version).run()
      return
    }
    await env.LOG.prepare("INSERT INTO requests (at, address, path, status, outcome, fingerprint, url, version) " +
                          "VALUES (?, ?, ?, ?, ?, ?, ?, ?)")
      .bind(now.toISOString(), note.address, note.path, res.status, oneLine(outcome), note.fingerprint, note.url,
            note.version).run()
  } catch {
    // The submission matters more than its log row. The loss is counted per day (kept 30 days), so
    // a gap in the log can be told from a quiet day.
    try {
      const key = "logfail:" + now.toISOString().slice(0, 10)
      await env.SEEN.put(key, String((Number(await env.SEEN.get(key)) || 0) + 1), { expirationTtl: SEEN_DAYS * 86400 })
    } catch { /* nothing more to try */ }
  }
}

export async function handle(request, env, deps = {}) {
  const address = request.headers.get("cf-connecting-ip") || "unknown"
  const note = { address, network: network(address), now: (deps.now || (() => new Date()))(),
                 path: deps.path ?? new URL(request.url).pathname, fingerprint: "", url: "", version: "" }
  const res = request.method === "GET" && MANIFEST.test(note.path)
    ? await manifest(request, env, deps, note) : await answer(request, env, deps, note)
  await record(env, note, res, note.now)
  return res
}

// Daily: addresses older than LOG_DAYS go. Log rows and refresh counts are deleted; a kept share
// stays (the database is built from it) without its address.
async function prune(env, now) {
  if (!env.LOG) return
  const cutoff = new Date(now.getTime() - LOG_DAYS * 86400000).toISOString()
  for (const [sql, value] of [["DELETE FROM requests WHERE at < ?", cutoff],
                              ["DELETE FROM refreshes WHERE last_at < ?", cutoff],
                              ["UPDATE shares SET address = '', network = '' WHERE at < ? AND address != ''", cutoff]]) {
    try { await env.LOG.prepare(sql).bind(value).run() } catch { /* tomorrow */ }
  }
}

export default {
  fetch: (request, env) => handle(request, env),
  scheduled: (event, env, ctx, deps = {}) => prune(env, (deps.now || (() => new Date()))()),
}

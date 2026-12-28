// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import { test } from "node:test"
import assert from "node:assert/strict"
import { generateKeyPairSync, createVerify } from "node:crypto"
import worker, { handle, LOG_DAYS, network } from "../src/worker.js"
import { appJwt } from "../src/github.js"
import { good } from "./validate.test.js"

const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 })
const PEM = privateKey.export({ type: "pkcs1", format: "pem" })      // what GitHub hands out

function kv() {
  const m = new Map()
  return { m, get: async (k) => m.get(k) ?? null, put: async (k, v) => { m.set(k, v) } }
}

// A stand-in for Cloudflare's D1: remembers each statement and what was bound to it.
function d1({ broken = false } = {}) {
  const runs = []
  const prepare = (sql) => ({ bind: (...args) => ({ run: async () => {
    if (broken === true || (broken && broken.test(sql))) throw new Error("D1 is down")
    runs.push({ sql, args })
  }, first: async () => {
    // A count of the shares kept since a time, for all or for one network.
    if (broken === true || (broken && broken.test(sql))) throw new Error("D1 is down")
    return { n: runs.filter((r) => /INTO shares/.test(r.sql) && r.args[0] >= args[0] &&
                                   (!/network = \?/.test(sql) || r.args[2] === args[1])).length }
  } }) })
  return { runs, prepare }
}

function world({ limited = false, cap = 50, github = 201, log = d1() } = {}) {
  const calls = []
  const env = {
    LOG: log,
    GITHUB_APP_ID: "123", GITHUB_APP_KEY: PEM, REPO: "gigeconomystudio/OnSpec", DAILY_CAP: String(cap),
    SEEN: kv(), PER_ADDRESS: { limit: async () => ({ success: !limited }) },
  }
  const fetch = async (url, init = {}) => {
    calls.push({ url, init })
    if (url.endsWith("/installation")) return Response.json({ id: 77 })
    if (url.endsWith("/access_tokens")) return Response.json({ token: "ghs_x" }, { status: 201 })
    if (url.endsWith("/issues")) return Response.json({ html_url: "https://github.com/gigeconomystudio/OnSpec/issues/9" }, { status: github })
    return new Response("?", { status: 404 })
  }
  return { env, fetch, calls }
}

const post = (body, headers = {}) => new Request("https://relay.example/submit", {
  method: "POST", body: typeof body === "string" ? body : JSON.stringify(body),
  headers: { "content-type": "application/json", "cf-connecting-ip": "203.0.113.9", ...headers },
})

test("files an accepted submission as OnSpec bot and returns the issue", async () => {
  const w = world()
  const res = await handle(post(good()), w.env, { fetch: w.fetch })
  assert.equal(res.status, 200)
  assert.deepEqual(await res.json(), { sent: true, url: "https://github.com/gigeconomystudio/OnSpec/issues/9" })
  const issue = w.calls.find((c) => c.url.endsWith("/issues"))
  assert.equal(issue.url, "https://api.github.com/repos/gigeconomystudio/OnSpec/issues")
  const sent = JSON.parse(issue.init.body)
  assert.deepEqual(sent.labels, ["hardware", "via-relay"])
  assert.equal(sent.title, good().title)
  assert.equal(issue.init.headers.authorization, "Bearer ghs_x")
})

test("refuses anything but a valid POST to /submit", async () => {
  const w = world()
  assert.equal((await handle(new Request("https://relay.example/submit"), w.env, { fetch: w.fetch })).status, 405)
  assert.equal((await handle(post(good()).clone(), w.env, { fetch: w.fetch, path: "/other" })).status, 404)
  assert.equal((await handle(post("not json"), w.env, { fetch: w.fetch })).status, 400)
  assert.equal((await handle(post({ ...good(), title: "spam" }), w.env, { fetch: w.fetch })).status, 400)
  assert.equal((await handle(post("x".repeat(70000)), w.env, { fetch: w.fetch })).status, 413)
  assert.equal(w.calls.length, 0)
})

test("the per-address limit answers 429 and files nothing", async () => {
  const w = world({ limited: true })
  assert.equal((await handle(post(good()), w.env, { fetch: w.fetch })).status, 429)
  assert.equal(w.calls.length, 0)
})

test("the same parts list is taken once; repeats count as already shared", async () => {
  const w = world()
  await handle(post(good()), w.env, { fetch: w.fetch })
  const again = await handle(post(good()), w.env, { fetch: w.fetch })
  assert.equal(again.status, 200)
  assert.deepEqual(await again.json(), { sent: true, url: "", duplicate: true })
  assert.equal(w.calls.filter((c) => c.url.endsWith("/issues")).length, 1)
})

const otherParts = () => good({ fields: { parts: "- gpu: Some Card: no profile yet" } })
const kept = (w) => w.env.LOG.runs.filter((r) => /^INSERT OR IGNORE INTO shares/.test(r.sql)).map((r) => {
  const [at, address, network, fingerprint, title, body, version, url] = r.args
  return { at, address, network, fingerprint, title, body, version, url }
})

// The relay's own store of shares (the LOG database's shares table): what the profile database is
// built from, so the number of shares a day isn't held to the number of issues GitHub will take.
test("an accepted share is kept in the relay's store, with the issue it became", async () => {
  const w = world()
  await handle(post(good()), w.env, { fetch: w.fetch, now: () => new Date("2026-12-23T10:00:00Z") })
  const [row, ...rest] = kept(w)
  assert.equal(rest.length, 0)
  assert.deepEqual([row.at, row.address, row.title, row.version, row.url],
    ["2026-12-23T10:00:00.000Z", "203.0.113.9", good().title, good().fields.version,
     "https://github.com/gigeconomystudio/OnSpec/issues/9"])
  assert.match(row.fingerprint, /^[0-9a-f]{64}$/)
  const issue = w.calls.find((c) => c.url.endsWith("/issues"))
  assert.equal(row.body, JSON.parse(issue.init.body).body)
})

test("past the day's ceiling for issues, a share is still taken and kept", async () => {
  const w = world({ cap: 1 })
  await handle(post(good()), w.env, { fetch: w.fetch })
  const res = await handle(post(otherParts()), w.env, { fetch: w.fetch })
  assert.equal(res.status, 200)
  assert.deepEqual(await res.json(), { sent: true, url: "" })
  assert.equal(w.calls.filter((c) => c.url.endsWith("/issues")).length, 1)
  assert.deepEqual(kept(w).map((r) => r.url), ["https://github.com/gigeconomystudio/OnSpec/issues/9", ""])
  assert.deepEqual(logged(w).map((r) => r.outcome), ["filed", "kept"])
})

test("a share GitHub wouldn't take is still kept, and counted as seen", async () => {
  const w = world({ github: 500 })
  const res = await handle(post(good()), w.env, { fetch: w.fetch })
  assert.deepEqual([res.status, await res.json()], [200, { sent: true, url: "" }])
  assert.equal(kept(w).length, 1)
  assert.equal((await (await handle(post(good()), w.env, { fetch: w.fetch })).json()).duplicate, true)
})

test("with no store, the daily ceiling for issues stops filing for everyone", async () => {
  for (const log of [d1({ broken: /shares/ }), null]) {
    const w = world({ cap: 1, log: log || d1() })
    if (!log) delete w.env.LOG
    await handle(post(good()), w.env, { fetch: w.fetch })
    assert.equal((await handle(post(otherParts()), w.env, { fetch: w.fetch })).status, 503)
  }
})

test("the store has its own daily ceiling", async () => {
  const w = world()
  w.env.STORE_CAP = "1"
  assert.equal((await handle(post(good()), w.env, { fetch: w.fetch })).status, 200)
  const res = await handle(post(otherParts()), w.env, { fetch: w.fetch })
  assert.equal(res.status, 503)
  assert.equal(kept(w).length, 1)
  assert.equal(w.calls.filter((c) => c.url.endsWith("/issues")).length, 1)
})

test("an address is counted as its network: every address in one IPv6 /64 is one sender", async () => {
  for (const [address, net] of [["203.0.113.9", "203.0.113.9"], ["2001:db8:1:2:aaaa:bbbb:cccc:dddd", "2001:db8:1:2::/64"],
                                ["2001:db8:1:2::1", "2001:db8:1:2::/64"], ["2001:DB8::1", "2001:db8:0:0::/64"],
                                ["::1", "0:0:0:0::/64"], ["::ffff:203.0.113.9", "203.0.113.9"], ["unknown", "unknown"]]) {
    assert.equal(network(address), net, address)
  }
})

test("the per-address limits are asked by network, so changing address inside one doesn't get past them", async () => {
  const w = world()
  const keys = []
  w.env.PER_ADDRESS = { limit: async ({ key }) => { keys.push(key); return { success: true } } }
  w.env.MANIFEST_LIMIT = { limit: async ({ key }) => { keys.push(key); return { success: true } } }
  await handle(post(good(), { "cf-connecting-ip": "2001:db8:1:2::7" }), w.env, { fetch: w.fetch })
  await handle(new Request("https://relay.example/v1/manifest.json", { headers: { "cf-connecting-ip": "2001:db8:1:2::8" } }),
               w.env, { fetch: database(w) })
  assert.deepEqual(keys, ["2001:db8:1:2::/64", "2001:db8:1:2::/64"])
})

test("one network keeps only so many shares a day", async () => {
  const w = world()
  w.env.NETWORK_CAP = "1"
  const from = (address, body) => handle(post(body, { "cf-connecting-ip": address }), w.env, { fetch: w.fetch })
  assert.equal((await from("2001:db8:1:2::7", good())).status, 200)
  const res = await from("2001:db8:1:2::8", otherParts())
  assert.equal(res.status, 429)
  assert.equal(kept(w).length, 1)
  assert.equal(w.calls.filter((c) => c.url.endsWith("/issues")).length, 1)
  assert.equal((await from("2001:db8:9:9::1", otherParts())).status, 200)       // another network
})

test("the same parts from another network are a second computer, not a repeat", async () => {
  const w = world()
  const from = (address) => handle(post(good(), { "cf-connecting-ip": address }), w.env, { fetch: w.fetch })
  await from("203.0.113.1")
  const other = await from("203.0.113.2")
  assert.equal((await other.json()).duplicate, undefined)
  assert.equal(kept(w).length, 2)
  assert.equal((await (await from("203.0.113.2")).json()).duplicate, true)
  assert.equal(kept(w).length, 2)
  assert.equal(kept(w)[0].fingerprint, kept(w)[1].fingerprint)      // the parts list's own, whoever sent it
})

test("the store's ceilings are counted from the store itself, not from a counter that can lag", async () => {
  const w = world()
  w.env.STORE_CAP = "2"
  for (const n of [1, 2]) {
    w.env.LOG.runs.push({ sql: "INSERT OR IGNORE INTO shares", args: [new Date().toISOString(), `198.51.100.${n}`, `198.51.100.${n}`] })
  }
  assert.equal((await handle(post(good()), w.env, { fetch: w.fetch })).status, 503)
})

test("when the store can't be counted the share is still filed as an issue, and not kept", async () => {
  const w = world({ log: d1({ broken: /COUNT/ }) })
  const res = await handle(post(good()), w.env, { fetch: w.fetch })
  assert.equal((await res.json()).url, "https://github.com/gigeconomystudio/OnSpec/issues/9")
  assert.equal(kept(w).length, 0)
})

test("an agent's update report is not kept in the store: it is an issue or nothing", async () => {
  const w = world({ github: 500 })
  const res = await handle(postTo("/suggest", goodSource()), w.env, { fetch: w.fetch, path: "/suggest" })
  assert.equal(res.status, 502)
  assert.equal(kept(w).length, 0)
})

const logged = (w) => w.env.LOG.runs.filter((r) => /^INSERT INTO requests/.test(r.sql)).map((r) => {
  const [at, address, path, status, outcome, fingerprint, url, version] = r.args
  return { at, address, path, status, outcome, fingerprint, url, version }
})

test("a filed submission is logged with the sender's address, the time and the issue", async () => {
  const w = world()
  await handle(post(good()), w.env, { fetch: w.fetch, now: () => new Date("2026-12-23T10:00:00Z") })
  const [row, ...rest] = logged(w)
  assert.equal(rest.length, 0)
  assert.equal(row.at, "2026-12-23T10:00:00.000Z")
  assert.equal(row.address, "203.0.113.9")
  assert.deepEqual([row.path, row.status, row.outcome], ["/submit", 200, "filed"])
  assert.equal(row.url, "https://github.com/gigeconomystudio/OnSpec/issues/9")
  assert.equal(row.version, good().fields.version)
  assert.match(row.fingerprint, /^[0-9a-f]{64}$/)
})

test("refused, limited and repeated requests are logged too, with why", async () => {
  const w = world()
  await handle(post("not json"), w.env, { fetch: w.fetch })
  await handle(post({ ...good(), title: "spam" }), w.env, { fetch: w.fetch })
  await handle(post(good()), w.env, { fetch: w.fetch })
  await handle(post(good()), w.env, { fetch: w.fetch })
  assert.deepEqual(logged(w).map((r) => [r.status, r.outcome]),
    [[400, "not JSON"], [400, logged(w)[1].outcome], [200, "filed"], [200, "duplicate"]])
  assert.ok(logged(w)[1].outcome.length > 0)
  const limited = world({ limited: true })
  await handle(post(good()), limited.env, { fetch: limited.fetch })
  assert.deepEqual(logged(limited).map((r) => [r.status, r.address]), [[429, "203.0.113.9"]])
})

test("the address goes to the private log only, never to GitHub", async () => {
  const w = world()
  await handle(post(good()), w.env, { fetch: w.fetch })
  for (const call of w.calls) {
    assert.ok(!JSON.stringify([call.url, call.init.body || "", call.init.headers || {}]).includes("203.0.113.9"), call.url)
  }
})

test("a log that can't be written never stops a submission", async () => {
  const broken = world({ log: d1({ broken: true }) })
  assert.equal((await handle(post(good()), broken.env, { fetch: broken.fetch })).status, 200)
  const none = world()
  delete none.env.LOG
  assert.equal((await handle(post(good()), none.env, { fetch: none.fetch })).status, 200)
})

test("a log row that couldn't be written is counted for that day, so gaps in the log show", async () => {
  const w = world({ log: d1({ broken: true }) })
  const now = () => new Date("2026-12-23T12:00:00Z")
  await handle(post(good()), w.env, { fetch: w.fetch, now })
  await handle(post("not json"), w.env, { fetch: w.fetch, now })
  assert.equal(await w.env.SEEN.get("logfail:2026-12-23"), "2")
  const fine = world()
  await handle(post(good()), fine.env, { fetch: fine.fetch, now })
  assert.equal(await fine.env.SEEN.get("logfail:2026-12-23"), null)
})

test("a count that can't be kept never stops a submission either", async () => {
  const w = world({ log: d1({ broken: true }) })
  const put = w.env.SEEN.put
  w.env.SEEN.put = async (key, ...rest) => { if (key.startsWith("logfail:")) throw new Error("kv down"); return put(key, ...rest) }
  assert.equal((await handle(post(good()), w.env, { fetch: w.fetch })).status, 200)
})

test("log rows older than a year are deleted on the daily schedule", async () => {
  const w = world()
  await worker.scheduled({}, w.env, {}, { now: () => new Date("2026-12-23T03:17:00Z") })
  assert.equal(LOG_DAYS, 365)
  assert.match(w.env.LOG.runs[0].sql, /^DELETE FROM requests WHERE at < \?/)
  assert.deepEqual(w.env.LOG.runs[0].args, ["2025-12-23T03:17:00.000Z"])
})

test("a year on, the refresh counts go too, and a kept share loses its address but stays", async () => {
  const w = world()
  await worker.scheduled({}, w.env, {}, { now: () => new Date("2026-12-23T03:17:00Z") })
  const [, refreshes, shares, ...rest] = w.env.LOG.runs
  assert.equal(rest.length, 0)
  assert.match(refreshes.sql, /^DELETE FROM refreshes WHERE last_at < \?/)
  assert.deepEqual(refreshes.args, ["2025-12-23T03:17:00.000Z"])
  assert.match(shares.sql, /^UPDATE shares SET address = '', network = '' WHERE at < \? AND address != ''/)
  assert.deepEqual(shares.args, ["2025-12-23T03:17:00.000Z"])
})

test("one part of the daily tidy failing doesn't stop the rest", async () => {
  const w = world({ log: d1({ broken: /DELETE FROM requests/ }) })
  await worker.scheduled({}, w.env, {}, { now: () => new Date("2026-12-23T03:17:00Z") })
  assert.equal(w.env.LOG.runs.length, 2)
})

test("the address is kept out of the storage for repeats and the daily count", async () => {
  const w = world()
  await handle(post(good()), w.env, { fetch: w.fetch })
  for (const [k, v] of w.env.SEEN.m) {
    assert.ok(!k.includes("203.0.113.9") && !String(v).includes("203.0.113.9"), k)
  }
})

test("with no store, a GitHub failure is reported and the parts aren't marked as seen", async () => {
  const w = world({ github: 500, log: d1({ broken: /shares/ }) })
  assert.equal((await handle(post(good()), w.env, { fetch: w.fetch })).status, 502)
  assert.equal([...w.env.SEEN.m.keys()].filter((k) => k.startsWith("seen:")).length, 0)
})

test("the app's token is signed with GitHub's key format", async () => {
  const jwt = await appJwt("123", PEM, 1_700_000_000)
  const [h, p, s] = jwt.split(".")
  assert.deepEqual(JSON.parse(Buffer.from(h, "base64url")), { alg: "RS256", typ: "JWT" })
  assert.deepEqual(JSON.parse(Buffer.from(p, "base64url")), { iat: 1_700_000_000 - 60, exp: 1_700_000_000 + 540, iss: "123" })
  const v = createVerify("RSA-SHA256"); v.update(`${h}.${p}`)
  assert.ok(v.verify(publicKey, Buffer.from(s, "base64url")))
})

import { goodSource } from "./suggest.test.js"

const postTo = (path, body) => new Request(`https://relay.example${path}`, {
  method: "POST", body: JSON.stringify(body),
  headers: { "content-type": "application/json", "cf-connecting-ip": "203.0.113.9" },
})

test("files an agent's report as an update-source issue", async () => {
  const w = world()
  const res = await handle(postTo("/suggest", goodSource()), w.env, { fetch: w.fetch, path: "/suggest" })
  assert.equal(res.status, 200)
  const issue = JSON.parse(w.calls.find((c) => c.url.endsWith("/issues")).init.body)
  assert.equal(issue.title, "Update source: Arturia KeyStep")
  assert.deepEqual(issue.labels, ["update-source", "via-relay"])
  const again = await handle(postTo("/suggest", goodSource()), w.env, { fetch: w.fetch, path: "/suggest" })
  assert.equal((await again.json()).duplicate, true)
})

test("a bad report is refused before GitHub", async () => {
  const w = world()
  const res = await handle(postTo("/suggest", goodSource({ source: { url: "nope" } })), w.env,
                           { fetch: w.fetch, path: "/suggest" })
  assert.equal(res.status, 400)
  assert.equal(w.calls.length, 0)
})

test("hardware submissions still go to /submit with their own labels", async () => {
  const w = world()
  await handle(post(good()), w.env, { fetch: w.fetch, path: "/submit" })
  const issue = JSON.parse(w.calls.find((c) => c.url.endsWith("/issues")).init.body)
  assert.deepEqual(issue.labels, ["hardware", "via-relay"])
})

// The profile database's manifest: plugins ask the relay for it, so a refresh is logged.
const manifestRequest = (path = "/v1/manifest.json", agent = "onspec/1.0.0") =>
  new Request(`https://relay.example${path}`, { headers: { "cf-connecting-ip": "203.0.113.9", "user-agent": agent } })

function database(w, status = 200) {
  w.env.DATABASE_ORIGIN = "https://db.example/"
  w.fetched = []
  return async (url) => {
    w.fetched.push(url)
    return new Response(url.endsWith(".sig") ? "abcd" : '{"schema":1}', { status })
  }
}

test("the database's manifest is passed on from where it is hosted, and the refresh is logged", async () => {
  const w = world()
  const res = await handle(manifestRequest(), w.env, { fetch: database(w), now: () => new Date("2026-12-23T12:00:00Z") })
  assert.equal(res.status, 200)
  assert.equal(await res.text(), '{"schema":1}')
  assert.deepEqual(w.fetched, ["https://db.example/v1/manifest.json"])
  // One row per address per month, counted up: a log that grows with computers, not with requests.
  const [run, ...rest] = w.env.LOG.runs
  assert.equal(rest.length, 0)
  assert.match(run.sql, /^INSERT INTO refreshes \(month, address, count, first_at, last_at, version\) VALUES \(\?, \?, 1, \?, \?, \?\) ON CONFLICT \(month, address\) DO UPDATE SET count = count \+ 1, last_at = excluded\.last_at, version = excluded\.version$/)
  assert.deepEqual(run.args,
    ["2026-12", "203.0.113.9", "2026-12-23T12:00:00.000Z", "2026-12-23T12:00:00.000Z", "onspec/1.0.0"])
})

test("the signature's request is not counted: a refresh is one count, not two", async () => {
  const w = world()
  await handle(manifestRequest("/v1/manifest.json.sig"), w.env, { fetch: database(w) })
  assert.equal(w.env.LOG.runs.length, 0)
})

test("a refresh that couldn't be counted is noted as a gap too", async () => {
  const w = world({ log: d1({ broken: true }) })
  await handle(manifestRequest(), w.env, { fetch: database(w), now: () => new Date("2026-12-23T12:00:00Z") })
  assert.equal(await w.env.SEEN.get("logfail:2026-12-23"), "1")
})

test("the manifest comes through the database Worker's binding when the relay has one", async () => {
  // Cloudflare refuses a plain fetch from one Worker to another on the same account's workers.dev.
  const w = world()
  const web = database(w)
  const asked = []
  w.env.DATABASE = { fetch: async (url) => { asked.push(url); return new Response('{"schema":1}') } }
  const res = await handle(manifestRequest(), w.env, { fetch: web })
  assert.equal(res.status, 200)
  assert.equal(await res.text(), '{"schema":1}')
  assert.deepEqual(asked, ["https://db.example/v1/manifest.json"])
  assert.deepEqual(w.fetched, [])
})

test("the manifest's signature is passed on too", async () => {
  const w = world()
  const res = await handle(manifestRequest("/v1/manifest.json.sig"), w.env, { fetch: database(w) })
  assert.equal(await res.text(), "abcd")
})

test("nothing but the manifest and its signature is passed on", async () => {
  const w = world()
  const fetch = database(w)
  for (const path of ["/v1/shards/abc.json", "/v1/../secret", "/v2/manifest.json", "/v1/manifest.json/x"]) {
    assert.equal((await handle(manifestRequest(path), w.env, { fetch })).status, 404, path)
  }
  assert.deepEqual(w.fetched, [])
})

test("no manifest is served while no database is hosted", async () => {
  const w = world()
  const res = await handle(manifestRequest(), w.env, { fetch: w.fetch })
  assert.equal(res.status, 404)
  assert.equal(w.calls.length, 0)
})

test("a host that fails is reported as unavailable, and what a client says it is fits on one line", async () => {
  const w = world()
  const res = await handle(manifestRequest("/v1/manifest.json", "x".repeat(300)), w.env, { fetch: database(w, 500) })
  assert.equal(res.status, 502)
  assert.equal(w.env.LOG.runs[0].args[7].length, 100)
})

test("an address asking for the manifest too often is refused before the host is asked, and not logged", async () => {
  const w = world()
  const fetch = database(w)
  w.env.MANIFEST_LIMIT = { limit: async ({ key }) => ({ success: key !== "203.0.113.9" }) }
  const res = await handle(manifestRequest(), w.env, { fetch })
  assert.equal(res.status, 429)
  assert.deepEqual(w.fetched, [])
  assert.equal(w.env.LOG.runs.length, 0)
})

test("a manifest request the host could not answer is logged as such", async () => {
  const w = world()
  await handle(manifestRequest(), w.env, { fetch: database(w, 500) })
  assert.equal(w.env.LOG.runs[0].args[4], "manifest unavailable")
})

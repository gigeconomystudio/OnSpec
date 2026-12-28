.pragma library
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Display logic for the panel. Every verdict comes from the engine; this only
// decides what goes where. Tested by tests/test_panel_model.py.

var ATTENTION = ["fail", "warn", "cant_verify"]

function parseReport(text) {
  var value = null
  try { value = JSON.parse(text) } catch (e) { value = null }
  var ok = !!value && Array.isArray(value.results) && !!value.summary && typeof value.summary === "object"
  return { ok: ok, report: ok ? value : null }
}

// A confirmation that could not be saved ("confirm") leaves the last check as it was.
function checkFailed(error) {
  return !!error && error !== "confirm"
}

function barState(report, error) {
  if (!report || checkFailed(error)) return "unknown"
  if (report.summary.fail > 0) return "fail"
  if (report.summary.warn > 0) return "warn"
  return "ok"
}

function badge(report, error) {
  var state = barState(report, error)
  if (state === "fail") return report.summary.fail
  if (state === "warn") return report.summary.warn
  return 0
}

// Which summary line to show: checking, error, none, empty, ok, warn or fail.
function summaryKey(report, error, busy) {
  if (busy) return "checking"
  if (checkFailed(error)) return "error"
  if (!report) return "none"
  if (tiles(report).length === 0) return "empty"
  return barState(report, error)
}

// The parts of a computer, in the order their tiles are shown.
var PARTS = ["memory", "cpu", "gpu", "cooling", "battery", "storage", "display", "platform", "errors", "firmware", "network", "sound", "devices"]

function applies(result) {
  return result.status !== "not_applicable" && result.quiet !== true
}

// One part's checks, those that need the user first.
function detailRows(report, key) {
  var rows = report ? report.results.filter(function(r) { return r.category === key && applies(r) }) : []
  var rank = function(r) { var i = ATTENTION.indexOf(r.status); return i < 0 ? ATTENTION.length : i }
  return rows.map(function(r, i) { return { r: r, i: i } })
    .sort(function(a, b) { return rank(a.r) - rank(b.r) || a.i - b.i })
    .map(function(x) { return x.r })
}

// state: fail, warn, ask (the user can settle it), pass, or info (nothing judged).
// ask: how it is settled: "confirm", "setup" or "unread".
function tiles(report) {
  if (!report) return []
  var keys = PARTS.slice()
  report.results.forEach(function(r) { if (keys.indexOf(r.category) < 0) keys.push(r.category) })
  return keys.map(function(key) {
    var rows = detailRows(report, key)
    if (rows.length === 0) return null
    var worst = rows[0], status = worst.status
    if (status === "fail" || status === "warn")
      return { key: key, state: status, brief: String(worst.brief || worst.measured || ""), ask: null }
    if (status === "cant_verify")
      return { key: key, state: "ask", brief: "",
               ask: worst.action === "confirm" || worst.action === "setup" ? worst.action : "unread" }
    var told = rows.find(function(r) { return r.brief })
    if (rows.some(isUpdate))
      return { key: key, state: "update", brief: UPDATE, ask: null }
    // nothing to fix or settle, but a part on this page runs below its rating: worth a calm colour
    var below = belowParts(report).some(function(p) { return p.page === key })
    return { key: key, state: below ? "below" : rows.some(function(r) { return r.status === "pass" }) ? "pass" : "info",
             brief: told ? String(told.brief) : "", ask: null }
  }).filter(function(tile) { return tile !== null })
}

// The parts whose own page says "Below its rating" (a choice kept on purpose isn't one of them).
function belowParts(report) {
  var list = report && report.inventory && report.inventory.length > 0 ? report.inventory : []
  var out = []
  for (var i = 0; i < list.length; i++)
    if (list[i] && list[i].verdict && list[i].verdict.state === "below") out.push(list[i])
  return out
}

function belowCount(report) { return belowParts(report).length }

// The parts with something to fix.
function problems(report) {
  return tiles(report).filter(function(t) { return t.state === "fail" || t.state === "warn" })
    .map(function(t) { return t.key })
}

// "v0.4.5": which OnSpec made the report; "" from an engine too old to say.
// "v0.5.4", and "v0.5.4 · modified" when this OnSpec's files differ from its git commit.
function versionLabel(report, modifiedWord) {
  var v = report && report.onspec_version
  if (typeof v !== "string" || !v) return ""
  var changed = report.code && report.code.changed      // a list from QML is not an Array
  var modified = !!changed && typeof changed === "object" && changed.length > 0
  return modified && modifiedWord ? "v" + v + " · " + modifiedWord : "v" + v
}

// What the computer has of this part, above the table. The motherboard belongs to the system.
// A part with its own row in the table is named on that row instead.
function parts(report, key) {
  if (!report || !report.inventory) return []
  return report.inventory.filter(function(p) {
    return (p.kind === "board" ? "platform" : p.kind) === key && !hasRow(report, p)
  })
}

// The rows about this part alone (an older engine gives one, as check).
function partRows(part) {
  return part.checks && part.checks.length > 0 ? part.checks : (part.check ? [part.check] : [])
}

function hasRow(report, part) {
  var ids = partRows(part)
  return !!report.results && report.results.some(function(r) { return ids.indexOf(r.id) >= 0 })
}

// The part a row is about, to name under its title: on the first of its rows as the page lists
// them, so a part with several rows is named once. null for any other row.
function rowPart(report, result) {
  if (!report || !report.inventory || !result) return null
  var part = report.inventory.find(function(p) { return partRows(p).indexOf(result.id) >= 0 })
  if (!part) return null
  var ids = partRows(part)
  var first = detailRows(report, result.category).find(function(r) { return ids.indexOf(r.id) >= 0 })
  return first && first.id === result.id ? part : null
}

// Where a part's ratings come from, for "Rated specs: %1": its profile, or for a part rated by its
// standard (a Thunderbolt enclosure by its generation) that standard. null when there are none yet.
function ratedBy(part) {
  return part ? part.profile || part.rated || null : null
}

// What to say of a part without ratings: memory in the processor's package never gets a profile.
function unratedKey(part) {
  return part && part.built_in ? "detail.builtIn" : "detail.noProfile"
}

function stepTile(count, index, dx, dy, columns) {
  if (index < 0) return count > 0 ? 0 : -1
  var next = index + dx + dy * columns
  if (dy > 0 && next >= count && Math.floor(index / columns) < Math.floor((count - 1) / columns)) next = count - 1
  return next < 0 || next >= count ? index : next
}

// The tiles, then the change log's line under them (line: whether it is there).
function stepHome(count, index, dx, dy, columns, line) {
  if (index >= count) return dy < 0 && count > 0 ? count - 1 : index
  var next = stepTile(count, index, dx, dy, columns)
  return line && dy > 0 && index >= 0 && next === index ? count : next
}

// The per-boot change log, newest first. An older engine has none.
// Lists are told by their length: one that went through a QML property is no Array.
function boots(report) {
  if (!report || !report.boots || !(report.boots.length > 0)) return []
  return report.boots.filter(function(b) { return b && b.changes && b.changes.length >= 0 })
}

// The newest change worth a line: one that moved a check comes first in its boot.
function lastChange(report) {
  var boot = boots(report).find(function(b) { return b.changes.length > 0 })
  return boot ? { at: boot.at, change: boot.changes[0] } : null
}

// How to say a change: key "fromTo", "added" or "removed", with its words.
function changeWords(change) {
  if (change.from === null) return { key: "added", words: [String(change.to)] }
  if (change.to === null) return { key: "removed", words: [String(change.from)] }
  return { key: "fromTo", words: [String(change.from), String(change.to)] }
}

// The same as a sentence part, from the panel's catalog of strings.
function changeText(change, catalog) {
  var say = changeWords(change)
  return say.words.reduce(function(text, word) { return text.arg(word) }, catalog.t("change." + say.key))
}

function bootVersions(boot) {
  return [{ key: "kernel", version: boot.kernel }, { key: "driver", version: boot.gpu_driver }]
    .filter(function(v) { return !!v.version })
}

// How to draw a result's numbers: fill and mark are shares of the bar, and the
// mark is the spec. Beyond it there is room to show a limit being passed; when
// that is not enough, the value fills the bar and the mark moves back to scale.
var MARK = 0.8

function gauge(numbers) {
  if (!numbers || typeof numbers.value !== "number" || typeof numbers.spec !== "number"
      || !(numbers.spec > 0) || !(numbers.value >= 0)) return null
  var fill = numbers.value / numbers.spec * MARK
  return fill > 1 ? { fill: 1, mark: numbers.spec / numbers.value } : { fill: fill, mark: MARK }
}

// Omarchy's colour kit has no green, but every theme's colors.toml does.
// Rows Update All installs itself, without the agent.
function installs(result) {
  return ["update-system", "update-firmware", "load-firmware"].indexOf(result.action) >= 0
}

// Fix With Agent: firmware rows the person's own agent can work on (onspec fix). Rows the
// Update All button covers don't need it. Mirrors engine/onspec/suggest.py fix_argv.
function fixable(result) {
  if (!result || result.category !== "firmware") return false
  if (installs(result)) return false
  return ["Update available", "Check by hand", "Not checked"].indexOf(result.brief) >= 0
}

// Who installs an update: "linux" (Update All does) or "maker" (only the maker's own tool), else "".
function installer(result) {
  if (!isUpdate(result)) return ""
  return installs(result) ? "linux" : "maker"
}

// The banner's short status line: upgrades Linux can install, those only their makers can, settings only the user can confirm, and
// readings OnSpec can't make yet. Each names the part page a click opens (its first row's).
function statusLine(report) {
  var rows = report && report.results ? report.results : []
  var groups = { upgrades: null, maker: null, below: null, confirm: null, unread: null }
  var below = belowParts(report)
  if (below.length > 0) groups.below = { key: "below", count: below.length, part: below[0].page }
  for (var i = 0; i < rows.length; i++) {
    var r = rows[i]
    if (!r) continue
    var key = isUpdate(r) ? (installer(r) === "linux" ? "upgrades" : "maker")
      : r.status !== "cant_verify" ? null : r.action === "confirm" ? "confirm" : "unread"
    if (!key) continue
    if (!groups[key]) groups[key] = { key: key, count: 0, part: r.category }
    groups[key].count++
  }
  return ["upgrades", "maker", "below", "confirm", "unread"].filter(function(k) { return groups[k] }).map(function(k) { return groups[k] })
}

// Update All: how many rows Linux can update, and the command.
// OnSpec's own step first, because Omarchy's updates can end in a restart; then system packages
// (Update → Omarchy), then device firmware (Update → Firmware). Engine.qml's shellCommand runs them.
function installable(report) {
  var rows = report && report.results ? report.results : []
  var load = 0, system = 0, firmware = 0
  for (var i = 0; i < rows.length; i++) {
    if (!rows[i]) continue
    if (rows[i].action === "load-firmware") load++
    else if (rows[i].action === "update-system") system++
    else if (rows[i].action === "update-firmware") firmware++
  }
  var steps = []
  if (load) steps.push("onspec load-firmware")
  if (system) steps.push("omarchy-update")
  if (firmware) steps.push("omarchy-update-firmware")
  return { count: load + system + firmware, command: steps.join("; ") }
}

// Fix With Agent: what the agent found (onspec suggest). "waiting" until OnSpec reads a new
// version of the part, then "updated": the person can share how from the Share page.
var PLAN_ID = /^[0-9a-f]{12}$/

function plans(report) {
  var out = []
  var list = report && report.plans && report.plans.length > 0 ? report.plans : []   // a list from QML is not an Array
  for (var i = 0; i < list.length; i++) {
    var p = list[i]
    if (!p || typeof p !== "object" || !PLAN_ID.test(String(p.id)) || typeof p.part !== "string") continue
    if (p.state !== "waiting" && p.state !== "updated") continue
    var host = /^https:\/\/([^\/?#\s]+)/.exec(String(p.url || ""))
    out.push({ id: p.id, part: p.part, state: p.state, version: String(p.version || ""),
               before: String(p.before || ""), after: String(p.after || ""), host: host ? host[1] : "" })
  }
  return out
}

// What the top-level Set up button would install (onspec check's "setup").
function setupNeeded(report) {
  // In the panel the list arrives as a QML sequence, which Array.isArray doesn't recognise.
  var s = report ? report.setup : null
  if (!s || typeof s === "string" || typeof s.length !== "number") return []
  return Array.prototype.map.call(s, String)
}

// Automatic sharing waits for the one-time notice: shown until the person chooses.
function needsNotice(auto) { return !!auto && auto.reason === "notice" }

// onspec submit --auto: what automatic sharing did after a check.
// The only links sharing may open: an issue on OnSpec's repository, or its filled-in issue form.
var ISSUE_URL = /^https:\/\/github\.com\/gigeconomystudio\/OnSpec\/issues\/[0-9]{1,9}$/i
var FORM_URL = /^https:\/\/github\.com\/gigeconomystudio\/OnSpec\/issues\/new\?[^\s]*$/i

function onspecLink(url, pattern) {
  url = typeof url === "string" ? url : ""
  return pattern.test(url) ? url : ""
}

// onspec submit --auto: parts never shared, ready for the panel to share automatically. The panel
// files them itself (Publisher.qml); after that, sent and url say what it did.
function parseAuto(text) {
  try {
    var got = JSON.parse(text)
    if (got && typeof got === "object" && !Array.isArray(got)) {
      var out = parseOutgoing(got.outgoing)
      var token = typeof got.token === "string" ? got.token : ""
      var send = got.send === true && !!out && token !== ""
      return { sent: false, new: Number(got.new) || 0, url: "", reason: String(got.reason || ""),
               send: send, token: send ? token : "", outgoing: send ? out : null }
    }
  } catch (e) {}
  return { sent: false, new: 0, url: "", reason: "failed", send: false, token: "", outgoing: null }
}

// What onspec hands the panel to publish: the issue, never a command. Only the update-source label,
// only the relay's two endpoints, and only OnSpec's own issue form. null if anything else is in it.
var LABELS = ["update-source"]
var RELAYS = ["submit", "suggest"]

function parseOutgoing(o) {
  if (!o || typeof o !== "object" || Array.isArray(o)) return null
  if (typeof o.title !== "string" || o.title === "" || typeof o.body !== "string") return null
  if (!o.labels || typeof o.labels === "string" || typeof o.labels.length !== "number") return null
  var labels = Array.prototype.map.call(o.labels, String)
  if (labels.some(function(l) { return LABELS.indexOf(l) < 0 })) return null
  if (RELAYS.indexOf(o.relay) < 0) return null
  if (!o.payload || typeof o.payload !== "object" || Array.isArray(o.payload)) return null
  return { title: o.title, body: o.body, labels: labels,
           via: ["gh", "relay", "form"].indexOf(o.via) >= 0 ? o.via : "form", relay: o.relay,
           payload: o.payload, form_url: onspecLink(o.form_url, FORM_URL) }
}

// onspec submit --final: the Share page's preview with the person's note, ready to file; or stale.
function parseFinal(text) {
  try {
    var got = JSON.parse(text)
    if (got && got.stale === true) return { stale: true, outgoing: null }
    if (got) return { stale: false, outgoing: parseOutgoing(got.outgoing) }
  } catch (e) {}
  return { stale: false, outgoing: null }
}

// gh issue create prints the new issue's address; the relay answers {"sent", "url"}.
function issueFromGh(text) {
  var words = String(text || "").split(/\s+/)
  for (var i = 0; i < words.length; i++)
    if (ISSUE_URL.test(words[i])) return words[i]
  return ""
}

function parseRelay(text) {
  try {
    var got = JSON.parse(text)
    if (got && got.sent === true) return { sent: true, url: onspecLink(got.url, ISSUE_URL) }
  } catch (e) {}
  return { sent: false, url: "" }
}

// onspec update --check: whether GitHub has a newer OnSpec.
function parseUpdate(text) {
  try {
    var got = JSON.parse(text)
    if (got && typeof got === "object" && !Array.isArray(got))
      return { available: got.available === true, behind: Number(got.behind) || 0,
               changes: Array.isArray(got.changes) ? got.changes.map(String) : [], error: String(got.error || ""),
               newerVersions: got.newer_versions === true }
  } catch (e) {}
  return { available: false, behind: 0, changes: [], error: "failed", newerVersions: false }
}

// onspec submit --json: what the Share page shows before Send.
function parseShare(text) {
  try {
    var share = JSON.parse(text)
    if (share && typeof share.title === "string" && share.fields && typeof share.fields === "object") {
      // The rest of the report, under the issue's headings: plain text only.
      share.sections = (Array.isArray(share.sections) ? share.sections : []).filter(function(s) {
        return s && typeof s.heading === "string" && typeof s.text === "string"
      }).map(function(s) { return { heading: s.heading, text: s.text } })
      return { ok: true, share: share }
    }
  } catch (e) {}
  return { ok: false, share: null }
}

// onspec suggest --preview ID --json: the exact public update report Share how shows, and what Send files.
function parseUpdateShare(text) {
  try {
    var got = JSON.parse(text)
    var out = got ? parseOutgoing(got.outgoing) : null
    // The page shows what Send files: the two must be the same text.
    if (got && out && got.title === out.title && got.body === out.body)
      return { ok: true, share: { id: String(got.id || ""), title: got.title, body: got.body, via: out.via,
                                  outgoing: out } }
  } catch (e) {}
  return { ok: false, share: null }
}

// Parts without a profile, which Share adds to the hardware database.
function shareCount(report) {
  return report && report.unknown_parts > 0 ? report.unknown_parts : 0
}

function themeColor(name, text, fallback) {
  var m = new RegExp("^" + name + "\\s*=\\s*\"(#[0-9a-fA-F]{6})\"", "m").exec(String(text || ""))
  return m ? m[1] : fallback
}

function themeGreen(text, fallback) { return themeColor("green", text, fallback) }
function themeOrange(text, fallback) { return themeColor("orange", text, fallback) }

// The engine's words for a firmware row with a newer version waiting.
var UPDATE = "Update available"

function isUpdate(result) { return !!result && result.brief === UPDATE && result.status === "info" }

// The Firmware page's columns after the device: installed version, and the newest or the verdict.
// Mirrors newest() in engine/onspec/render.py.
function firmwareCells(result) {
  var expected = result.expected ? String(result.expected) : "", brief = String(result.brief || "")
  var newest
  if (isUpdate(result)) newest = expected
  else if (result.status === "pass") newest = "Up to date"
  else if (brief === "Recheck" || (brief === "Not checked" && expected !== result.measured))
    newest = expected ? expected + ", " + brief.toLowerCase() : brief
  else if (brief === "Not checked") newest = brief
  else newest = expected || "–"
  return { installed: result.measured ? String(result.measured) : "–", newest: newest, update: isUpdate(result),
           how: brief === "Not offered" ? "notOffered" : installer(result) }
}

// Every part page is a table. Its column headings (i18n keys); a page drawn in blocks says "Now" and
// "Should be", because its headings already say what each part is rated for.
function columns(category, inBlocks) {
  return category === "firmware" ? ["firmware.device", "firmware.installed", "firmware.newest"]
       : inBlocks ? ["col.check", "col.now", "col.should"] : ["table.check", "table.measured", "table.rated"]
}

// A page as blocks: each part's heading (what it is, and whether it runs right) with the rows about it
// in the order the report gives, its firmware last. [] when the report names no part for this page
// (an older engine's, or a page that is a plain list): the page then draws its one table as before.
// A row no part lists comes last, in a block without a heading.
function blocks(report, key) {
  var parts = report && report.inventory && report.results
    ? report.inventory.filter(function(p) { return p && p.page === key && p.rows && p.rows.length >= 0 }) : []
  if (parts.length === 0) return []
  var byId = {}, listed = {}
  report.results.forEach(function(r) { if (r) byId[r.id] = r })
  var shown = function(r) { return !!r && applies(r) && r.in_heading !== true }
  var out = parts.map(function(part) {
    var rows = []
    if (part.heading) listed[part.heading] = true
    for (var i = 0; i < part.rows.length; i++) {
      var r = byId[part.rows[i]]
      if (!r || listed[r.id]) continue
      listed[r.id] = true
      if (shown(r)) rows.push(r)
    }
    return { part: part, rows: rows }
  })
  var rest = detailRows(report, key).filter(function(r) { return !listed[r.id] && shown(r) })
  if (rest.length > 0) out.push({ part: null, rows: rest })
  return out
}

// Devices folds USB hubs and nameless dock chips into one row: they are listed, but there is nothing to
// check on them.
function folded(rows) {
  var list = rows || []
  return { shown: list.filter(function(r) { return r.fold !== "hubs" }),
           hubs: list.filter(function(r) { return r.fold === "hubs" }) }
}

// A page's rows with the folded ones behind one row at the end, and under it when it is open.
function withFold(rows, open, title, why) {
  var parts = folded(rows)
  if (parts.hubs.length === 0) return rows || []
  var fold = { id: "devices.fold", category: "devices", title: title, status: "info", measured: null, expected: null,
               why: why, fix: null, note: null, action: null }
  return parts.shown.concat([fold], open ? parts.hubs : [])
}

var VERDICTS = ["fix", "check", "below", "unread", "right", "unused", "unrated"]

// A part's verdict as text: the i18n key and the count it may name. null when there is nothing to say
// (a part with no performance checks).
function verdictWords(part) {
  var v = part && part.verdict
  if (!v || VERDICTS.indexOf(v.state) < 0) return null
  return { key: "block." + v.state, count: Number(v.count) || 0 }
}

// A heading's title: the part's, or the i18n key for the block about all of a page's parts.
function blockTitle(part) {
  if (part && part.all) return { key: "block.all." + part.page }
  return { text: String((part && (part.title || part.name)) || "") }
}

// Under a heading a row doesn't say the part's name again.
function rowTitle(result, inBlock) {
  return inBlock && result.short ? String(result.short) : String(result.title)
}

// A row's second and third cells: Installed and Newest on Firmware, Measured and Rated elsewhere.
function cells(result) {
  if (result.category === "firmware") return firmwareCells(result)
  return { installed: result.measured ? String(result.measured) : "–",
           newest: result.expected ? String(result.expected) : "–", update: false }
}

function notes(result) {
  var out = []
  if (result.why) out.push({ kind: "why", text: String(result.why) })
  if (result.note) out.push({ kind: "note", text: String(result.note) })
  // A row with a Confirm button doesn't need the command that does the same.
  if (result.fix && result.action !== "confirm") out.push({ kind: "fix", text: String(result.fix) })
  return out
}

function startsOpen(result) {
  return ATTENTION.indexOf(result.status) !== -1 && notes(result).length > 0
}

// What to say about an update an agent found: the text's key and its words, leaving out a
// version nobody found instead of showing a question mark.
function foundWords(plan) {
  var version = String(plan && plan.version || ""), before = String(plan && plan.before || "")
  var host = String(plan && plan.host || "")
  if (before) return version ? { key: "found.body", args: [before, version, host] }
                             : { key: "found.body.unknown", args: [before, host] }
  return version ? { key: "found.unreadable", args: [version, host] }
                 : { key: "found.unreadable.unknown", args: [host] }
}

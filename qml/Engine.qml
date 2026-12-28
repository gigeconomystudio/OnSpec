// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import QtQuick
import Quickshell
import Quickshell.Io
import "Model.js" as Model

// Runs the Python engine and holds its last answer. Between checks only two clocks
// tick: the weekly check and the 6-hourly update check; nothing polls.
Item {
  id: root

  // bin/onspec in the plugin folder.
  property string program: decodeURIComponent(String(Qt.resolvedUrl("../bin/onspec")).replace(/^file:\/\//, ""))

  property int timeoutMs: 45000

  property var report: null
  property string error: ""        // "", "failed", "timeout" or "confirm"
  property double checkedAt: 0
  readonly property bool busy: checkProcess.running || confirmProcess.running

  function check() {
    if (busy) return
    checkProcess.answered = false
    checkProcess.running = true
  }

  function checkIfOlderThan(seconds) {
    if (Date.now() - checkedAt > seconds * 1000) check()
  }

  function confirm(checkId, undo) {
    if (busy) return
    confirmProcess.command = [program, "confirm"].concat(undo ? ["--undo"] : [], ["--", String(checkId)])
    confirmProcess.answered = false
    confirmProcess.running = true
  }

  // Omarchy's floating terminal, where the password prompt is visible. Its
  // launcher takes a shell command, so the path is quoted for the shell.
  property string terminal: "omarchy-launch-floating-terminal-with-presentation"
  // Update All: `onspec load-firmware` and Omarchy's own updates (Update → Omarchy, Update → Firmware), which
  // ask for the password and before restarting. Only these fixed commands run, whatever the report says.
  readonly property var updateCommands: ["onspec load-firmware", "omarchy-update", "omarchy-update-firmware"]

  // This OnSpec as one word for the shell, whatever is in its path.
  function quotedProgram() { return "'" + String(program).replace(/'/g, "'\\''") + "'" }

  // Model.installable's command for the shell, or "" if any of it isn't a known command.
  function shellCommand(command) {
    var steps = String(command).split("; ")
    if (!steps.every(function(step) { return updateCommands.indexOf(step) >= 0 })) return ""
    return steps.map(function(step) {
      return step === "onspec load-firmware" ? quotedProgram() + " load-firmware" : step
    }).join("; ")
  }

  function installUpdates(command) {
    command = shellCommand(command)
    if (!command) return
    checkedAt = 0
    Quickshell.execDetached([terminal, command])
  }

  // Fix With Agent: `onspec fix` starts the person's own agent (Omarchy's agent launcher) on one row.
  // The id goes as one argument, never through a shell.
  function fixWithAgent(checkId) {
    checkedAt = 0
    Quickshell.execDetached([program, "fix", checkId])
  }

  // Fix With Agent drafts: forgetting one, or Share how, which previews the exact public report on
  // the Share page. Only a plan id reaches OnSpec, and nothing here opens a terminal.
  function discardPlan(id) {
    if (!/^[0-9a-f]{12}$/.test(String(id))) return
    checkedAt = 0
    Quickshell.execDetached([program, "suggest", "--discard", id])
  }

  function setup() {
    checkedAt = 0
    Quickshell.execDetached(["omarchy-launch-floating-terminal-with-presentation",
                             "'" + program.replace(/'/g, "'\\''") + "' setup"])
  }

  // On load: onspec on PATH (a link in ~/.local/bin, for the README's commands), and an
  // update check, so a new OnSpec shows up without opening the panel first.
  Component.onCompleted: {
    Quickshell.execDetached([program, "link"])
    checkUpdatesIfOlderThan(0)
  }

  // New versions come out often: ask again every 6 hours while the shell runs.
  readonly property int updateEvery: 6 * 3600
  Timer {
    interval: root.updateEvery * 1000
    repeat: true
    running: true
    onTriggered: root.checkUpdatesIfOlderThan(root.updateEvery)
  }

  // Checks by itself: once after login (Panel.qml), and every 7 days while the computer stays on.
  // The tick is hourly and compares times, so a week slept through is caught up soon after waking.
  property int checkEvery: 7 * 24 * 3600
  property int checkTickMs: 3600 * 1000
  Timer {
    interval: root.checkTickMs
    repeat: true
    running: true
    onTriggered: root.checkIfOlderThan(root.checkEvery)
  }

  // Update: asks GitHub on load, every 6 hours, and on open if the last check is older. Updating runs
  // Omarchy's plugin update, then restarts the shell so the new panel loads whole.
  // updateState: "", "updating" or "failed".
  property var update: Model.parseUpdate("{}")
  property bool recheck: false
  property string updateState: ""
  property double updateCheckedAt: 0

  function checkUpdatesIfOlderThan(seconds) {
    if (updateProcess.running || applyProcess.running) return
    if (Date.now() - updateCheckedAt < seconds * 1000) return
    updateCheckedAt = Date.now()
    updateProcess.running = true
  }

  function applyUpdate() {
    if (applyProcess.running) return
    updateState = "updating"
    applyProcess.running = true
  }

  Process {
    id: updateProcess
    command: [root.program, "update", "--check", "--notify"]     // a newer release also notifies, once
    stdout: StdioCollector { id: updateOutput; waitForEnd: true }
    onExited: function(code) {
      root.update = Model.parseUpdate(code === 0 ? updateOutput.text : "")
      // Newer firmware versions from GitHub (onspec.newest): check now, so their rows and their
      // notification come with them; a check already running read the old ones, so once more after it.
      if (root.update.newerVersions) { if (root.busy) root.recheck = true; else root.check() }
    }
  }

  Process {
    id: applyProcess
    command: [root.program, "update"]
    onExited: function(code) {
      if (code === 0) Quickshell.execDetached(["omarchy-restart-shell"])
      else root.updateState = "failed"
    }
  }

  // Share my hardware, in the panel: a preview to show, then Send. No terminal: nothing needs a password.
  // shareState: "", "loading", "ready", "sending", "sent", "opened" (the browser form) or "failed".
  // `onspec` only prepares what is sent; Send files it from this process (Publisher.qml), so no
  // onspec command, and nothing an agent runs, can publish a report.
  property var share: null
  property string shareKind: "hardware"     // or "update": Share how for one Fix With Agent draft
  property string shareUpdateId: ""
  property string shareState: ""
  property string shareUrl: ""
  property string gh: "gh"
  property string curl: "curl"
  property string opener: "xdg-open"
  property int ghTimeoutMs: 60000          // gh is stopped after this, and the relay tries instead
  readonly property bool autoBusy: autoProcess.running || autoPublisher.busy
  readonly property bool sharing: finalProcess.running || sharePublisher.busy || autoBusy || sendWaiting

  function sharePreview() {
    if (shareProcess.running || finalProcess.running || sharePublisher.busy) return
    shareKind = "hardware"
    shareProcess.command = [program, "submit", "--json"]
    share = null
    shareUrl = ""
    shareState = "loading"
    sendWaiting = false
    shareProcess.answered = false
    shareProcess.running = true
  }

  function shareUpdate(id) {
    if (!/^[0-9a-f]{12}$/.test(String(id)) || shareProcess.running || finalProcess.running || sharePublisher.busy)
      return
    shareKind = "update"
    shareUpdateId = id
    shareProcess.command = [program, "suggest", "--preview", id, "--json"]
    share = null
    shareUrl = ""
    shareState = "loading"
    sendWaiting = false
    shareProcess.answered = false
    shareProcess.running = true
  }

  // Send files exactly the report on screen. An update report goes as shown. The hardware preview
  // gets the person's note first: onspec adds it to the saved preview its token names (stale if that
  // changed). The note goes on stdin as one JSON line, never in a command, where other programs could read it.
  property string sendNote: ""
  property bool sendWaiting: false
  property string waitingNote: ""

  function shareSend(note) {
    if (shareState !== "ready" || finalProcess.running || sharePublisher.busy || !share) return
    if (shareKind === "update") {
      shareState = "sending"
      if (!sharePublisher.publish(share.outgoing, true)) shareState = "failed"
      return
    }
    if (typeof share.token !== "string" || !share.token) return
    shareState = "sending"
    if (autoBusy) {           // automatic sharing may be filing these same parts: Send goes after it,
      waitingNote = String(note || "")       // and onspec then says stale if it filed them
      sendWaiting = true
      return
    }
    sendNote = JSON.stringify(String(note || ""))
    finalProcess.command = [program, "submit", "--final", "--token", share.token, "--note-stdin"]
    finalProcess.answered = false
    finalProcess.running = true
  }

  onAutoBusyChanged: if (!autoBusy && sendWaiting) Qt.callLater(function() {
    if (root.autoBusy || !root.sendWaiting) return
    root.sendWaiting = false
    root.shareState = "ready"
    root.shareSend(root.waitingNote)
  })

  Process {
    id: shareProcess
    property bool answered: false
    command: [root.program, "submit", "--json"]
    stdout: StdioCollector { id: shareOutput; waitForEnd: true }
    // A program that can't start never reports an exit, only that it stopped.
    onRunningChanged: if (!running) Qt.callLater(function() {
      if (!shareProcess.running && !shareProcess.answered) { shareProcess.answered = true; root.shareState = "failed" }
    })
    onExited: function(code) {
      if (answered) return
      answered = true
      var parse = root.shareKind === "update" ? Model.parseUpdateShare : Model.parseShare
      var parsed = code === 0 ? parse(shareOutput.text) : { ok: false, share: null }
      root.share = parsed.share
      root.shareState = parsed.ok ? "ready" : "failed"
    }
  }

  Process {
    id: finalProcess
    property bool answered: false
    stdinEnabled: true
    stdout: StdioCollector { id: finalOutput; waitForEnd: true }
    onStarted: {
      write(root.sendNote + "\n")
      stdinEnabled = false          // closes stdin: the note is all OnSpec gets
    }
    onRunningChanged: {
      if (running) return
      stdinEnabled = true
      Qt.callLater(function() {
        if (!finalProcess.running && !finalProcess.answered) { finalProcess.answered = true; root.shareState = "failed" }
      })
    }
    onExited: function(code) {
      if (answered) return
      answered = true
      var got = Model.parseFinal(code === 0 ? finalOutput.text : "")
      if (got.stale) {              // the saved preview changed: show it again rather than send
        root.shareState = ""
        Qt.callLater(root.sharePreview)
      } else if (!got.outgoing || !sharePublisher.publish(got.outgoing, true)) {
        root.shareState = "failed"
      }
    }
  }

  // After the panel files it: the hardware's parts no longer count as new; an update's draft is done.
  Publisher {
    id: sharePublisher
    ghTimeoutMs: root.ghTimeoutMs
    gh: root.gh
    curl: root.curl
    opener: root.opener
    onSent: function(url) {
      if (root.shareKind === "update") Quickshell.execDetached([root.program, "suggest", "--discard", root.shareUpdateId])
      else Quickshell.execDetached([root.program, "submit", "--sent", "--token", root.share.token])
      root.checkedAt = 0
      root.shareUrl = url
      root.shareState = "sent"
    }
    onOpened: function(url) {
      root.shareUrl = url
      root.shareState = "opened"
    }
    onFailed: root.shareState = "failed"
  }

  // A failed check clears the old answer: it must not pass for a current one.
  function finish(text, failure) {
    var parsed = failure ? { ok: false, report: null } : Model.parseReport(text)
    report = parsed.report
    error = failure || (parsed.ok ? "" : "failed")
    checkedAt = parsed.ok ? Date.now() : 0
    if (parsed.ok && report.unknown_parts > 0 && !autoProcess.running && !autoPublisher.busy) autoProcess.running = true
  }

  // Automatic sharing: after a check that finds parts never shared, file them (unless it's off).
  // onspec prepares them; this process files them, and never opens the browser for it.
  property var autoShared: Model.parseAuto("{}")
  property var autoReady: null

  Process {
    id: autoProcess
    command: [root.program, "submit", "--auto"]
    stdout: StdioCollector { id: autoOutput; waitForEnd: true }
    onExited: function(code) {
      var got = Model.parseAuto(code === 0 ? autoOutput.text : "")
      if (Model.needsNotice(got)) root.autoShared = got
      if (got.send) {
        root.autoReady = got
        autoPublisher.publish(got.outgoing, false)
      }
    }
  }

  Publisher {
    id: autoPublisher
    ghTimeoutMs: root.ghTimeoutMs
    gh: root.gh
    curl: root.curl
    opener: root.opener
    onSent: function(url) {
      var ready = root.autoReady
      Quickshell.execDetached([root.program, "submit", "--sent", "--token", ready.token])
      root.autoShared = { sent: true, new: ready.new, url: url, reason: "" }
      if (root.report) {        // shared parts no longer count as new
        var next = Object.assign({}, root.report)
        next.unknown_parts = 0
        root.report = next
      }
    }
  }

  // The switch on the Share page, and the one-time notice's two buttons. Choosing either way
  // ends the notice; keeping it on shares any new parts straight away. Only this panel turns it on,
  // by writing the consent file itself (owner-only): no onspec command can, so nothing an agent
  // runs can start sharing. Turning it off is `onspec submit --auto-share off`.
  readonly property string consentFile: (Quickshell.env("XDG_STATE_HOME") || (Quickshell.env("HOME") + "/.local/state"))
                                        + "/onspec/auto-share-consent"
  function setAutoShare(on) {
    if (Model.needsNotice(autoShared)) autoShared = Model.parseAuto("{}")
    if (share) {
      var next = Object.assign({}, share)
      next.auto = on
      next.noticed = true
      share = next
    }
    autoSwitch.on = on
    autoSwitch.command = on ? ["install", "-D", "-m", "600", "/dev/null", consentFile]
                            : [program, "submit", "--auto-share", "off"]
    autoSwitch.running = true
  }

  Process {
    id: autoSwitch
    property bool on: false
    onExited: if (on && root.report && root.report.unknown_parts > 0 && !autoProcess.running && !autoPublisher.busy)
      autoProcess.running = true
  }

  Process {
    id: checkProcess
    property bool answered: false
    command: [root.program, "check", "--json", "--record"]
    stdout: StdioCollector { id: checkOutput; waitForEnd: true }
    // A program that can't start never reports an exit, only that it stopped.
    onRunningChanged: if (!running) Qt.callLater(function() {
      if (!checkProcess.running && !checkProcess.answered) { checkProcess.answered = true; root.finish("", "failed") }
      if (root.recheck && !root.busy) { root.recheck = false; root.check() }
    })
    onExited: function(code) {
      if (answered) return
      answered = true
      root.finish(checkOutput.text, code === 0 ? "" : "failed")
    }
  }

  Timer {
    interval: root.timeoutMs
    running: checkProcess.running
    // SIGKILL: a stuck check may ignore a polite request. The panel is told first.
    onTriggered: {
      checkProcess.answered = true
      root.finish("", "timeout")
      checkProcess.signal(9)
    }
  }

  Process {
    id: confirmProcess
    property bool answered: false
    onRunningChanged: if (!running) Qt.callLater(function() {
      if (!confirmProcess.running && !confirmProcess.answered) { confirmProcess.answered = true; root.error = "confirm" }
    })
    onExited: function(code) {
      answered = true
      if (code === 0) Qt.callLater(root.check)
      else root.error = "confirm"
    }
  }
}

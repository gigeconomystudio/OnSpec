// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import QtQuick
import Quickshell
import Quickshell.Io
import "Model.js" as Model

// Files one report on GitHub from the panel's own process: the only place OnSpec publishes
// anything. No `onspec` command can send; it only prepares the report this is handed. It runs
// when the person presses Send on the Share page, or for the automatic sharing they left on.
// gh when it's signed in (title as an argument, body on stdin), otherwise OnSpec's relay through
// curl (bounded in time and size), otherwise GitHub's issue form, filled in, in the browser.
Item {
  id: root

  property string gh: "gh"
  property string curl: "curl"
  property string opener: "xdg-open"
  property int ghTimeoutMs: 60000
  readonly property string repo: "gigeconomystudio/OnSpec"
  readonly property string relayBase: "https://onspec-submit.gigeconomystudio.workers.dev/"
  readonly property bool busy: ghProcess.running || relayProcess.running || pending

  property var out: null
  property bool openForm: true
  property bool pending: false

  signal sent(string url)
  signal opened(string url)
  signal failed()

  // `outgoing` as onspec gave it; with allowForm false (automatic sharing), nothing opens.
  function publish(outgoing, allowForm) {
    if (busy) return false
    var o = Model.parseOutgoing(outgoing)
    if (!o) { failed(); return false }
    out = o
    openForm = allowForm
    pending = true
    if (o.via === "gh") startGh()
    else if (o.via === "relay") startRelay()
    else fallBack()
    return true
  }

  function startGh() {
    // --flag=value: a title starting with "-" stays the title, whatever gh's parser does.
    var argv = [gh, "issue", "create", "--repo", repo, "--title=" + out.title]
    for (var i = 0; i < out.labels.length; i++) argv.push("--label=" + out.labels[i])
    argv.push("--body-file", "-")
    ghProcess.answered = false
    ghProcess.command = argv
    ghProcess.running = true
  }

  function startRelay() {
    relayProcess.answered = false
    // -q first: a ~/.curlrc can't add headers or output to the answer read here.
    relayProcess.command = [curl, "-q", "-sS", "--proto", "=https", "--max-time", "30", "--max-filesize", "65536", "-A", "onspec",
                            "-H", "content-type: application/json", "--data-binary", "@-", relayBase + out.relay]
    relayProcess.running = true
  }

  function fallBack() {
    if (openForm && out.form_url) {
      Quickshell.execDetached([opener, out.form_url])
      finish(function() { root.opened(root.out.form_url) })
    } else {
      finish(function() { root.failed() })
    }
  }

  function finish(report) {
    pending = false
    report()
  }

  Process {
    id: ghProcess
    property bool answered: false
    stdinEnabled: true
    stdout: StdioCollector { id: ghOutput; waitForEnd: true }
    onStarted: {
      write(root.out.body)
      stdinEnabled = false          // closes stdin: the body is all gh gets
    }
    // A program that can't start never reports an exit, only that it stopped.
    onRunningChanged: {
      if (running) return
      stdinEnabled = true
      Qt.callLater(function() {
        if (!ghProcess.running && !ghProcess.answered) { ghProcess.answered = true; root.startRelay() }
      })
    }
    onExited: function(code) {
      if (answered) return
      answered = true
      if (code === 0) {
        var url = Model.issueFromGh(ghOutput.text)
        root.finish(function() { root.sent(url) })
      } else {
        root.startRelay()
      }
    }
  }

  Timer {          // a gh stuck on the network: stop it, and the relay tries instead
    interval: root.ghTimeoutMs
    running: ghProcess.running
    onTriggered: ghProcess.signal(9)
  }

  Process {
    id: relayProcess
    property bool answered: false
    stdinEnabled: true
    stdout: StdioCollector { id: relayOutput; waitForEnd: true }
    onStarted: {
      write(JSON.stringify(root.out.payload))
      stdinEnabled = false
    }
    onRunningChanged: {
      if (running) return
      stdinEnabled = true
      Qt.callLater(function() {
        if (!relayProcess.running && !relayProcess.answered) { relayProcess.answered = true; root.fallBack() }
      })
    }
    onExited: function(code) {
      if (answered) return
      answered = true
      var got = Model.parseRelay(code === 0 ? relayOutput.text : "")
      if (got.sent) root.finish(function() { root.sent(got.url) })
      else root.fallBack()
    }
  }
}

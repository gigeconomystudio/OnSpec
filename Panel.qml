// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "qml"
import "qml/Model.js" as Model

// OnSpec in the Omarchy bar: an icon with the number of settings to look at,
// and the panel that explains them.
Panel {
  id: root
  moduleName: "gigeconomystudio.onspec"
  ipcTarget: "gigeconomystudio.onspec"

  // Read-only views of the engine, also set directly by the preview tools.
  property var report: engine.report
  property string error: engine.error
  readonly property string barState: Model.barState(report, error)
  readonly property int badge: Model.badge(report, error)

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  onOpenedChanged: if (opened) {
    engine.checkIfOlderThan(60)
    engine.checkUpdatesIfOlderThan(engine.updateEvery)
    Qt.callLater(function() { if (panel.loadedContent) panel.loadedContent.forceActiveFocus() })
  }

  Engine { id: engine }
  ThemeGreen { id: green }

  // The first check waits until the desktop has settled after login.
  Timer {
    interval: 8000
    running: true
    onTriggered: engine.checkIfOlderThan(60)
  }

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: "\u{F08A8}"
    // A vertical bar is one icon wide: the colour and tooltip carry it there.
    labelText: root.badge > 0 && !vertical ? Commons.I18n.formatNumber(root.badge) : ""
    foreground: root.barState === "warn" ? Commons.Color.warning
      : (root.barState === "ok" ? green.value : root.barForeground)
    active: root.barState === "fail"
    dimmed: root.barState === "unknown"
    tooltipText: {
      var key = Model.summaryKey(root.report, root.error, engine.busy)
      return key === "warn" || key === "fail"
        ? strings.tn("summary." + key, root.badge).arg(Commons.I18n.formatNumber(root.badge)) : strings.t("summary." + key)
    }
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) engine.check()
      else root.toggle()
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: panel.loadedContent
    contentWidth: panel.fittedContentWidth(Style.space(620))
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight, Style.space(680))

    content: PanelBody {
      anchors.fill: parent
      report: root.report
      error: root.error
      busy: engine.busy
      program: engine.program
      share: engine.share
      shareState: engine.shareState
      shareUrl: engine.shareUrl
      shareKind: engine.shareKind
      update: engine.update
      updateState: engine.updateState
      autoShared: engine.autoShared
      foreground: root.bar ? root.bar.foreground : Commons.Color.foreground
      fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
      onRecheckRequested: engine.check()
      onConfirmRequested: function(checkId, undo) { engine.confirm(checkId, undo) }
      onSetupRequested: { root.close(); engine.setup() }
      onInstallRequested: function(command) { root.close(); engine.installUpdates(command) }
      onFixRequested: function(checkId) { root.close(); engine.fixWithAgent(checkId) }
      onPlanDiscardRequested: function(planId) { engine.discardPlan(planId) }
      onShareUpdateRequested: function(planId) { engine.shareUpdate(planId) }
      onShareRequested: engine.sharePreview()
      onUpdateRequested: engine.applyUpdate()
      onAutoShareToggled: function(on) { engine.setAutoShare(on) }
      onShareSendRequested: function(note) { engine.shareSend(note) }
      onDismissed: root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }
    }
  }
}

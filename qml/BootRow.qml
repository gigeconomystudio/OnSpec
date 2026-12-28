// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import "Model.js" as Model

// One start of the computer in the change log: when, what changed, and which
// update probably did it. A start where nothing changed is a single line.
ColumnLayout {
  id: root

  required property var boot
  required property var catalog
  required property string when
  property color foreground: Commons.Color.foreground
  property color good: foreground
  property string fontFamily: Style.font.family

  readonly property var changes: boot.changes
  readonly property color dim: Qt.darker(foreground, 1.55)
  readonly property color soft: Qt.darker(foreground, 1.25)

  spacing: Style.spacing.xs

  component Cell: Text {
    textFormat: Text.PlainText
    font.family: root.fontFamily
    font.pixelSize: Style.font.bodySmall
    color: root.soft
    wrapMode: Text.Wrap
    Layout.alignment: Qt.AlignTop
  }

  RowLayout {
    Layout.fillWidth: true
    spacing: Style.spacing.lg
    Cell {
      text: root.when
      color: root.changes.length > 0 ? root.foreground : root.dim
      font.bold: root.changes.length > 0
    }
    Cell {
      visible: root.changes.length === 0
      text: root.catalog.t(root.boot.first ? "changes.first" : "changes.quiet")
      color: root.dim
      Layout.fillWidth: true
    }
  }

  Repeater {
    model: root.changes
    RowLayout {
      id: line
      required property var modelData
      readonly property color tone: modelData.state === "below" ? Commons.Color.warning
        : (modelData.state === "on" ? root.good : root.soft)
      Layout.fillWidth: true
      spacing: Style.spacing.lg
      Cell {
        text: ({ below: "\u{F0026}", on: "\u{F012C}" })[line.modelData.state] || "\u{F09DE}"
        color: line.tone
        Layout.preferredWidth: Style.space(16)
        Layout.minimumWidth: Style.space(16)
      }
      Cell {
        text: line.modelData.label
        color: root.foreground
        Layout.fillWidth: true
        Layout.preferredWidth: 1
      }
      Cell {
        text: Model.changeText(line.modelData, root.catalog)
        color: line.tone
        font.bold: !!line.modelData.state
        Layout.fillWidth: true
        Layout.preferredWidth: 1
      }
    }
  }

  Cell {
    visible: !!root.boot.cause && root.boot.cause.length > 0
    text: visible ? root.catalog.t("changes.cause").arg(root.boot.cause.join(", ")) : ""
    color: root.foreground
    Layout.fillWidth: true
    Layout.leftMargin: Style.space(16) + Style.spacing.lg
  }
  Cell {
    readonly property string versions: Model.bootVersions(root.boot).map(function(v) {
      return root.catalog.t("changes." + v.key).arg(v.version)
    }).join(" · ")
    visible: root.changes.length > 0 && versions !== ""
    text: versions
    color: root.dim
    Layout.fillWidth: true
    Layout.leftMargin: Style.space(16) + Style.spacing.lg
  }
}

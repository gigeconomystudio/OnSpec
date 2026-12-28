// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// One check: status, name, a bar where there are numbers to compare, and what
// it runs at above what it is rated for. The explanation opens underneath.
CursorSurface {
  id: root

  required property var result
  required property var catalog
  property var part: null      // the one part this row is about, named under its title
  property bool inBlock: false // under its part's heading, which already names the part
  property bool open: false
  property bool busy: false
  property color good: foreground
  property real barWidth: Style.space(140)
  property real valueWidth: Style.space(190)
  property string fontFamily: Style.font.family

  signal toggled()
  signal actionRequested()
  signal fixRequested()
  signal pointerMoved(var item, var mouse)

  readonly property var notes: Model.notes(result)
  readonly property color dim: Qt.darker(foreground, 1.55)
  readonly property color soft: Qt.darker(foreground, 1.2)
  property color updateColor: Commons.Color.warning
  readonly property var cells: Model.cells(result)      // every page is a table
  readonly property color gridColor: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.12)
  readonly property color statusColor: {
    if (cells && cells.update) return updateColor
    if (result.status === "fail") return Commons.Color.urgent
    if (result.status === "warn") return Commons.Color.warning
    return result.status === "pass" ? good : dim
  }
  readonly property string statusGlyph: cells && cells.update ? "\u{F06B0}" : ({
    pass: "\u{F012C}", warn: "\u{F0026}", fail: "\u{F0159}", cant_verify: "\u{F0625}"
  })[result.status] || "\u{F02FD}"

  implicitHeight: content.implicitHeight + Style.spacing.md * 2

  component Cell: Text {
    textFormat: Text.PlainText
    font.family: root.fontFamily
    font.pixelSize: Style.font.body
    color: root.foreground
    wrapMode: Text.Wrap
    Layout.alignment: Qt.AlignTop
  }

  MouseArea {
    id: rowArea
    anchors.fill: parent
    hoverEnabled: true
    cursorShape: root.notes.length > 0 ? Qt.PointingHandCursor : Qt.ArrowCursor
    onPositionChanged: function(mouse) { root.pointerMoved(rowArea, mouse) }
    onClicked: root.toggled()
  }

  // The grid: a line under every row, and between the columns.
  Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; height: 1; color: root.gridColor }
  Repeater {
    model: [secondColumn, thirdColumn]
    Rectangle {
      required property var modelData
      x: content.x + topRow.x + modelData.x - Style.spacing.lg / 2
      width: 1
      height: content.y + topRow.y + topRow.height + Style.spacing.sm / 2      // the columns only, never the notes
      color: root.gridColor
    }
  }

  ColumnLayout {
    id: content
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.verticalCenter: parent.verticalCenter
    anchors.leftMargin: Style.spacing.lg
    anchors.rightMargin: Style.spacing.lg
    spacing: Style.spacing.sm

    RowLayout {
      id: topRow
      Layout.fillWidth: true
      spacing: Style.spacing.lg

      Cell {
        text: root.statusGlyph
        color: root.statusColor
        Layout.preferredWidth: Style.space(16)
        Layout.minimumWidth: Style.space(16)
      }
      ColumnLayout {      // the check, then the part it is about and where its ratings come from
        spacing: Style.spacing.xxs
        Layout.fillWidth: true
        Layout.preferredWidth: 1      // only what the bar and the value leave over
        Layout.alignment: Qt.AlignTop
        Cell {
          text: Model.rowTitle(root.result, root.inBlock)
          Layout.fillWidth: true
        }
        Cell {
          visible: !!root.part
          text: root.part ? root.part.name : ""
          color: root.soft
          Layout.fillWidth: true
        }
        Cell {
          visible: !!root.part
          text: !root.part ? "" : Model.ratedBy(root.part) ? root.catalog.t("detail.profile").arg(Model.ratedBy(root.part))
                                                           : root.catalog.t(Model.unratedKey(root.part))
          color: root.dim
          Layout.fillWidth: true
        }
      }
      ColumnLayout {      // Measured (Installed on Firmware), with the gauge under it
        id: secondColumn
        spacing: Style.spacing.xs
        Layout.preferredWidth: root.barWidth
        Layout.minimumWidth: root.barWidth
        Layout.maximumWidth: root.barWidth
        Layout.alignment: Qt.AlignTop
        Cell {
          text: root.cells.installed
          color: root.result.status === "fail" || root.result.status === "warn" ? root.statusColor : root.foreground
          font.bold: root.result.status === "fail" || root.result.status === "warn"
          Layout.fillWidth: true
        }
        GaugeBar {
          visible: !!root.result.gauge
          numbers: root.result.gauge || null
          fill: root.result.status === "info" ? root.soft : root.statusColor
          foreground: root.foreground
          Layout.fillWidth: true
        }
      }
      ColumnLayout {      // Rated (Newest on Firmware, with who installs it under it)
        id: thirdColumn
        spacing: Style.spacing.xxs
        Layout.preferredWidth: root.valueWidth
        Layout.minimumWidth: root.valueWidth
        Layout.maximumWidth: root.valueWidth
        Layout.alignment: Qt.AlignTop
        Cell {
          text: root.cells.newest
          color: root.cells.update ? root.updateColor : root.soft
          font.bold: root.cells.update
          Layout.fillWidth: true
        }
        Cell {
          visible: !!root.cells.how
          text: root.cells.how ? root.catalog.t("firmware.how." + root.cells.how) : ""
          color: root.dim
          Layout.fillWidth: true
        }
      }
      Cell {
        text: root.notes.length === 0 ? "" : (root.open ? "\u{F0140}" : (Commons.I18n.rightToLeft ? "\u{F0141}" : "\u{F0142}"))
        color: root.dim
        Layout.preferredWidth: Style.space(12)
        Layout.minimumWidth: Style.space(12)
      }
    }

    Rectangle {      // an opened row's notes: full width, on a slightly darker panel, below the columns
      visible: root.open && root.notes.length > 0
      color: Qt.rgba(0, 0, 0, 0.28)
      radius: Style.cornerRadius
      Layout.fillWidth: true
      Layout.leftMargin: Style.space(16) + Style.spacing.lg - Style.spacing.md
      Layout.topMargin: Style.spacing.xs
      implicitHeight: notesColumn.implicitHeight + Style.spacing.md * 2
      ColumnLayout {
        id: notesColumn
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Style.spacing.md
        spacing: Style.spacing.sm
        Repeater {
          model: root.open ? root.notes : []
          Cell {
            required property var modelData
            text: modelData.kind === "why" ? modelData.text : root.catalog.t("note." + modelData.kind).arg(modelData.text)
            color: modelData.kind === "fix" ? root.foreground : Qt.lighter(root.soft, 1.1)
            font.pixelSize: Style.font.bodySmall
            Layout.fillWidth: true
          }
        }
      }
    }

    Button {
      // Set up and installing updates are one button each at the top; rows keep only their own choices
      visible: ["confirm", "unconfirm", "keep", "unkeep"].indexOf(root.result.action) >= 0 && root.open
      enabled: !root.busy
      opacity: enabled ? 1 : 0.5
      bordered: true
      text: root.result.action === "keep" ? root.catalog.t("action.keep").arg(root.result.brief || "")
        : root.result.action ? root.catalog.t("action." + root.result.action) : ""
      tooltipText: root.catalog.t("action.key")
      foreground: root.foreground
      fontFamily: root.fontFamily
      fontSize: Style.font.bodySmall
      Layout.leftMargin: Style.space(16) + Style.spacing.lg
      Layout.topMargin: Style.spacing.xs
      Layout.bottomMargin: Style.spacing.xs
      onClicked: root.actionRequested()
    }

    RowLayout {
      readonly property bool fixable: Model.fixable(root.result)
      id: links
      visible: root.open && (!!root.result.link || fixable)
      spacing: Style.spacing.md
      Layout.leftMargin: Style.space(16) + Style.spacing.lg
      Layout.topMargin: Style.spacing.xs
      Layout.bottomMargin: Style.spacing.xs

      Button {      // the maker's page, for an update Linux can't install
        visible: !!root.result.link
        bordered: true
        text: root.catalog.t("action.howto")
        tooltipText: root.result.link || ""
        foreground: root.foreground
        fontFamily: root.fontFamily
        fontSize: Style.font.bodySmall
        onClicked: Qt.openUrlExternally(root.result.link)
      }
      Button {      // the person's own agent finds the official update and explains it; it installs nothing
        visible: links.fixable
        bordered: true
        text: root.catalog.t("action.fixAi")
        tooltipText: root.catalog.t("action.fixAiTip")
        foreground: root.foreground
        fontFamily: root.fontFamily
        fontSize: Style.font.bodySmall
        onClicked: root.fixRequested()
      }
    }
  }
}

// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// What a part is, above the rows about it: its name, a few specs, and at the right whether it runs
// right, with any update waiting on a line of its own (an update is no fault). Opens like a row,
// to say where its ratings come from.
CursorSurface {
  id: root
  objectName: "partHeading"

  property string title: ""
  property string specs: ""           // already joined: "24 GB · PCIe 4.0 ×16"
  property string verdict: ""
  property color verdictColor: foreground
  property string updates: ""
  property color updateColor: Commons.Color.warning
  property var notes: []              // lines shown when open
  property bool open: false
  property string fontFamily: Style.font.family

  signal toggled()
  signal pointerMoved(var item, var mouse)

  readonly property color dim: Qt.darker(foreground, 1.55)
  readonly property color soft: Qt.darker(foreground, 1.2)

  implicitHeight: content.implicitHeight + Style.spacing.md * 2

  component Line: Text {
    textFormat: Text.PlainText
    font.family: root.fontFamily
    font.pixelSize: Style.font.bodySmall
    color: root.soft
    wrapMode: Text.Wrap
  }

  MouseArea {
    id: area
    anchors.fill: parent
    hoverEnabled: true
    cursorShape: root.notes.length > 0 ? Qt.PointingHandCursor : Qt.ArrowCursor
    onPositionChanged: function(mouse) { root.pointerMoved(area, mouse) }
    onClicked: root.toggled()
  }

  ColumnLayout {
    id: content
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.verticalCenter: parent.verticalCenter
    anchors.leftMargin: Style.spacing.lg
    anchors.rightMargin: Style.spacing.lg
    spacing: Style.spacing.xs

    RowLayout {
      Layout.fillWidth: true
      spacing: Style.spacing.lg

      ColumnLayout {
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        Layout.alignment: Qt.AlignTop
        spacing: Style.spacing.xxs
        Line {
          text: root.title
          color: root.foreground
          font.pixelSize: Style.font.title
          font.bold: true
          Layout.fillWidth: true
        }
        Line {
          visible: root.specs !== ""
          text: root.specs
          Layout.fillWidth: true
        }
      }
      ColumnLayout {
        visible: root.verdict !== "" || root.updates !== ""
        Layout.alignment: Qt.AlignTop
        spacing: Style.spacing.xxs
        Line {
          visible: root.verdict !== ""
          text: root.verdict
          color: root.verdictColor
          font.pixelSize: Style.font.body
          font.bold: true
          horizontalAlignment: Text.AlignRight
          Layout.alignment: Qt.AlignRight
          Layout.maximumWidth: root.width * 0.4
        }
        Line {
          visible: root.updates !== ""
          text: root.updates
          color: root.updateColor
          horizontalAlignment: Text.AlignRight
          Layout.alignment: Qt.AlignRight
          Layout.maximumWidth: root.width * 0.4
        }
      }
    }

    Repeater {
      model: root.open ? root.notes : []
      Line {
        required property string modelData
        text: modelData
        color: root.dim
        Layout.fillWidth: true
      }
    }
  }
}

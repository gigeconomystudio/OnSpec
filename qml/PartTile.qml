// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import QtQuick
import qs.Commons
import qs.Ui

// One part of the computer: its icon, name, a few words, and a mark that says
// how it is doing. Colour is never the only sign.
CursorSurface {
  id: root

  required property var tile
  required property color stateColor
  property string name: ""
  property string words: ""
  property string fontFamily: Style.font.family

  signal pointerMoved(var item, var mouse)
  signal opened()

  readonly property bool loud: tile.state === "fail" || tile.state === "warn" || tile.state === "update"
  readonly property string icon: ({
    memory: "\u{F035B}", cpu: "\u{F0EE0}", gpu: "\u{F08AE}", cooling: "\u{F050F}", storage: "\u{F02CA}",
    battery: "\u{F0079}",
    display: "\u{F0379}", platform: "\u{F0697}", firmware: "\u{F06B0}", network: "\u{F0200}", sound: "\u{F057E}",
    devices: "\u{F0FB0}", errors: "\u{F05D6}"
  })[tile.key] || "\u{F061A}"
  readonly property string mark: ({
    pass: "\u{F012C}", warn: "\u{F0026}", fail: "\u{F0159}", ask: "\u{F0625}", update: "\u{F06B0}",
    below: "\u{F0045}"
  })[tile.state] || ""

  implicitHeight: words_.y + words_.height + Style.spacing.xl

  component Words: Text {
    textFormat: Text.PlainText
    font.family: root.fontFamily
    color: root.foreground
    horizontalAlignment: Text.AlignHCenter
    width: root.width - Style.spacing.md * 2
    x: Style.spacing.md
  }

  Rectangle {
    anchors.fill: parent
    color: root.loud ? Qt.alpha(root.stateColor, 0.16) : Qt.alpha(root.foreground, root.hasCursor ? 0 : 0.06)
  }
  Rectangle {
    anchors.bottom: parent.bottom
    width: parent.width
    height: Style.space(3)
    color: root.stateColor
  }
  Text {
    textFormat: Text.PlainText
    text: root.mark
    color: root.stateColor
    font.family: root.fontFamily
    font.pixelSize: Style.font.title
    anchors.top: parent.top
    anchors.right: parent.right
    anchors.margins: Style.spacing.md
  }
  Words {
    id: icon_
    y: Style.spacing.xl
    text: root.icon
    font.pixelSize: Style.font.display
  }
  Words {
    id: name_
    y: icon_.y + icon_.height + Style.spacing.xs
    text: root.name
    font.pixelSize: Style.font.body
    font.bold: true
    elide: Text.ElideRight
  }
  Words {
    id: words_
    y: name_.y + name_.height + Style.spacing.xxs
    text: root.words || " "
    color: root.loud ? root.stateColor : Qt.darker(root.foreground, 1.25)
    font.pixelSize: Style.font.bodySmall
    elide: Text.ElideRight
  }

  MouseArea {
    id: area
    anchors.fill: parent
    hoverEnabled: true
    cursorShape: Qt.PointingHandCursor
    onPositionChanged: function(mouse) { root.pointerMoved(area, mouse) }
    onClicked: root.opened()
  }
}

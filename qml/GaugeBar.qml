// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import QtQuick
import qs.Commons
import "Model.js" as Model

// A number against its spec: the fill is what it runs at, the line is the spec.
Item {
  id: root
  property var numbers: null
  property color fill: "white"
  property color foreground: "white"
  readonly property var shape: Model.gauge(numbers)
  // Bars read from the start edge, which is the right one in Arabic or Hebrew.
  readonly property bool mirrored: LayoutMirroring.enabled

  implicitHeight: Style.space(16)

  Rectangle {
    visible: root.shape !== null
    anchors.verticalCenter: parent.verticalCenter
    width: parent.width
    height: Style.space(8)
    color: Qt.alpha(root.foreground, 0.14)

    Rectangle {
      x: root.mirrored ? parent.width - width : 0
      width: root.shape ? Math.max(Style.space(2), parent.width * root.shape.fill) : 0
      height: parent.height
      color: root.fill
    }
    Rectangle {
      readonly property real at: root.shape ? parent.width * root.shape.mark : 0
      x: (root.mirrored ? parent.width - at : at) - width / 2
      y: (parent.height - height) / 2
      width: Style.space(2)
      height: Style.space(16)
      color: root.foreground
    }
  }
}

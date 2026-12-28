// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import QtQuick
import Quickshell.Io
import qs.Commons as Commons
import "Model.js" as Model

// The theme's green, orange and cyan, which Omarchy's colour kit doesn't offer (orange marks an update, cyan a
// part below its rating). Read again
// whenever the kit's own colours change, so it follows a theme switch.
Item {
  id: root
  property color value: "#8fbf6f"
  property color orange: Commons.Color.warning
  property color calm: "#7fb4ca"      // a part below its rating: worth knowing, nothing to fix

  FileView {
    id: colors
    path: Commons.Color.currentThemePath + "/colors.toml"
    printErrors: false
    onLoaded: {
      root.value = Model.themeGreen(text(), "#8fbf6f")
      root.orange = Model.themeOrange(text(), Commons.Color.warning)
      root.calm = Model.themeColor("cyan", text(), "#7fb4ca")
    }
  }

  Connections {
    target: Commons.Color
    function onBackgroundChanged() { colors.reload() }
    function onForegroundChanged() { colors.reload() }
    function onAccentChanged() { colors.reload() }
  }
}

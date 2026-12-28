// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// Everything inside the panel: the verdict, then a tile for each part, or one
// part's checks. It knows nothing about the window it sits in, so
// tools/preview-panel can draw it on its own.
PanelKeyCatcher {
  id: root

  property var report: null
  property string error: ""
  property bool busy: false
  property string program: "onspec"
  property color foreground: Commons.Color.popups.text
  property string fontFamily: Style.font.family
  property string openPart: ""        // "" shows the tiles
  property var share: null             // onspec submit --json, for the Share page
  property string shareState: ""
  property string shareUrl: ""
  property string shareKind: "hardware"  // "update": Share how, for one Fix With Agent draft
  readonly property bool sharingUpdate: shareKind === "update"
  property var update: null            // onspec update --check
  property string updateState: ""
  property var autoShared: null        // onspec submit --auto, after the last check

  signal recheckRequested()
  signal confirmRequested(string checkId, bool undo)
  signal setupRequested()
  signal installRequested(string command)
  signal fixRequested(string checkId)
  signal planDiscardRequested(string planId)
  signal shareUpdateRequested(string planId)
  signal shareRequested()
  signal shareSendRequested(string note)
  signal updateRequested()
  signal autoShareToggled(bool on)
  signal dismissed()

  readonly property int columns: 4
  readonly property color dim: Qt.darker(foreground, 1.55)
  readonly property color soft: Qt.darker(foreground, 1.25)
  readonly property var tiles: Model.tiles(report)
  // A page whose parts the report names is drawn in blocks: each part's heading, then the rows about it.
  readonly property var blocks: Model.blocks(report, openPart)
  readonly property bool inBlocks: blocks.length > 0
  readonly property var rows: inBlocks ? blocks.reduce(function(all, b) { return all.concat(b.rows) }, [])
                                       : foldedRows(Model.detailRows(report, openPart))
  // Devices lists its USB hubs under one row, shown when that row is opened.
  function foldedRows(list) {
    var count = Model.folded(list).hubs.length
    return count === 0 ? list : Model.withFold(list, isOpen({ id: "devices.fold" }),
      strings.tn("devices.fold", count).arg(Commons.I18n.formatNumber(count)), strings.t("devices.fold.why"))
  }
  // What the keyboard cursor stops on, top to bottom: each heading ("heading:0"), then its rows.
  readonly property var stops: !inBlocks ? rows.map(function(r) { return r.id })
    : blocks.reduce(function(all, b, i) {
        return all.concat(b.part ? ["heading:" + i] : [], b.rows.map(function(r) { return r.id })) }, [])
  // A part can disappear between two checks (an unplugged monitor).
  readonly property string page: stops.length > 0 || (openPart === logPage && boots.length > 0)
                                 || openPart === sharePage ? openPart : ""
  readonly property string logPage: "changes"
  readonly property string sharePage: "share"
  // Typing a note must not trigger the panel's one-key shortcuts.
  blocked: noteField.activeFocus
  readonly property var boots: Model.boots(report)
  readonly property string barState: Model.barState(report, error)

  property int tileIndex: -1
  property string cursorId: ""
  // Rows the user opened or closed, by check id; others follow Model.startsOpen.
  property var toggledRows: ({})

  // A text with its words put in: { key, args } from Model.
  function say(words) {
    var text = strings.t(words.key)
    for (var i = 0; i < words.args.length; i++) text = text.arg(words.args[i])
    return text
  }
  function stateColor(state) {
    if (state === "fail") return Commons.Color.urgent
    if (state === "warn") return Commons.Color.warning
    if (state === "ask") return Commons.Color.accent
    if (state === "update") return green.orange
    if (state === "below") return green.calm
    return state === "pass" || state === "ok" ? green.value : dim
  }

  // "Sun 20 Dec, 08:12", in the user's language and clock.
  function when(at, time) {
    var date = new Date(at), locale = Qt.locale(Commons.I18n.formatLocale)
    if (isNaN(date.getTime())) return ""
    var day = date.toLocaleDateString(locale, date.getFullYear() === new Date().getFullYear() ? "ddd d MMM" : "d MMM yyyy")
    return time ? day + ", " + date.toLocaleTimeString(locale, Locale.ShortFormat) : day
  }

  function lastChangeText() {
    var last = Model.lastChange(report)
    if (!last) return strings.t("changes.none").arg(when(boots[boots.length - 1].at, false))
    return strings.t("changes.last").arg(when(last.at, false))
      .arg(last.change.label + " " + Model.changeText(last.change, strings))
  }

  function partName(key) { return strings.t("part." + key, key) }

  function isOpen(result) {
    var set = toggledRows[result.id]
    return set === undefined ? Model.startsOpen(result) : set
  }

  // Headings the user opened, by their place on the page.
  property var openHeadings: ({})
  function headingAt(id) { return id.indexOf("heading:") === 0 ? Number(id.slice(8)) : -1 }
  function toggleHeading(index) {
    var next = Object.assign({}, openHeadings)
    next[index] = !next[index]
    openHeadings = next
  }
  // An opened heading says where the part's ratings come from.
  function headingNotes(part) {
    if (!part || part.all) return []
    var lines = [], said = part.heading && report ? report.results.find(function(r) { return r && r.id === part.heading }) : null
    // what the part's own check found: on the owner's computer this is where memory serial numbers show
    if (said && said.measured) lines.push(String(said.measured))
    if (said && said.expected) lines.push(strings.t("block.rated").arg(said.expected))
    if (said && said.why) lines.push(String(said.why))
    if (said && said.note) lines.push(strings.t("note.note").arg(said.note))
    lines.push(Model.ratedBy(part) ? strings.t("detail.profile").arg(Model.ratedBy(part)) : strings.t(Model.unratedKey(part)))
    return lines
  }
  function verdictText(part) {
    var words = Model.verdictWords(part)
    if (!words) return ""
    var text = strings.tn(words.key, words.count)
    if (words.key === "block.fix" || words.key === "block.check") return text.arg(Commons.I18n.formatNumber(words.count))
    return words.key === "block.right" ? "✓ " + text : text
  }
  function verdictColor(part) {
    var state = part && part.verdict ? part.verdict.state : null
    if (state === "fix") return part.rows && rows.some(function(r) { return part.rows.indexOf(r.id) >= 0 && r.status === "fail" })
      ? Commons.Color.urgent : Commons.Color.warning
    if (state === "check") return Commons.Color.accent
    if (state === "right") return green.value
    return state === "below" ? green.calm : dim
  }
  function blockTitle(part) {
    var title = Model.blockTitle(part)
    return title.key ? strings.t(title.key, partName(part.page)) : title.text
  }

  function toggleRow(result) {
    if (Model.notes(result).length === 0) return
    var next = Object.assign({}, toggledRows)
    next[result.id] = !isOpen(result)
    toggledRows = next
  }

  function runAction(result) {
    if (result.action === "setup") setupRequested()
    else if (Model.installs(result))
      installRequested(Model.installable(root.report).command)
    else if (result.action === "keep" || result.action === "unkeep")
      confirmRequested(result.choice, result.action === "unkeep")
    else if (result.action) confirmRequested(result.id, result.action === "unconfirm")
    else if (result.link) Qt.openUrlExternally(result.link)
  }

  function showPart(key) {
    pointerGate.reset()
    if (key === "") tileIndex = openPart === logPage ? tiles.length
      : tiles.findIndex(function(t) { return t.key === openPart })
    openPart = key
    cursorId = ""
    openHeadings = ({})
    list.contentY = 0
  }

  // Scrolling slides rows under a resting pointer; only a pointer that really
  // moves may take the cursor from the keyboard.
  PointerMoveGate { id: pointerGate; referenceItem: root }

  function moveCursor(step) {
    var at = stops.indexOf(cursorId)
    cursorId = stops[at < 0 ? 0 : Math.max(0, Math.min(stops.length - 1, at + step))]
  }

  function scrollTo(item) {
    var top = item.mapToItem(list.contentItem, 0, 0).y
    if (top < list.contentY) list.contentY = top
    else if (top + item.height > list.contentY + list.height)
      list.contentY = Math.min(top, top + item.height - list.height)
  }

  function scrollBy(step) {
    list.contentY = Math.max(0, Math.min(list.contentHeight - list.height, list.contentY + step * Style.space(60)))
  }

  function currentRow() { return rows.find(function(r) { return r.id === cursorId }) }

  implicitHeight: header.implicitHeight + Style.spacing.xxl + listColumn.implicitHeight

  onMoveRequested: function(dx, dy) {
    pointerGate.reset()
    if (page === "") tileIndex = Model.stepHome(tiles.length, tileIndex, dx, dy, columns, boots.length > 0)
    else if (dx < 0) showPart("")
    else if (page === logPage) scrollBy(dy)
    else if (dy !== 0) moveCursor(dy)
  }
  onActivateRequested: {
    if (page === "" && tiles[tileIndex]) showPart(tiles[tileIndex].key)
    else if (page === "" && tileIndex >= 0 && boots.length > 0) showPart(logPage)
    else if (page !== "" && headingAt(cursorId) >= 0) toggleHeading(headingAt(cursorId))
    else if (page !== "" && currentRow()) toggleRow(currentRow())
  }
  onCloseRequested: {
    if (page !== "") showPart("")
    else dismissed()
  }
  onTextKey: function(key) {
    if (key === "r" || key === "R") root.recheckRequested()
    else if ((key === "c" || key === "C") && boots.length > 0) { if (page !== logPage) showPart(logPage) }
    // The row's button, so only while the row shows it.
    else if ((key === "a" || key === "A") && page !== "" && currentRow() && isOpen(currentRow())) runAction(currentRow())
  }

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("../i18n") }
  ThemeGreen { id: green }

  component Label: Text {
    textFormat: Text.PlainText
    color: root.soft
    font.family: root.fontFamily
    font.pixelSize: Style.font.bodySmall
    wrapMode: Text.Wrap
  }

  Column {
    id: header
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.top: parent.top
    spacing: Style.spacing.xxl

    Rectangle {
      id: verdict
      readonly property color tone: root.stateColor(root.barState)
      width: parent.width
      height: verdictColumn.implicitHeight + Style.spacing.xxl * 2
      color: Qt.alpha(tone, 0.14)

      ColumnLayout {      // the verdict on top; underneath, what's left to do and the buttons
        id: verdictColumn
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.margins: Style.spacing.xxxl
        spacing: Style.spacing.xl

        RowLayout {
          Layout.fillWidth: true
          spacing: Style.spacing.xxxl
          Text {
            textFormat: Text.PlainText
            text: ({ ok: "\u{F05E0}", warn: "\u{F0026}", fail: "\u{F0159}" })[root.barState] || "\u{F0625}"
            color: verdict.tone
            font.family: root.fontFamily
            font.pixelSize: Math.round(Style.font.display * 1.7)
          }
          ColumnLayout {
            Layout.fillWidth: true
            spacing: Style.spacing.xxs
            Text {
              textFormat: Text.PlainText
              text: root.barState === "unknown" ? strings.t(root.busy ? "summary.checking" : "verdict.none")
                : strings.t(root.barState === "ok" ? "verdict.ok" : "verdict.bad")
              color: verdict.tone
              font.family: root.fontFamily
              font.pixelSize: Style.font.display
              font.bold: true
              wrapMode: Text.Wrap
              Layout.fillWidth: true
            }
            Label {
              readonly property bool onSpec: Model.summaryKey(root.report, root.error, false) === "ok"
              Layout.fillWidth: true
              color: root.foreground
              font.pixelSize: Style.font.body
              font.bold: onSpec          // the verdict's own sentence stands out
              font.italic: onSpec
              text: {
                var key = Model.summaryKey(root.report, root.error, false)
                var below = Model.belowCount(root.report)      // the headline must not say more than the pages do
                if (key === "ok" && below > 0) return strings.tn("verdict.okBelow", below).arg(Commons.I18n.formatNumber(below))
                if (key === "ok") return strings.t("verdict.okText")
                if (key !== "warn" && key !== "fail") return root.busy ? "" : strings.t("summary." + key)
                var count = root.report.summary.fail + root.report.summary.warn
                return strings.tn("verdict.fix", count).arg(Commons.I18n.formatNumber(count))
                  .arg(Model.problems(root.report).map(root.partName).join(", "))
              }
              visible: text !== ""
            }
          }
          Text {      // which OnSpec this is, in the corner
            textFormat: Text.PlainText
            text: Model.versionLabel(root.report, strings.t("version.modified"))
            visible: text !== ""
            color: root.dim
            font.family: root.fontFamily
            font.pixelSize: Style.font.body
            Layout.alignment: Qt.AlignTop | Qt.AlignRight
          }
        }
        Rectangle {
          Layout.fillWidth: true
          implicitHeight: 1
          color: Qt.alpha(verdict.tone, 0.3)
        }
        RowLayout {
          Layout.fillWidth: true
          spacing: Style.spacing.xl
          Column {      // short and clickable: "2 upgrades available", "1 setting to confirm"
            Layout.alignment: Qt.AlignVCenter
            Layout.minimumWidth: implicitWidth
            spacing: 0
            visible: root.barState !== "unknown"
            Repeater {
              id: statusRepeater
              model: Model.statusLine(root.report)
              Text {
                required property var modelData
                textFormat: Text.PlainText
                text: strings.tn("status." + modelData.key, modelData.count).arg(Commons.I18n.formatNumber(modelData.count))
                color: modelData.key === "upgrades" ? green.orange : modelData.key === "below" ? green.calm : root.soft
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
                font.underline: statusMouse.containsMouse
                MouseArea {
                  id: statusMouse
                  anchors.fill: parent
                  hoverEnabled: true
                  cursorShape: Qt.PointingHandCursor
                  onClicked: root.showPart(modelData.part)
                }
              }
            }
            Text {      // nothing to update or confirm
              visible: statusRepeater.count === 0 && root.barState === "ok" && !root.busy
              textFormat: Text.PlainText
              text: strings.t("status.upToDate")
              color: verdict.tone
              font.family: root.fontFamily
              font.pixelSize: Style.font.body
              font.bold: true
            }
          }
          Item {      // the buttons share the rest of the row in equal slots; four that don't fit make two rows
            id: actions
            readonly property var shown: [shareButton, setupButton, updateAllButton, recheckButton]
              .filter(function(b) { return b.visible })
            readonly property real cell: Math.ceil(Math.max.apply(null, shown.map(function(b) { return b.implicitWidth }).concat([0])))
            readonly property int gap: Style.spacing.lg
            readonly property int columns: width + 1 >= shown.length * cell + (shown.length - 1) * gap ? Math.max(1, shown.length) : 2
            readonly property int slot: Math.floor((width - (columns - 1) * gap) / columns)      // whole pixels, so they match
            readonly property real rowHeight: Math.max.apply(null, shown.map(function(b) { return b.implicitHeight }).concat([0]))
            function xOf(b) { var k = shown.indexOf(b) % columns; return width - (columns - k) * (slot + gap) + gap }
            function yOf(b) { return Math.floor(shown.indexOf(b) / columns) * (rowHeight + gap) }
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            Layout.minimumWidth: cell * 2 + gap
            implicitHeight: shown.length ? Math.ceil(shown.length / columns) * (rowHeight + gap) - gap : 0
            Button {      // Share my hardware: loud when some parts have no profile yet
              id: shareButton
              width: actions.slot
              x: actions.xOf(shareButton)
              y: actions.yOf(shareButton)
              readonly property int unknown: Model.shareCount(root.report)
              visible: !!root.report
              text: unknown > 0 ? strings.tn("share.count", unknown).arg(unknown) : strings.t("share")
              iconText: "\u{F0497}"
              bordered: true
              foreground: unknown > 0 ? green.orange : root.foreground
              fontFamily: root.fontFamily
              tooltipText: strings.t("share.tip")
              onClicked: { root.showPart(root.sharePage); root.shareRequested() }
            }
            Button {      // Set up: one button installs or turns on everything OnSpec could read more with here
              id: setupButton
              width: actions.slot
              x: actions.xOf(setupButton)
              y: actions.yOf(setupButton)
              readonly property var needed: Model.setupNeeded(root.report)
              visible: needed.length > 0
              text: strings.tn("setup.count", needed.length).arg(needed.length)
              iconText: "\u{F01DA}"
              bordered: true
              foreground: green.orange
              fontFamily: root.fontFamily
              tooltipText: strings.t("setup.tip").arg(needed.join(", "))
              onClicked: root.setupRequested()
            }
            Button {      // Update All: Omarchy's own updates; the rows say how the makers' ones install
              id: updateAllButton
              width: actions.slot
              x: actions.xOf(updateAllButton)
              y: actions.yOf(updateAllButton)
              readonly property var updates: Model.installable(root.report)
              visible: updates.count > 0
              text: strings.t("updateAll")
              iconText: "\u{F06B0}"
              bordered: true
              foreground: green.orange
              fontFamily: root.fontFamily
              tooltipText: strings.tn("updateAll.tip", updates.count).arg(updates.count)
              onClicked: root.installRequested(updates.command)
            }
            Button {
              id: recheckButton
              width: actions.slot
              x: actions.xOf(recheckButton)
              y: actions.yOf(recheckButton)
              text: strings.t("recheck")
              iconText: "\u{F0450}"
              iconSpinning: root.busy
              bordered: true
              foreground: root.foreground
              fontFamily: root.fontFamily
              onClicked: root.recheckRequested()
            }
          }
        }
      }
    }

    Column {
      visible: root.error !== ""
      width: parent.width
      spacing: Style.spacing.sm
      Label {
        width: parent.width
        text: root.error ? strings.t("error." + root.error) : ""
        color: Commons.Color.urgent
      }
      Label {
        visible: root.error === "failed"
        width: parent.width
        text: root.program + " check"
        color: root.foreground
      }
    }

    RowLayout {
      visible: root.page !== ""
      width: parent.width
      spacing: Style.spacing.xxl
      Button {
        text: strings.t("detail.back")
        iconText: Commons.I18n.rightToLeft ? "\u{F0142}" : "\u{F0141}"
        bordered: true
        foreground: root.foreground
        fontFamily: root.fontFamily
        Layout.alignment: Qt.AlignTop
        onClicked: root.showPart("")
      }
      ColumnLayout {
        Layout.fillWidth: true
        spacing: Style.spacing.xxs
        Label {
          text: root.page === root.logPage ? strings.t("changes.title")
              : root.page === root.sharePage ? strings.t(root.sharingUpdate ? "share.update.title" : "share.title") : (root.page ? root.partName(root.page) : "")
          color: root.foreground
          font.pixelSize: Style.font.title
          font.bold: true
          Layout.fillWidth: true
        }
        Label {
          visible: root.page === root.logPage
          text: strings.t("changes.about")
          Layout.fillWidth: true
        }
        Label {
          visible: root.page === root.sharePage
          text: strings.t(root.sharingUpdate ? "share.update.about" : "share.about")
          Layout.fillWidth: true
        }
        Repeater {
          model: root.page && !root.inBlocks ? Model.parts(root.report, root.page) : []      // a block's heading names its part
          ColumnLayout {
            id: part
            required property var modelData
            Layout.fillWidth: true
            spacing: 0
            Label {
              text: part.modelData.name + (part.modelData.detail ? " · " + part.modelData.detail : "")
              Layout.fillWidth: true
            }
            Label {
              text: Model.ratedBy(part.modelData) ? strings.t("detail.profile").arg(Model.ratedBy(part.modelData)) : strings.t(Model.unratedKey(part.modelData))
              color: root.dim
              Layout.fillWidth: true
            }
          }
        }
      }
    }
  }

  Flickable {
    id: list
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.top: header.bottom
    anchors.topMargin: Style.spacing.xxl
    anchors.bottom: parent.bottom
    contentWidth: width
    contentHeight: listColumn.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    flickableDirection: Flickable.VerticalFlick
    interactive: contentHeight > height
    Controls.ScrollBar.vertical: Controls.ScrollBar { policy: Controls.ScrollBar.AsNeeded }

    Column {
      id: listColumn
      width: list.width
      spacing: root.page === root.logPage ? Style.spacing.xl : Style.spacing.xxs

      Grid {
        id: grid
        visible: root.page === "" && root.tiles.length > 0
        columns: root.columns
        spacing: Style.spacing.lg
        bottomPadding: Style.spacing.lg
        readonly property real cell: Math.floor((listColumn.width - spacing * (columns - 1)) / columns)

        Repeater {
          model: root.page === "" ? root.tiles : []
          PartTile {
            id: partTile
            required property var modelData
            required property int index
            width: grid.cell
            tile: modelData
            name: root.partName(modelData.key)
            words: modelData.ask ? strings.t("tile." + modelData.ask) : modelData.brief
            stateColor: root.stateColor(modelData.state)
            foreground: root.foreground
            fontFamily: root.fontFamily
            hasCursor: root.tileIndex === index
            onHasCursorChanged: if (hasCursor && !pointerGate.primed) root.scrollTo(partTile)
            onPointerMoved: function(item, mouse) { if (pointerGate.moved(item, mouse)) root.tileIndex = index }
            onOpened: root.showPart(modelData.key)
          }
        }
      }
      CursorSurface {
        id: logLine
        visible: grid.visible && root.boots.length > 0
        width: parent.width
        height: logText.implicitHeight + Style.spacing.md * 2
        foreground: root.foreground
        hasCursor: visible && root.tileIndex === root.tiles.length
        onHasCursorChanged: if (hasCursor && !pointerGate.primed) root.scrollTo(logLine)
        RowLayout {
          id: logText
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          anchors.leftMargin: Style.spacing.lg
          anchors.rightMargin: Style.spacing.lg
          spacing: Style.spacing.lg
          Label { text: "\u{F02DA}"; color: root.foreground }
          Label {
            text: logLine.visible ? root.lastChangeText() : ""
            color: root.foreground
            elide: Text.ElideRight
            wrapMode: Text.NoWrap
            Layout.fillWidth: true
          }
          Label { text: Commons.I18n.rightToLeft ? "\u{F0141}" : "\u{F0142}"; color: root.dim }
        }
        MouseArea {
          id: logArea
          anchors.fill: parent
          hoverEnabled: true
          cursorShape: Qt.PointingHandCursor
          onPositionChanged: function(mouse) { if (pointerGate.moved(logArea, mouse)) root.tileIndex = root.tiles.length }
          onClicked: root.showPart(root.logPage)
        }
      }
      Rectangle {      // the one-time notice before anything is shared automatically
        visible: grid.visible && Model.needsNotice(root.autoShared)
        width: parent.width
        color: Qt.rgba(0, 0, 0, 0.28)
        radius: Style.cornerRadius
        implicitHeight: noticeColumn.implicitHeight + Style.spacing.lg * 2
        ColumnLayout {
          id: noticeColumn
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.top: parent.top
          anchors.margins: Style.spacing.lg
          spacing: Style.spacing.md
          Label {
            text: strings.t("notice.title")
            color: root.foreground
            font.bold: true
            Layout.fillWidth: true
          }
          Label {
            text: strings.tn("notice.body", root.autoShared ? root.autoShared.new : 0)
                    .arg(root.autoShared ? root.autoShared.new : 0)
            color: root.soft
            wrapMode: Text.Wrap
            Layout.fillWidth: true
          }
          RowLayout {
            spacing: Style.spacing.md
            Button {
              text: strings.t("notice.keep")
              iconText: "\u{F0497}"
              bordered: true
              foreground: green.orange
              fontFamily: root.fontFamily
              onClicked: root.autoShareToggled(true)
            }
            Button {
              text: strings.t("notice.off")
              bordered: true
              foreground: root.foreground
              fontFamily: root.fontFamily
              onClicked: root.autoShareToggled(false)
            }
          }
        }
      }
      Repeater {       // Fix With Agent: what the agent found; once OnSpec sees the update, Share how
        model: grid.visible ? Model.plans(root.report) : []
        delegate: Rectangle {
          id: planCard
          required property var modelData
          readonly property bool updated: modelData.state === "updated"
          width: parent ? parent.width : 0
          color: Qt.rgba(0, 0, 0, 0.28)
          radius: Style.cornerRadius
          implicitHeight: planColumn.implicitHeight + Style.spacing.lg * 2
          ColumnLayout {
            id: planColumn
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: Style.spacing.lg
            spacing: Style.spacing.md
            Label {
              text: strings.t(planCard.updated ? "updated.title" : "found.title").arg(planCard.modelData.part)
              color: root.foreground
              font.bold: true
              wrapMode: Text.Wrap
              Layout.fillWidth: true
            }
            Label {
              text: planCard.updated
                    ? strings.t("updated.body").arg(planCard.modelData.before).arg(planCard.modelData.after)
                    : root.say(Model.foundWords(planCard.modelData))
              color: root.soft
              wrapMode: Text.Wrap
              Layout.fillWidth: true
            }
            RowLayout {
              spacing: Style.spacing.md
              Button {
                visible: planCard.updated
                text: strings.t("found.share")
                iconText: "\u{F0497}"
                bordered: true
                foreground: green.orange
                fontFamily: root.fontFamily
                onClicked: { root.showPart(root.sharePage); root.shareUpdateRequested(planCard.modelData.id) }
              }
              Button {
                text: strings.t("found.forget")
                bordered: true
                foreground: root.foreground
                fontFamily: root.fontFamily
                onClicked: root.planDiscardRequested(planCard.modelData.id)
              }
            }
          }
        }
      }
      RowLayout {      // automatic sharing filed parts never shared before
        visible: grid.visible && !!root.autoShared && root.autoShared.sent
        width: parent.width
        spacing: Style.spacing.lg
        Label {
          text: strings.tn("share.auto.sent", root.autoShared ? root.autoShared.new : 0)
                  .arg(root.autoShared ? root.autoShared.new : 0)
          color: root.foreground
          Layout.fillWidth: true
        }
        Button {
          visible: !!root.autoShared && root.autoShared.url !== ""
          text: strings.t("share.openIssue")
          bordered: true
          foreground: root.foreground
          fontFamily: root.fontFamily
          onClicked: Qt.openUrlExternally(root.autoShared.url)
        }
      }
      RowLayout {      // a newer OnSpec on GitHub
        visible: grid.visible && !!root.update && root.update.available
        width: parent.width
        spacing: Style.spacing.lg
        Label {
          text: root.updateState === "failed" ? strings.t("update.failed")
              : strings.tn("update.ready", root.update ? root.update.behind : 0).arg(root.update ? root.update.behind : 0)
          color: root.updateState === "failed" ? Commons.Color.urgent : root.foreground
          Layout.fillWidth: true
        }
        Button {
          text: strings.t(root.updateState === "updating" ? "update.updating" : "update.button")
          enabled: root.updateState !== "updating"
          iconText: "\u{F06B0}"
          bordered: true
          foreground: green.orange
          fontFamily: root.fontFamily
          tooltipText: root.update ? root.update.changes.join("\n") : ""
          onClicked: root.updateRequested()
        }
      }
      Label {
        visible: grid.visible
        width: parent.width
        color: root.dim
        text: strings.t("tiles.hint")
      }

      Column {      // the Share page: what will be sent, a note, then Send
        visible: root.page === root.sharePage
        width: listColumn.width
        spacing: Style.spacing.md

        Label {
          visible: root.shareState === "loading" || root.shareState === "failed"
          width: parent.width
          text: strings.t(root.shareState === "failed" ? "share.failed" : "share.loading")
        }
        Rectangle {      // Share how: the exact public update report, as plain text
          visible: root.sharingUpdate && !!root.share
          width: parent.width
          color: Qt.rgba(0, 0, 0, 0.35)
          radius: Style.cornerRadius
          height: visible ? reportColumn.implicitHeight + Style.spacing.lg * 2 : 0
          Column {
            id: reportColumn
            x: Style.spacing.lg
            y: Style.spacing.lg
            width: parent.width - Style.spacing.lg * 2
            spacing: Style.spacing.md
            Text {
              width: parent.width
              textFormat: Text.PlainText
              wrapMode: Text.WrapAnywhere
              text: root.sharingUpdate && root.share ? root.share.title : ""
              color: root.foreground
              font.bold: true
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }
            Text {
              width: parent.width
              textFormat: Text.PlainText
              wrapMode: Text.WrapAnywhere
              text: root.sharingUpdate && root.share ? root.share.body : ""
              color: root.soft
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }
          }
        }
        Text {      // Share Spec: the issue's title, then its parts, then the rest of what Send files
          visible: !!root.share && !root.sharingUpdate
          width: parent.width
          textFormat: Text.PlainText
          wrapMode: Text.WrapAnywhere
          text: root.share && !root.sharingUpdate ? root.share.title : ""
          color: root.foreground
          font.bold: true
          font.family: root.fontFamily
          font.pixelSize: Style.font.bodySmall
        }
        Repeater {
          model: root.share && !root.sharingUpdate && root.share.fields ? String(root.share.fields.parts || "").split("\n") : []
          Text {
            required property string modelData
            readonly property bool unknown: modelData.indexOf("no profile yet") !== -1
            width: parent.width
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            text: modelData.replace(/^- /, "")
            color: unknown ? green.orange : root.soft
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
          }
        }
        Rectangle {      // the draft profiles, check results and version, exactly as Send files them
          visible: !root.sharingUpdate && !!root.share && root.share.sections.length > 0
          width: parent.width
          color: Qt.rgba(0, 0, 0, 0.35)
          radius: Style.cornerRadius
          height: visible ? sectionsColumn.implicitHeight + Style.spacing.lg * 2 : 0
          Column {
            id: sectionsColumn
            x: Style.spacing.lg
            y: Style.spacing.lg
            width: parent.width - Style.spacing.lg * 2
            spacing: Style.spacing.md
            Repeater {
              model: !root.sharingUpdate && root.share && root.share.sections ? root.share.sections : []
              Column {
                required property var modelData
                width: sectionsColumn.width
                spacing: Style.spacing.xs
                Text {
                  width: parent.width
                  textFormat: Text.PlainText
                  wrapMode: Text.WrapAnywhere
                  text: modelData.heading
                  color: root.foreground
                  font.bold: true
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.bodySmall
                }
                Text {
                  width: parent.width
                  textFormat: Text.PlainText
                  wrapMode: Text.WrapAnywhere
                  text: modelData.text
                  color: root.soft
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.bodySmall
                }
              }
            }
          }
        }
        TextField {
          id: noteField
          visible: !root.sharingUpdate && (root.shareState === "ready" || root.shareState === "sending")
          width: parent.width
          enabled: root.shareState === "ready"
          placeholderText: strings.t("share.note")
          foreground: root.foreground
          font.family: root.fontFamily
          onAccepted: root.shareSendRequested(text)
        }
        Toggle {
          visible: !!root.share && !root.sharingUpdate
          width: parent.width
          label: strings.t("share.auto")
          description: strings.t(root.share && (root.share.gh || root.share.relay) ? "share.auto.about" : "share.auto.needsGh")
          checked: !!root.share && root.share.auto
          onClicked: root.autoShareToggled(!checked)
        }
        Label {
          visible: !!root.share && (root.shareState === "ready" || root.shareState === "sending")
          width: parent.width
          text: root.sharingUpdate
                ? strings.t("share.update.release") + " " + strings.t(!root.share ? "share.viaBrowser" : root.share.via === "gh" ? "share.viaGh"
                                                                      : root.share.via === "relay" ? "share.viaRelay" : "share.viaBrowser")
                : strings.t("share.release") + " " + strings.t(!root.share ? "share.viaBrowser" : root.share.gh ? "share.viaGh"
                                                         : root.share.relay ? "share.viaRelay" : "share.viaBrowser")
        }
        Label {
          visible: root.shareState === "sent" || root.shareState === "opened"
          width: parent.width
          color: root.foreground
          text: strings.t(root.shareState === "sent" ? "share.sent" : "share.opened")
        }
        RowLayout {
          spacing: Style.spacing.md
          Button {
            visible: root.shareState === "ready" || root.shareState === "sending"
            enabled: root.shareState === "ready"
            text: strings.t(root.shareState === "sending" ? "share.sending" : "share.send")
            iconText: "\u{F048A}"
            bordered: true
            foreground: green.orange
            fontFamily: root.fontFamily
            onClicked: root.shareSendRequested(noteField.text)
          }
          Button {
            visible: (root.shareState === "sent" || root.shareState === "opened") && root.shareUrl !== ""
            text: strings.t(root.shareState === "sent" ? "share.openIssue" : "share.openForm")
            bordered: true
            foreground: root.foreground
            fontFamily: root.fontFamily
            onClicked: Qt.openUrlExternally(root.shareUrl)
          }
          Button {
            text: strings.t(root.shareState === "sent" || root.shareState === "opened" ? "share.done" : "share.cancel")
            bordered: true
            foreground: root.foreground
            fontFamily: root.fontFamily
            onClicked: { noteField.text = ""; root.showPart("") }
          }
        }
      }

      Repeater {
        model: root.page === root.logPage ? root.boots : []
        BootRow {
          required property var modelData
          width: listColumn.width
          boot: modelData
          when: root.when(modelData.at, true)
          catalog: strings
          good: green.value
          foreground: root.foreground
          fontFamily: root.fontFamily
        }
      }
      Label {
        visible: root.page === root.logPage && root.boots.length >= 30
        width: parent.width
        color: root.dim
        text: strings.t("changes.older")
      }

      // Every part page is a table: Check, Measured, Rated (Device, Installed, Newest on Firmware); Check, Now,
      // Should be on a page drawn in blocks.
      component TableHead: Item {
        id: tableHead
        property var headings: []
        readonly property color gridColor: Qt.rgba(root.foreground.r, root.foreground.g, root.foreground.b, 0.12)
        width: listColumn.width
        height: visible ? tableHeader.implicitHeight + Style.spacing.sm * 2 : 0
        RowLayout {
          id: tableHeader
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          anchors.leftMargin: Style.spacing.lg
          anchors.rightMargin: Style.spacing.lg
          spacing: Style.spacing.lg
          Item { Layout.preferredWidth: Style.space(16) }
          Label { text: tableHead.headings.length ? strings.t(tableHead.headings[0]) : ""; Layout.fillWidth: true; Layout.preferredWidth: 1 }
          Label { id: headSecond; text: tableHead.headings.length ? strings.t(tableHead.headings[1]) : ""; Layout.preferredWidth: listColumn.width * 0.22 }
          Label { id: headThird; text: tableHead.headings.length ? strings.t(tableHead.headings[2]) : ""; Layout.preferredWidth: listColumn.width * 0.32 }
          Item { Layout.preferredWidth: Style.space(12) }
        }
        Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; height: 1; color: tableHead.gridColor }
        Repeater {
          model: [headSecond, headThird]
          Rectangle {
            required property var modelData
            x: tableHeader.x + modelData.x - Style.spacing.lg / 2
            width: 1
            height: tableHead.height
            color: tableHead.gridColor
          }
        }
      }

      TableHead {
        headings: root.rows.length > 0 ? Model.columns(root.rows[0].category, false) : []
        visible: root.page !== "" && root.page !== root.logPage && root.page !== root.sharePage
                 && root.rows.length > 0 && !root.inBlocks
      }

      component Row: CheckRow {
        id: checkRow
        required property var modelData
        width: listColumn.width
        result: modelData
        catalog: strings
        part: root.inBlocks ? null : Model.rowPart(root.report, modelData)
        inBlock: root.inBlocks
        open: root.isOpen(modelData)
        busy: root.busy
        good: green.value
        updateColor: green.orange
        barWidth: listColumn.width * 0.22
        valueWidth: listColumn.width * 0.32
        foreground: root.foreground
        fontFamily: root.fontFamily
        hasCursor: root.cursorId === modelData.id
        onHasCursorChanged: if (hasCursor && !pointerGate.primed) root.scrollTo(checkRow)
        onPointerMoved: function(item, mouse) { if (pointerGate.moved(item, mouse)) root.cursorId = modelData.id }
        onToggled: root.toggleRow(modelData)
        onActionRequested: root.runAction(modelData)
        onFixRequested: root.fixRequested(modelData.id)
      }

      Repeater {
        model: root.page === "" || root.page === root.logPage || root.inBlocks ? [] : root.rows
        Row {}
      }

      Repeater {      // a page in blocks: what each part is, then how it runs, its firmware last
        model: root.page === "" || root.page === root.logPage || !root.inBlocks ? [] : root.blocks
        Column {
          id: block
          required property var modelData
          required property int index
          readonly property string stop: "heading:" + index
          width: listColumn.width
          topPadding: index > 0 ? Style.spacing.xl : 0
          PartHeading {
            id: heading
            visible: !!block.modelData.part
            width: parent.width
            title: block.modelData.part ? root.blockTitle(block.modelData.part) : ""
            specs: block.modelData.part && block.modelData.part.specs ? block.modelData.part.specs.join(" · ") : ""
            verdict: root.verdictText(block.modelData.part)
            verdictColor: root.verdictColor(block.modelData.part)
            updates: block.modelData.part && block.modelData.part.updates > 0
              ? strings.tn("block.updates", block.modelData.part.updates).arg(Commons.I18n.formatNumber(block.modelData.part.updates)) : ""
            updateColor: green.orange
            notes: root.headingNotes(block.modelData.part)
            open: !!root.openHeadings[block.index]
            foreground: root.foreground
            fontFamily: root.fontFamily
            hasCursor: root.cursorId === block.stop
            onHasCursorChanged: if (hasCursor && !pointerGate.primed) root.scrollTo(heading)
            onPointerMoved: function(item, mouse) { if (pointerGate.moved(item, mouse)) root.cursorId = block.stop }
            onToggled: root.toggleHeading(block.index)
          }
          TableHead {      // the columns are named once, over the first rows on the page
            headings: Model.columns(root.page, true)
            visible: block.modelData.rows.length > 0
                     && root.blocks.findIndex(function(b) { return b.rows.length > 0 }) === block.index
          }
          Repeater {
            model: block.modelData.rows
            Row {}
          }
        }
      }
    }
  }
}

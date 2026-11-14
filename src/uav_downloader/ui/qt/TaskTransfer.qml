import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: info
    property var row
    property real columnWidth: 270
    Layout.fillWidth: false
    Layout.minimumWidth: columnWidth
    Layout.preferredWidth: columnWidth
    Layout.maximumWidth: columnWidth
    spacing: 4
    function size(value) {
        if (value < 0) return i18n.strings.qt_size_unknown
        const units = ["B", "KiB", "MiB", "GiB", "TiB"]
        let amount = value, unit = 0
        while (amount >= 1024 && unit < units.length - 1) { amount /= 1024; ++unit }
        return (unit === 0 ? amount.toFixed(0) : amount.toFixed(2)) + " " + units[unit]
    }
    function description() {
        if (!row) return ""
        const prefix = row.size_recorded ? i18n.strings.qt_size_recorded : ""
        if (row.file_bytes >= 0) return prefix + i18n.strings.qt_size_file + size(row.file_bytes)
        if (row.downloaded_bytes < 0) return ["已下載", "未偵測到日語語音", "未完成", "已取消", "已暫停"].indexOf(row.state) >= 0 || i18n.stoppingStates.indexOf(row.state) >= 0 ? i18n.strings.qt_size_unknown : i18n.strings.qt_size_pending
        if (row.size_kind === "segments") return prefix + i18n.strings.qt_size_stored + size(row.downloaded_bytes) + " · " + i18n.strings.qt_size_unknown
        return prefix + size(row.downloaded_bytes) + " / " + size(row.total_bytes)
    }
    function progressText() {
        if (!row) return ""
        const parts = []
        if (row.state === "下載中" && row.size_kind === "segments") parts.push(row.segments_done + "/" + row.segments_total + " " + i18n.strings.qt_segments)
        if (row.progress > 0 || !(row.state === "下載中" && row.size_kind !== "segments" && row.total_bytes < 0)) parts.push(row.progress + "%")
        if (row.speed) parts.push(row.speed.replace(" MB/s", " MiB/s").replace(" KB/s", " KiB/s"))
        if (row.eta) parts.push("ETA " + row.eta)
        return parts.join(" · ")
    }
    ProgressBar {
        objectName: "taskProgressBar"
        Layout.fillWidth: true
        palette.dark: palette.highlight
        value: info.row ? info.row.progress / 100 : 0
        indeterminate: !!info.row && info.row.state === "下載中" && info.row.progress <= 0 && info.row.size_kind !== "segments" && info.row.total_bytes < 0 && info.row.file_bytes < 0
    }
    Label {
        id: sizeLabel
        objectName: "taskSizeLabel"
        text: info.description()
        wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
        Layout.fillWidth: true; Layout.preferredHeight: metricFont.height * 2
        font.pixelSize: 12
        FontMetrics { id: metricFont; font: sizeLabel.font }
        HoverHandler { id: sizeHover }
        ToolTip.visible: sizeHover.hovered && truncated; ToolTip.text: text
    }
    Label {
        text: info.progressText()
        wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
        Layout.fillWidth: true; Layout.preferredHeight: metricFont.height * 2
        color: palette.placeholderText; font.pixelSize: 12
        HoverHandler { id: progressHover }
        ToolTip.visible: progressHover.hovered && truncated; ToolTip.text: text
    }
}

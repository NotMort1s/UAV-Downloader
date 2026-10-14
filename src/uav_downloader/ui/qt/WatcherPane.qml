import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

ColumnLayout {
    id: pane
    spacing: 8
    property bool independentQuality: false
    property var folderInputTarget: null
    function chooseFolder(target) {
        folderInputTarget = target
        watchFolder.currentFolder = controller.folderUrl(target.text)
        watchFolder.open()
    }
    FolderDialog {
        id: watchFolder
        onAccepted: { if (pane.folderInputTarget) pane.folderInputTarget.text = controller.localFolder(selectedFolder) }
    }
    function values() {
        const overrides = {}
        for (let i = 0; i < siteOverrides.count; ++i) {
            const row = siteOverrides.itemAt(i)
            const entry = {}
            if (row.folder.trim()) entry.output_folder = row.folder.trim()
            if (row.dateValue.trim()) entry.baseline_date = row.dateValue.trim()
            if (Object.keys(entry).length) overrides[row.siteName] = entry
        }
        const cfg = {output_folder: output.text.trim(), baseline_date: baseline.text.trim(),
            site_settings: overrides, version_preference: version.currentText, subtitle_mode: subtitle.currentText,
            scan_schedule: {mode: scheduleMode.currentText, interval_hours: interval.value, daily_time: dailyTime.text}}
        if (independentQuality) cfg.resolution = watchResolution.currentText
        return cfg
    }
    Connections {
        target: watcher
        function onConfigChanged() {
            const cfg = watcher.config
            output.text = cfg.output_folder
            baseline.text = cfg.baseline_date
            version.currentIndex = version.model.indexOf(cfg.version_preference)
            subtitle.currentIndex = subtitle.model.indexOf(cfg.subtitle_mode)
            scheduleMode.currentIndex = scheduleMode.model.indexOf(cfg.scan_schedule.mode)
            interval.value = cfg.scan_schedule.interval_hours
            dailyTime.text = cfg.scan_schedule.daily_time
            watchResolution.currentIndex = watchResolution.model.indexOf(cfg.resolution || "highest")
            for (let i = 0; i < siteOverrides.count; ++i) {
                const row = siteOverrides.itemAt(i)
                const override = cfg.site_settings[row.siteName] || {}
                row.folder = override.output_folder || ""
                row.dateValue = override.baseline_date || ""
            }
        }
        function onLogsAppended(text) {
            const nearEnd = logScroll.contentItem.contentY >= logScroll.contentItem.contentHeight - logScroll.height - 30
            logText.append(text)
            // Bound retained text; widget count stays constant during long monitoring runs.
            if (logText.length > 120000) logText.remove(0, logText.length - 90000)
            if (nearEnd) logScroll.contentItem.contentY = Math.max(0, logScroll.contentItem.contentHeight - logScroll.height)
        }
    }
    ScrollView {
        id: configScroll
        Layout.fillWidth: true
        Layout.minimumHeight: 100
        Layout.preferredHeight: Math.min(configForm.implicitHeight, 180)
        contentWidth: availableWidth
        clip: true
        ColumnLayout {
        id: configForm
        width: configScroll.availableWidth
        spacing: 8
    RowLayout {
        Layout.fillWidth: true; enabled: !watcher.busy && !controller.closing
        Label { text: i18n.strings.save_location }
        TextField { id: output; Layout.fillWidth: true }
        Button { text: i18n.strings.browse_folder; onClicked: pane.chooseFolder(output) }
        Label { text: i18n.strings.qt_baseline }
        TextField { id: baseline; Layout.preferredWidth: 130; placeholderText: "YYYY-MM-DD" }
    }
    RowLayout {
        enabled: !watcher.busy && !controller.closing
        ChoiceBox { id: scheduleMode; model: ["interval", "daily"] }
        SpinBox { id: interval; from: 1; to: 168; value: 24; enabled: scheduleMode.currentText === "interval" }
        Label { text: i18n.strings.qt_local_time }
        TextField { id: dailyTime; text: "18:00"; Layout.preferredWidth: 80; enabled: scheduleMode.currentText === "daily" }
        ChoiceBox { id: version; Layout.preferredWidth: 180; model: ["chinese-subtitle", "uncensored", "standard", "english-subtitle", "reducing-mosaic"] }
        ChoiceBox { id: subtitle; Layout.preferredWidth: 180; model: ["none", "ja", "en", "zh", "all"] }
    }
    RowLayout {
        visible: pane.independentQuality
        enabled: !watcher.busy && !controller.closing
        Label { text: i18n.strings.resolution_setting }
        ChoiceBox { id: watchResolution; model: ["highest", "lowest", "1080", "720", "480", "360"] }
    }
    Frame {
        Layout.fillWidth: true
        padding: 4
        ColumnLayout {
            anchors.fill: parent
            CheckBox { id: advanced; objectName: "watchSiteOverrides"; text: i18n.strings.st_site_settings_button }
            Repeater {
                id: siteOverrides; model: ["JableTV", "MissAV", "SupJav", "Hanime1"]
                delegate: RowLayout {
                    required property string modelData
                    property string siteName: modelData
                    property alias folder: folderInput.text
                    property alias dateValue: dateInput.text
                    visible: advanced.checked
                    enabled: !watcher.busy && !controller.closing
                    Label { text: modelData; Layout.preferredWidth: 80 }
                    TextField { id: folderInput; placeholderText: i18n.strings.st_site_use_default_folder; Layout.fillWidth: true }
                    Button { text: i18n.strings.browse_folder; onClicked: pane.chooseFolder(folderInput) }
                    TextField { id: dateInput; placeholderText: i18n.strings.st_site_use_default_date; Layout.preferredWidth: 160 }
                }
            }
        }
    }
        }
    }
    RowLayout {
        enabled: !controller.closing
        ComboBox { id: site; model: ["JableTV", "MissAV", "SupJav", "Hanime1"]; onActivated: watcher.setFilter(currentText, filter.text) }
        TextField { id: filter; placeholderText: i18n.strings.st_filter_categories; Layout.fillWidth: true; onTextChanged: watcher.setFilter(site.currentText, text) }
        Button { text: i18n.strings.qt_select_visible; onClicked: watcher.selectVisible(true) }
        Button { text: i18n.strings.qt_deselect_visible; onClicked: watcher.selectVisible(false) }
    }
    ListView {
        id: targetList; objectName: "watchTargetList"
        Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumHeight: 120
        clip: true; reuseItems: true; model: watchTargets
        enabled: !watcher.busy && !controller.closing
        ScrollBar.vertical: ScrollBar {}
        delegate: CheckBox {
            required property int index
            required property string group
            required property string label
            required property bool selected
            width: targetList.width - 12
            text: group + " / " + label
            checked: selected
            onClicked: watcher.select(index, checked)
        }
    }
    RowLayout {
        enabled: !watcher.busy && !controller.closing
        Button { objectName: "watchSaveButton"; text: i18n.strings.qt_save_monitor; onClicked: watcher.apply(pane.values(), "save") }
        Button { text: i18n.strings.st_start; enabled: !watcher.state.running; onClicked: watcher.apply(pane.values(), "monitor") }
        Button { text: i18n.strings.st_check_now; enabled: !watcher.state.running || watcher.state.monitoring; onClicked: watcher.apply(pane.values(), "check") }
        Button { text: i18n.strings.st_stop; enabled: watcher.state.running; onClicked: watcher.stop() }
        Label { text: watcher.state.status; Layout.fillWidth: true; elide: Text.ElideRight }
    }
    Label { text: watcher.state.scan || watcher.state.title; Layout.fillWidth: true; elide: Text.ElideRight; textFormat: Text.PlainText }
    ProgressBar { Layout.fillWidth: true; value: watcher.state.progress / 100; indeterminate: watcher.state.progress < 0 }
    ScrollView {
        id: logScroll; Layout.fillWidth: true; Layout.preferredHeight: 100; clip: true
        TextArea { id: logText; readOnly: true; textFormat: TextEdit.PlainText; wrapMode: TextEdit.Wrap }
    }
}

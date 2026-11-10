import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

ColumnLayout {
    id: pane
    spacing: 8
    property bool independentQuality: false
    function prepareClose() { watcher.prepareClose(values()) }
        CalendarDialog { id: calendar }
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
    RowLayout {
        Layout.fillWidth: true
        CheckBox { id: showConfig; objectName: "watchShowConfig"; text: i18n.strings.qt_show_settings; checked: true }
        Label { text: watcher.state.schedule || ""; Layout.fillWidth: true }
        Label { text: i18n.strings.qt_next_scan.replace("{time}", watcher.state.nextScan || ""); elide: Text.ElideRight; Layout.fillWidth: true }
        Label { text: watcher.state.timezone || "" }
    }
    ScrollView {
        id: configScroll
        visible: showConfig.checked
        Layout.fillWidth: true
        Layout.minimumHeight: 100
        Layout.preferredHeight: Math.min(configForm.implicitHeight, 130)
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
        TextField { id: baseline; objectName: "watchBaselineInput"; Layout.preferredWidth: 130; placeholderText: "YYYY-MM-DD" }
        Button { objectName: "watchCalendarButton"; text: i18n.strings.qt_calendar; onClicked: calendar.openFor(baseline) }
    }
    RowLayout {
        enabled: !watcher.busy && !controller.closing
        Label { text: i18n.strings.st_date_quick }
        ComboBox {
            objectName: "watchDatePreset"
            model: [i18n.strings.st_date_yesterday, i18n.strings.st_date_month_1, i18n.strings.st_date_month_2, i18n.strings.st_date_month_3, i18n.strings.st_date_month_6]
            currentIndex: -1
            onActivated: { baseline.text = watcher.datePreset(currentIndex); currentIndex = -1 }
        }
    }
    RowLayout {
        enabled: !watcher.busy && !controller.closing
        ChoiceBox { id: scheduleMode; model: ["interval", "daily"] }
        SpinBox { id: interval; from: 1; to: 168; value: 24; enabled: scheduleMode.currentText === "interval" }
        Label { text: i18n.strings.qt_local_time }
        TextField { id: dailyTime; text: "18:00"; Layout.preferredWidth: 80; enabled: scheduleMode.currentText === "daily" }
        ChoiceBox {
            id: version; objectName: "watchVersionChoice"; Layout.preferredWidth: 180
            model: ["chinese-subtitle", "uncensored", "standard", "english-subtitle", "reducing-mosaic", "all"]
            labels: ({"chinese-subtitle": i18n.strings.st_pref_chinese, uncensored: i18n.strings.st_pref_uncensored,
                standard: i18n.strings.st_pref_standard, "english-subtitle": i18n.strings.st_pref_english,
                "reducing-mosaic": i18n.strings.st_pref_reducing_mosaic, all: i18n.strings.st_pref_all})
        }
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
                id: siteOverrides; model: watcher.siteNames
                delegate: RowLayout {
                    required property string modelData
                    objectName: "watchSiteOverride-" + modelData
                    property string siteName: modelData
                    property alias folder: folderInput.text
                    property alias dateValue: dateInput.text
                    visible: advanced.checked
                    enabled: !watcher.busy && !controller.closing
                    Label { text: modelData; Layout.preferredWidth: 80 }
                    TextField { id: folderInput; placeholderText: i18n.strings.st_site_use_default_folder; Layout.fillWidth: true }
                    Button { text: i18n.strings.browse_folder; onClicked: pane.chooseFolder(folderInput) }
                    TextField { id: dateInput; placeholderText: i18n.strings.st_site_use_default_date; Layout.preferredWidth: 160 }
                    Button { text: i18n.strings.qt_calendar; onClicked: calendar.openFor(dateInput) }
                    ComboBox {
                        model: [i18n.strings.st_date_yesterday, i18n.strings.st_date_month_1, i18n.strings.st_date_month_2, i18n.strings.st_date_month_3, i18n.strings.st_date_month_6]
                        currentIndex: -1; Layout.preferredWidth: 130
                        onActivated: { dateInput.text = watcher.datePreset(currentIndex); currentIndex = -1 }
                    }
                }
            }
        }
    }
        }
    }
    RowLayout {
        enabled: !controller.closing
        ComboBox { id: site; objectName: "watchSiteChoice"; model: watcher.siteNames; onActivated: watcher.setFilter(currentText, filter.text) }
        TextField { id: filter; placeholderText: i18n.strings.st_filter_categories; Layout.fillWidth: true; onTextChanged: categoryFilterDelay.restart() }
        Timer { id: categoryFilterDelay; interval: 120; onTriggered: watcher.setFilter(site.currentText, filter.text) }
        Button { text: i18n.strings.qt_select_visible; onClicked: watcher.selectVisible(true) }
        Button { text: i18n.strings.qt_deselect_visible; onClicked: watcher.selectVisible(false) }
    }
    RowLayout {
        enabled: !controller.closing
        ComboBox {
            id: group; objectName: "watchGroupChoice"
            model: watcher.groups; textRole: "label"; valueRole: "id"; Layout.fillWidth: true
            onActivated: watcher.setGroup(currentValue || "")
        }
        Button { objectName: "watchSelectGroupButton"; text: i18n.strings.qt_select_group; onClicked: watcher.selectGroup(group.currentValue || "", true) }
        Button { text: i18n.strings.qt_deselect_group; onClicked: watcher.selectGroup(group.currentValue || "", false) }
        Button {
            objectName: "watchCollapseGroupButton"
            text: watcher.collapsedGroups.indexOf(group.currentValue) >= 0 ? i18n.strings.qt_expand_group : i18n.strings.qt_collapse_group
            enabled: !!group.currentValue
            onClicked: watcher.toggleGroup(group.currentValue)
        }
        Label { text: i18n.strings.qt_selected_tasks.replace("{n}", watcher.selectedCount) }
    }
    Connections { target: watcher; function onChanged() { group.currentIndex = Math.max(0, group.indexOfValue(watcher.filterGroup)) } }
    ListView {
        id: targetList; objectName: "watchTargetList"
        Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumHeight: 60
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
        Button { text: i18n.strings.st_check_now; enabled: !watcher.state.stopping && (!watcher.state.running || watcher.state.monitoring); onClicked: watcher.apply(pane.values(), "check") }
        Button { text: i18n.strings.st_stop; enabled: watcher.state.running && !watcher.state.stopping; onClicked: watcher.stop() }
        Label { text: watcher.state.status; Layout.fillWidth: true; elide: Text.ElideRight }
    }
    Label {
        id: activityTitle
        objectName: "watchActivityTitle"
        text: watcher.state.title || watcher.state.scan || ""
        Layout.fillWidth: true
        Layout.preferredHeight: watchTitleMetrics.height
        elide: Text.ElideRight; textFormat: Text.PlainText
        FontMetrics { id: watchTitleMetrics; font: activityTitle.font }
    }
    ProgressBar {
        objectName: "watchActivityProgress"
        opacity: activityTitle.text.length > 0 ? 1 : 0
        Layout.fillWidth: true
        value: watcher.state.progress / 100
        indeterminate: opacity > 0 && watcher.state.progress < 0
    }
    RowLayout {
        Layout.fillWidth: true
        Label {
            visible: watcher.state.total > 0
            text: i18n.strings.qt_watch_metrics.replace("{done}", watcher.state.done || 0).replace("{total}", watcher.state.total || 0).replace("{speed}", watcher.state.speed < 0 ? i18n.strings.subtitle_processing : (watcher.state.speed >= 1048576 ? (watcher.state.speed / 1048576).toFixed(1) + " MB/s" : (watcher.state.speed / 1024).toFixed(0) + " KB/s"))
        }
        Label { visible: !!watcher.state.scan; text: i18n.strings.qt_candidates.replace("{n}", watcher.state.candidates || 0) }
        Item { Layout.fillWidth: true }
        CheckBox { id: showActivity; objectName: "watchShowActivity"; text: i18n.strings.qt_show_activity }
    }
    ScrollView {
        id: logScroll; Layout.fillWidth: true; Layout.preferredHeight: 100; clip: true
        visible: showActivity.checked
        TextArea { id: logText; readOnly: true; textFormat: TextEdit.PlainText; wrapMode: TextEdit.Wrap }
    }
}

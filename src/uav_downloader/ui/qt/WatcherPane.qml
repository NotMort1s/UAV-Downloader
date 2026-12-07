import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

ColumnLayout {
    id: pane
    spacing: 8
    property bool independentQuality: false
    property bool configurationLoaded: false
    property string savedFields: ""
    readonly property bool editing: showConfig.checked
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
    function syncConfig() {
        const cfg = watcher.config
        if (!cfg.scan_schedule) return
        if (!pane.configurationLoaded) {
            pane.configurationLoaded = true
            showConfig.checked = !watcher.configured
        }
        const fields = JSON.stringify([cfg.output_folder, cfg.baseline_date, cfg.version_preference,
                                      cfg.subtitle_mode, cfg.scan_schedule, cfg.resolution, cfg.site_settings])
        if (pane.savedFields === fields) return
        pane.savedFields = fields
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
    function showTracking() {
        if (watcher.categoryToTrack.id) trackingReview.open()
        else trackingReview.close()
    }
    Component.onCompleted: { syncConfig(); showTracking() }
    Connections {
        target: watcher
        function onConfigChanged() { pane.syncConfig() }
        function onTrackingChanged() { pane.showTracking() }
        function onPlanSaved() {
            if (watcher.configured) showConfig.checked = false
        }
        function onLogsAppended(text) {
            const nearEnd = logScroll.contentItem.contentY >= logScroll.contentItem.contentHeight - logScroll.height - 30
            logText.append(text)
            // Bound retained text; widget count stays constant during long monitoring runs.
            if (logText.length > 120000) logText.remove(0, logText.length - 90000)
            if (nearEnd) logScroll.contentItem.contentY = Math.max(0, logScroll.contentItem.contentHeight - logScroll.height)
        }
    }
    Dialog {
        id: trackingReview
        objectName: "watchTrackReview"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(560, parent.width - 32)
        modal: true
        title: i18n.strings.qt_track_category
        closePolicy: Popup.NoAutoClose
        readonly property var target: watcher.categoryToTrack
        contentItem: ColumnLayout {
            Label {
                text: (trackingReview.target.site || "") + " · " + (trackingReview.target.name || "")
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                font.bold: true
                Layout.fillWidth: true
            }
            Label {
                text: (trackingReview.target.saved ? i18n.strings.qt_track_already_category + "\n" : "")
                    + i18n.strings.qt_track_category_policy
                        .replace("{baseline}", trackingReview.target.baseline_date || "")
                        .replace("{folder}", trackingReview.target.output_folder || "")
                    + "\n" + (watcher.state.schedule || "")
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
                Layout.fillWidth: true
            }
        }
        footer: DialogButtonBox {
            Button {
                text: i18n.strings.qt_return_to_view
                enabled: !watcher.busy
                onClicked: watcher.dismissTracking()
            }
            Button {
                objectName: "watchTrackConfirm"
                text: i18n.strings.qt_track_save_category
                visible: !trackingReview.target.saved
                enabled: !watcher.busy && !controller.closing && !!trackingReview.target.id
                onClicked: watcher.saveTracking()
            }
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        visible: pane.configurationLoaded
        Label {
            objectName: "watchSetupHint"
            visible: !watcher.configured
            text: i18n.strings.qt_watch_setup_hint
            Layout.fillWidth: true; wrapMode: Text.Wrap
        }
        RowLayout {
            visible: watcher.configured
            Layout.fillWidth: true
            Label { objectName: "watchLastScan"; text: watcher.state.lastScan || ""; Layout.fillWidth: true; wrapMode: Text.Wrap }
            Label {
                objectName: "watchNextScan"
                text: watcher.state.monitoring
                    ? i18n.strings.qt_next_scan.replace("{time}", watcher.state.nextScan || "") + " · " + (watcher.state.timezone || "")
                    : i18n.strings.qt_watch_next_when_started.replace("{time}", watcher.state.nextScan || "") + " · " + (watcher.state.timezone || "")
                Layout.fillWidth: true; wrapMode: Text.Wrap
            }
        }
        Label {
            visible: watcher.configured && watcher.state.baselinePending === true
            text: i18n.strings.qt_watch_baseline_pending
            Layout.fillWidth: true; wrapMode: Text.Wrap
        }
        RowLayout {
            Layout.fillWidth: true
            enabled: !controller.closing
            CheckBox {
                id: showConfig
                objectName: "watchShowConfig"
                visible: watcher.configured
                text: i18n.strings.qt_watch_edit_plan
            }
            Label {
                visible: watcher.configured
                text: watcher.state.schedule || ""
                Layout.fillWidth: true; wrapMode: Text.Wrap
            }
            Button {
                objectName: "watchCheckSavedButton"
                visible: watcher.configured && !pane.editing
                text: i18n.strings.st_check_now
                enabled: !watcher.busy && !watcher.state.stopping && (!watcher.state.running || watcher.state.monitoring)
                onClicked: watcher.runSaved("check")
            }
            Button {
                objectName: "watchStartSavedButton"
                visible: watcher.configured && !pane.editing && !watcher.state.running
                text: i18n.strings.st_start
                enabled: !watcher.busy
                onClicked: watcher.runSaved("monitor")
            }
        }
    }
    ScrollView {
        id: editScroll
        visible: pane.editing
        Layout.fillWidth: true
        Layout.fillHeight: true
        contentWidth: availableWidth
        contentHeight: editBody.implicitHeight
        clip: true
        ColumnLayout {
            id: editBody
            width: editScroll.availableWidth
            spacing: 8
            RowLayout {
                visible: pane.editing
                enabled: !controller.closing
                ComboBox { id: site; objectName: "watchSiteChoice"; model: watcher.siteNames; onActivated: watcher.setFilter(currentText, filter.text) }
                TextField { id: filter; placeholderText: i18n.strings.st_filter_categories; Layout.fillWidth: true; onTextChanged: categoryFilterDelay.restart() }
                Timer { id: categoryFilterDelay; interval: 120; onTriggered: watcher.setFilter(site.currentText, filter.text) }
                Button { text: i18n.strings.qt_select_visible; onClicked: watcher.selectVisible(true) }
                Button { text: i18n.strings.qt_deselect_visible; onClicked: watcher.selectVisible(false) }
            }
            RowLayout {
                visible: pane.editing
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
                visible: pane.editing
                Layout.fillWidth: true; Layout.preferredHeight: 136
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
            ColumnLayout {
                visible: pane.editing
                Layout.fillWidth: true
                spacing: 8
                RowLayout {
                    Layout.fillWidth: true; enabled: !watcher.busy && !controller.closing
                    Label { text: i18n.strings.save_location }
                    TextField { id: output; Layout.fillWidth: true }
                    Button { text: i18n.strings.browse_folder; onClicked: pane.chooseFolder(output) }
                    Label { text: i18n.strings.qt_watch_baseline_utc }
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
                    Label {
                        visible: !watcher.configured
                        text: i18n.strings.qt_watch_baseline_hint
                        Layout.fillWidth: true; wrapMode: Text.Wrap
                    }
                }
                RowLayout {
                    enabled: !watcher.busy && !controller.closing
                    ChoiceBox { id: scheduleMode; objectName: "watchScheduleMode"; model: ["interval", "daily"] }
                    SpinBox { id: interval; from: 1; to: 168; value: 24; visible: scheduleMode.currentText === "interval" }
                    Label { text: i18n.strings.qt_watch_hours; visible: scheduleMode.currentText === "interval" }
                    Label { text: i18n.strings.qt_local_time; visible: scheduleMode.currentText === "daily" }
                    TextField { id: dailyTime; objectName: "watchDailyTime"; text: "18:00"; Layout.preferredWidth: 80; visible: scheduleMode.currentText === "daily" }
                    ChoiceBox {
                        id: version; objectName: "watchVersionChoice"; Layout.preferredWidth: 180
                        model: ["chinese-subtitle", "uncensored", "standard", "english-subtitle", "reducing-mosaic", "all"]
                        labels: ({"chinese-subtitle": i18n.strings.st_pref_chinese, uncensored: i18n.strings.st_pref_uncensored,
                            standard: i18n.strings.st_pref_standard, "english-subtitle": i18n.strings.st_pref_english,
                            "reducing-mosaic": i18n.strings.st_pref_reducing_mosaic, all: i18n.strings.st_pref_all})
                    }
                    ChoiceBox { id: subtitle; Layout.preferredWidth: 180; model: ["none", "ja", "en", "zh", "all"] }
                }
                Label {
                    objectName: "watchRescanHint"
                    visible: !!watcher.config.version_preference && version.currentText !== watcher.config.version_preference
                    text: i18n.strings.qt_watch_rescan_hint
                    Layout.fillWidth: true; wrapMode: Text.Wrap
                }
                RowLayout {
                    visible: pane.independentQuality
                    enabled: !watcher.busy && !controller.closing
                    Label { text: i18n.strings.resolution_setting }
                    ChoiceBox { id: watchResolution; model: ["highest", "lowest", "1080", "720", "480", "360"] }
                }
                CheckBox { id: advanced; objectName: "watchSiteOverrides"; text: i18n.strings.st_site_settings_button }
                ColumnLayout {
                    Layout.fillWidth: true
                    visible: advanced.checked
                    Repeater {
                        id: siteOverrides; model: watcher.siteNames
                        delegate: RowLayout {
                            required property string modelData
                            Layout.fillWidth: true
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
        enabled: !watcher.busy && !controller.closing
        Button { objectName: "watchSaveButton"; visible: pane.editing; text: i18n.strings.qt_save_monitor; onClicked: watcher.apply(pane.values(), "save") }
        Button { visible: pane.editing; text: i18n.strings.st_start; enabled: watcher.selectedCount > 0 && !watcher.state.running; onClicked: watcher.apply(pane.values(), "monitor") }
        Button { visible: pane.editing; text: i18n.strings.st_check_now; enabled: watcher.selectedCount > 0 && !watcher.state.stopping && (!watcher.state.running || watcher.state.monitoring); onClicked: watcher.apply(pane.values(), "check") }
        Button { visible: watcher.state.running; text: i18n.strings.st_stop; enabled: !watcher.state.stopping; onClicked: watcher.stop() }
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
    Item { visible: !pane.editing && !showActivity.checked; Layout.fillHeight: true }
}

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

ApplicationWindow {
    id: root
    width: 1280; height: 820; minimumWidth: 980; minimumHeight: 640
    visible: true; title: applicationTitle
    font.family: i18n.fontFamily
    property bool mayClose: false
    property bool dark: settings.values.theme === "light" ? false : settings.values.theme === "system" ? systemColors.window.hslLightness < 0.5 : true
    readonly property bool startupReady: controller.ready && !settings.busy && !needsLanguageChoice && !controller.closing
    onStartupReadyChanged: watcher.setStartupReady(startupReady)
    property string workspaceMode: "all"
    property bool needsLanguageChoice: false
    readonly property string applicationTitle: workspaceMode === "watcher" ? i18n.strings.st_header : workspaceMode === "browser" ? i18n.strings.app_brand_1 : i18n.strings.qt_title
    readonly property int tabCount: workspaceMode === "watcher" ? 2 : workspaceMode === "browser" ? 3 : 4
    readonly property int browseTabIndex: 0
    readonly property int tasksTabIndex: 1
    readonly property int settingsTabIndex: 2
    readonly property int monitorTabIndex: 3
    property string downloadDestination: initialDestination
    FolderDialog {
        id: downloadFolder; objectName: "downloadDirectoryDialog"
        currentFolder: controller.folderUrl(root.downloadDestination)
        onAccepted: settings.saveDownloadDirectory(selectedFolder)
    }
    FileDialog {
        id: importDialog; objectName: "urlImportDialog"
        fileMode: FileDialog.OpenFiles
        nameFilters: ["TXT / CSV / JSON (*.txt *.csv *.json)", "All files (*)"]
        onAccepted: controller.importFiles(selectedFiles, root.downloadDestination)
    }
    FileDialog {
        id: subtitleDialog; objectName: "localSubtitleDialog"
        fileMode: FileDialog.OpenFiles
        title: i18n.strings.subtitle_local_files
        nameFilters: [i18n.strings.subtitle_local_video_filter + " (*.mp4 *.mkv *.ts *.mov *.m4v *.webm *.avi)", i18n.strings.subtitle_local_all_filter + " (*)"]
        onAccepted: controller.subtitleLocalFiles(selectedFiles)
    }
    Dialog {
        id: linkHelp; title: i18n.strings.qt_link_compat_toggle; anchors.centerIn: parent; width: Math.min(600, root.width - 40)
        standardButtons: Dialog.Ok
        contentItem: ColumnLayout {
            Label { text: i18n.strings.qt_link_help; wrapMode: Text.Wrap; Layout.fillWidth: true }
            Label { text: i18n.strings.qt_link_compat; wrapMode: Text.Wrap; Layout.fillWidth: true }
        }
    }
    FileDialog {
        id: exportDialog; objectName: "queueExportDialog"; fileMode: FileDialog.SaveFile
        nameFilters: ["JSON (*.json)", "CSV (*.csv)"]
        onAccepted: controller.exportQueue(selectedFile)
    }
    Dialog { id: completionDialog; anchors.centerIn: parent; width: Math.min(500, root.width - 40); title: root.applicationTitle; standardButtons: Dialog.Ok; contentItem: Label { id: completionText; wrapMode: Text.Wrap } }
    Dialog {
        id: cancelDialog; anchors.centerIn: parent; title: i18n.strings.qt_cancel_tasks
        width: Math.min(600, root.width - 40)
        standardButtons: Dialog.Yes | Dialog.No
        contentItem: Label { text: i18n.strings.cancel_all_confirm; wrapMode: Text.Wrap }
        onAccepted: controller.cancelAll()
    }
    SystemPalette { id: systemColors }
    palette.window: color
    palette.windowText: dark ? "#f0f2f8" : "#202430"
    palette.text: palette.windowText
    palette.buttonText: palette.windowText
    palette.button: dark ? "#303848" : "#e0e4ed"
    palette.base: dark ? "#252b39" : "white"
    palette.highlight: "#367fbe"
    palette.dark: dark ? "#303848" : "#495065"
    palette.placeholderText: "#8490a5"
    Connections {
        target: settings
        function onGroupSaved(group) { if (group === "destination") root.downloadDestination = settings.values.download_directory }
        function onSaved() {
            if (root.needsLanguageChoice && settings.values.lang) {
                root.needsLanguageChoice = false
                languageDialog.close()
            }
        }
        function onErrorOccurred(message) { errorText.text = message; errorDialog.open() }
    }
    color: dark ? "#151820" : "#eef0f5"
    onClosing: function(event) {
        if (!mayClose) {
            event.accepted = false
            if (!controller.closing) controller.requestClose()
        }
    }
    Connections {
        target: controller
        function onPreparingClose() { if (watchPane.item) watchPane.item.prepareClose() }
        function onErrorOccurred(message) { errorText.text = message; errorDialog.open() }
        function onCloseNeedsDecision(message) { closeText.text = message; closeDialog.open() }
        function onCloseReady() { root.mayClose = true; root.close() }
        function onInputConsumed(text) { if (urls.text === text) { urls.clear(); linkImport.checked = false } }
        function onLogsAppended(text) {
            const nearEnd = messageScroll.contentItem.contentY >= messageScroll.contentItem.contentHeight - messageScroll.height - 30
            messages.append(text)
            if (messages.length > 120000) messages.remove(0, messages.length - 90000)
            if (nearEnd) messageScroll.contentItem.contentY = Math.max(0, messageScroll.contentItem.contentHeight - messageScroll.height)
        }
        function onLogsCleared() { messages.clear() }
        function onBatchCompleted(message) { completionText.text = message; completionDialog.open(); controller.completionAlert() }
    }
    Connections {
        target: browser
        function onErrorOccurred(message) { errorText.text = message; errorDialog.open() }
    }
    Connections {
        target: watcher
        function onErrorOccurred(message) { errorText.text = message; errorDialog.open() }
    }
    Connections {
        target: updates
        function onErrorOccurred(message) { errorText.text = message; errorDialog.open() }
        function onPromptRequested() { if (!controller.closing && !root.needsLanguageChoice) updateDialog.open(); else root.updatePromptPending = true }
    }
    property bool updatePromptPending: false
    onNeedsLanguageChoiceChanged: if (!needsLanguageChoice && updatePromptPending && !controller.closing) { updatePromptPending = false; updateDialog.open() }
    Dialog {
        id: updateDialog; objectName: "updatePromptDialog"
        title: i18n.strings.update_prompt_title; anchors.centerIn: parent
        width: Math.min(620, root.width - 40); modal: true
        contentItem: ColumnLayout {
            Label { text: updates.status; Layout.fillWidth: true; wrapMode: Text.Wrap }
            ScrollView {
                Layout.fillWidth: true; Layout.preferredHeight: 180; clip: true
                TextArea { text: updates.notes; textFormat: TextEdit.PlainText; readOnly: true; wrapMode: TextEdit.Wrap }
            }
            RowLayout {
                Button { text: i18n.strings.update_prompt_later; onClicked: updateDialog.close() }
                Button { text: updates.canApply ? i18n.strings.update_now_btn : i18n.strings.qt_release_page; enabled: !controller.closing; onClicked: { updateDialog.close(); if (updates.canApply) updates.download(); else Qt.openUrlExternally(updates.releaseUrl) } }
            }
        }
    }
    Dialog {
        id: languageDialog; title: i18n.strings.lang_picker_title; anchors.centerIn: parent
        width: 360; modal: true; closePolicy: Popup.NoAutoClose
        contentItem: ColumnLayout {
            Repeater {
                model: [{code: "en", label: "English"}, {code: "zh", label: "繁體中文"},
                        {code: "zh-Hans", label: "简体中文"}, {code: "ja", label: "日本語"}, {code: "th", label: "ไทย"}]
                Button {
                    required property var modelData
                    text: modelData.label; Layout.fillWidth: true
                    enabled: controller.ready && !settings.busy && !controller.closing
                    onClicked: settings.save({lang: modelData.code})
                }
            }
        }
    }
    Component.onCompleted: { if (needsLanguageChoice) languageDialog.open(); watcher.setStartupReady(startupReady) }
    Dialog {
        id: errorDialog; objectName: "taskErrorDialog"; title: i18n.strings.qt_failed; anchors.centerIn: parent
        width: Math.min(600, root.width - 40); modal: true
        contentItem: Label { id: errorText; wrapMode: Text.Wrap; textFormat: Text.PlainText }
        footer: DialogButtonBox {
            Button { text: i18n.strings.qt_ok; DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole }
            onAccepted: errorDialog.accept()
        }
    }
    Dialog {
        id: closeDialog; objectName: "stopCloseDialog"; title: controller.closeIssue === "stopping" ? i18n.strings.qt_stopping_title : i18n.strings.qt_close_pending; anchors.centerIn: parent
        width: 580; modal: true; closePolicy: Popup.NoAutoClose
        contentItem: ColumnLayout {
            Label { id: closeText; objectName: "closeMessage"; Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText }
            Label { objectName: "closeHelp"; text: controller.closeIssue === "saving" ? i18n.strings.qt_close_help : i18n.strings.qt_stop_close_help; Layout.fillWidth: true; wrapMode: Text.Wrap }
            RowLayout {
                Button { objectName: "closeRetryButton"; text: i18n.strings.qt_close_retry; onClicked: { closeDialog.close(); controller.requestClose() } }
                Button { objectName: "closeExitButton"; text: i18n.strings.qt_close_exit; onClicked: { closeDialog.close(); controller.discardAndClose() } }
            }
        }
    }
    Dialog {
        id: clearDialog; title: i18n.strings.qt_clear; anchors.centerIn: parent
        width: Math.min(600, root.width - 40); modal: true
        contentItem: Label { text: i18n.strings.qt_clear_help; wrapMode: Text.Wrap }
        footer: DialogButtonBox {
            Button { text: i18n.strings.qt_yes; DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole }
            Button { text: i18n.strings.qt_no; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
            onAccepted: clearDialog.accept()
            onRejected: clearDialog.reject()
        }
        onAccepted: controller.clearAll()
    }
    ColumnLayout {
        anchors.fill: parent; anchors.margins: 16; spacing: 12
        RowLayout {
            Layout.fillWidth: true
            Label { text: root.applicationTitle; font.pixelSize: 22; color: root.dark ? "white" : "#202430"; Layout.fillWidth: true }
            ActionButton {
                objectName: "openDownloadDirectoryButton"
                visible: tabs.currentIndex === root.browseTabIndex || tabs.currentIndex === root.tasksTabIndex
                text: i18n.strings.qt_open_destination
                helpText: i18n.strings.qt_tip_open_directory + "\n" + root.downloadDestination
                enabled: controller.ready && !controller.closing
                onClicked: controller.openFolder(root.downloadDestination)
            }
            ThemeButton { dark: root.dark }
        }
        TabBar {
            id: tabs; objectName: "workspaceTabs"; Layout.fillWidth: true
            implicitWidth: 400
            currentIndex: root.workspaceMode === "watcher" ? root.monitorTabIndex : root.browseTabIndex
            Component.onCompleted: controller.setTaskViewActive(currentIndex === root.tasksTabIndex)
            onCurrentIndexChanged: controller.setTaskViewActive(currentIndex === root.tasksTabIndex)
            TabButton { objectName: "browseTabButton"; text: i18n.strings.tab_browse; visible: root.workspaceMode !== "watcher"; enabled: visible; width: visible ? tabs.width / root.tabCount : 0 }
            TabButton { objectName: "tasksTabButton"; text: i18n.strings.qt_tasks; visible: root.workspaceMode !== "watcher"; enabled: visible; width: visible ? tabs.width / root.tabCount : 0 }
            TabButton { objectName: "settingsTabButton"; text: i18n.strings.tab_settings; width: tabs.width / root.tabCount }
            TabButton { objectName: "monitorTabButton"; text: i18n.strings.qt_monitor; visible: root.workspaceMode !== "browser"; enabled: visible; width: visible ? tabs.width / root.tabCount : 0 }
        }
        Flow {
            visible: tabs.currentIndex === root.tasksTabIndex
            Layout.fillWidth: true
            Layout.minimumHeight: childrenRect.height
            Layout.preferredHeight: childrenRect.height
            spacing: 6
            enabled: controller.ready && !controller.closing
            ActionButton { id: linkImport; objectName: "linkImportToggle"; text: i18n.strings.qt_link_import; helpText: i18n.strings.qt_tip_link_import; checkable: true }
            ActionButton { objectName: "pauseAllButton"; text: i18n.strings.pause_all; helpText: i18n.strings.pause_all_help; enabled: !controller.control.paused; onClicked: controller.pauseAll() }
            ActionButton { objectName: "resumeAllButton"; text: i18n.strings.resume_all; helpText: i18n.strings.resume_all_help; enabled: controller.control.paused || controller.control.paused_tasks > 0 || controller.control.pausing_tasks > 0; onClicked: controller.resumeAll() }
            ActionButton { objectName: "cancelAllButton"; text: i18n.strings.qt_cancel_tasks; helpText: i18n.strings.qt_tip_cancel_all; onClicked: cancelDialog.open() }
            ActionButton { objectName: "downloadAllButton"; text: i18n.strings.qt_start_all; helpText: i18n.strings.qt_tip_start_all; onClicked: controller.downloadAll(root.downloadDestination, urls.text) }
            ActionButton { objectName: "clearAllButton"; text: i18n.strings.qt_clear_tasks; helpText: i18n.strings.qt_tip_clear_all; onClicked: clearDialog.open() }
            ActionButton { objectName: "saveQueueButton"; text: i18n.strings.qt_save_queue; helpText: i18n.strings.qt_tip_save_queue; onClicked: controller.save() }
        }
        RowLayout {
            visible: tabs.currentIndex === root.tasksTabIndex && linkImport.checked; Layout.fillWidth: true
            enabled: controller.ready && !controller.closing
            TextArea {
                id: urls; objectName: "urlInput"; visible: linkImport.checked
                placeholderText: i18n.strings.qt_link_placeholder; Layout.fillWidth: true
                Layout.preferredHeight: 48; wrapMode: TextEdit.Wrap; selectByMouse: true
                background: Rectangle { color: root.palette.base; border.color: root.palette.mid }
                onTextChanged: if (text.length > 0) linkImport.checked = true
                ToolTip.visible: hovered; ToolTip.text: i18n.strings.qt_link_help
            }
            ActionButton { objectName: "queueInputButton"; visible: linkImport.checked; text: i18n.strings.qt_link_queue; helpText: i18n.strings.qt_tip_queue_input; enabled: urls.text.trim().length > 0; onClicked: controller.queueUrls(urls.text, root.downloadDestination) }
            ActionButton { objectName: "downloadInputButton"; visible: linkImport.checked; text: i18n.strings.qt_link_start; helpText: i18n.strings.qt_tip_start_input; enabled: urls.text.trim().length > 0; onClicked: controller.enqueue(urls.text, root.downloadDestination) }
            ActionButton { objectName: "linkHelpButton"; visible: linkImport.checked; text: "?"; Accessible.name: i18n.strings.qt_link_compat_toggle; helpText: i18n.strings.qt_link_compat_toggle; onClicked: linkHelp.open() }
        }
        Flow {
            visible: tabs.currentIndex === root.tasksTabIndex
            Layout.fillWidth: true; Layout.minimumHeight: childrenRect.height; Layout.preferredHeight: childrenRect.height; spacing: 6
            enabled: controller.ready && !controller.closing
            ActionButton { objectName: "exportQueueButton"; text: i18n.strings.export_queue; helpText: i18n.strings.export_queue; onClicked: exportDialog.open() }
            ActionButton { objectName: "importUrlsButton"; text: i18n.strings.qt_import_files; helpText: i18n.strings.qt_tip_import_files; onClicked: importDialog.open() }
            ActionButton { objectName: "localSubtitleButton"; text: i18n.strings.subtitle_local_files; helpText: i18n.strings.qt_tip_local_subtitles; onClicked: subtitleDialog.open() }
            ActionButton { objectName: "selectTasksButton"; text: i18n.strings.select_all_btn; helpText: i18n.strings.qt_task_select_filtered; onClicked: controller.selectTasks(true) }
            ActionButton { objectName: "deselectTasksButton"; text: i18n.strings.qt_deselect_visible; helpText: i18n.strings.qt_deselect_visible; onClicked: controller.selectTasks(false) }
            ActionButton { objectName: "cancelSelectedButton"; text: i18n.strings.stop_selected; helpText: i18n.strings.stop_selected_help; enabled: controller.selectedCancellableCount > 0; onClicked: controller.cancelSelected() }
            ActionButton { objectName: "removeSelectedButton"; text: i18n.strings.qt_remove_selected; helpText: i18n.strings.qt_tip_remove_selected; enabled: controller.selectedCount > 0; onClicked: controller.removeSelected() }
            CheckBox {
                id: showMessages; objectName: "showMessages"; text: i18n.strings.qt_show_messages
                Accessible.description: i18n.strings.qt_tip_messages
                ToolTip.visible: hovered || (activeFocus && focusReason !== Qt.MouseFocusReason)
                ToolTip.delay: 500; ToolTip.text: i18n.strings.qt_tip_messages
            }
        }
        Label { visible: !controller.ready || controller.closing; text: controller.closing ? i18n.strings.qt_stopping : i18n.strings.qt_loading; color: "#8490a5" }
        Label {
            objectName: "globalPauseNotice"
            visible: root.workspaceMode !== "watcher" && (controller.control.paused || controller.control.pending_resumes > 0)
            text: controller.control.paused ? i18n.strings.queue_globally_paused : i18n.strings.pause_resume_pending_help
            color: root.dark ? "#e4b76f" : "#805400"
            wrapMode: Text.Wrap; Layout.fillWidth: true
        }
        Label {
            visible: tabs.currentIndex === root.tasksTabIndex && (controller.imports.running > 0 || controller.imports.stopping > 0 || controller.imports.paused > 0 || controller.imports.added > 0)
            text: controller.imports.paused > 0 ? i18n.strings.imports_paused.replace("{n}", controller.imports.paused) : controller.imports.running > 0 || controller.imports.stopping > 0 ? (controller.imports.running > 0 ? i18n.strings.crawling_url : "") + (controller.imports.stopping > 0 ? (controller.imports.running > 0 ? " · " : "") + i18n.strings.qt_import_stopping.replace("{n}", controller.imports.stopping) : "") : i18n.strings.crawl_added.replace("{n}", controller.imports.added)
            color: "#8490a5"
        }
        Label { visible: tabs.currentIndex === root.tasksTabIndex && controller.summary.length > 0; text: controller.summary; wrapMode: Text.Wrap; Layout.fillWidth: true }
        RowLayout {
            visible: tabs.currentIndex === root.tasksTabIndex
            Layout.fillWidth: true
            Repeater {
                model: ["pending", "done", "all"]
                ActionButton {
                    id: groupButton
                    required property string modelData
                    objectName: "taskGroup-" + modelData
                    text: i18n.strings["qt_task_group_" + modelData]
                          + " (" + controller.taskGroupCounts[modelData] + ")"
                    highlighted: controller.taskGroup === modelData
                    palette.brightText: root.palette.buttonText
                    Accessible.selected: highlighted
                    background: Rectangle {
                        implicitWidth: 100; implicitHeight: 40; radius: 4
                        color: groupButton.highlighted ? (root.dark ? "#284966" : "#d4e9fc")
                              : groupButton.hovered ? groupButton.palette.mid : groupButton.palette.button
                        border.color: groupButton.highlighted || groupButton.visualFocus
                                      ? groupButton.palette.highlight : "transparent"
                    }
                    onClicked: {
                        if (controller.taskGroup === modelData) return
                        taskFilter.currentIndex = 0
                        controller.setTaskGroup(modelData)
                        taskList.positionViewAtBeginning()
                    }
                }
            }
            Item { Layout.fillWidth: true; Layout.minimumWidth: 0 }
            TextField {
                id: taskSearch
                objectName: "taskSearchInput"
                Layout.preferredWidth: 240
                Layout.minimumWidth: 130
                text: controller.taskSearch
                placeholderText: i18n.strings.qt_task_search
                Accessible.name: placeholderText
                onTextEdited: {
                    controller.setTaskSearch(text)
                    taskList.positionViewAtBeginning()
                }
                Keys.onEscapePressed: controller.setTaskSearch("")
            }
            ActionButton {
                text: "×"
                Layout.preferredWidth: 40
                helpText: i18n.strings.qt_clear_search
                Accessible.name: helpText
                enabled: taskSearch.text.length > 0
                onClicked: controller.setTaskSearch("")
            }
            ComboBox {
                id: taskFilter
                objectName: "taskFilterChoice"
                model: ["all", "active", "queued", "failed", "paused"]
                visible: controller.taskGroup !== "done"
                Accessible.name: i18n.strings.qt_task_status_all
                displayText: currentText === "all" ? i18n.strings.qt_task_status_all
                                                   : i18n.strings["queue_filter_" + currentText]
                delegate: ItemDelegate {
                    required property string modelData
                    text: modelData === "all" ? i18n.strings.qt_task_status_all
                                               : i18n.strings["queue_filter_" + modelData]
                    width: ListView.view.width
                }
                onActivated: {
                    controller.setFilter(currentText)
                    taskList.positionViewAtBeginning()
                }
            }
        }
        ListView {
            id: taskList; objectName: "taskList"
            readonly property real transferColumnWidth: width < 1100 ? 204 : 240
            readonly property real stateColumnWidth: width < 1100 ? 112 : 140
            readonly property real actionButtonWidth: 84
            visible: tabs.currentIndex === root.tasksTabIndex
            Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumHeight: 0
            clip: true; model: tasks; reuseItems: true; spacing: 6; cacheBuffer: 180
            Label {
                anchors.centerIn: parent
                visible: taskList.count === 0 && controller.ready
                text: taskSearch.text ? i18n.strings.qt_task_search_empty
                                      : i18n.strings.qt_task_group_empty
                color: palette.placeholderText
            }
            ScrollBar.vertical: ScrollBar {}
            delegate: Rectangle {
                id: taskRow
                required property string url
                required property string name
                required property var model
                required property int progress
                required property string speed
                required property string error
                required property string action
                required property bool selected
                width: taskList.width - 16; height: 94; radius: 8
                color: root.dark ? "#252b39" : "white"
                RowLayout {
                    anchors.fill: parent; anchors.margins: 8; spacing: 8
                    CheckBox { Layout.minimumWidth: 40; Layout.preferredWidth: 40; Layout.maximumWidth: 40; checked: selected; enabled: !controller.closing; Accessible.name: i18n.strings.qt_tip_select_row; Accessible.description: name; ToolTip.visible: hovered; ToolTip.delay: 500; ToolTip.text: i18n.strings.qt_tip_select_row; onClicked: controller.selectTask(url, checked) }
                    Image { visible: model.thumbnail.length > 0; source: visible ? browser.thumbnailSource(model.site, model.thumbnail) : ""; asynchronous: true; fillMode: Image.PreserveAspectFit; Layout.preferredWidth: visible ? 56 : 0; Layout.preferredHeight: 50 }
                    ColumnLayout {
                        Layout.fillWidth: true; Layout.minimumWidth: 0
                        Label { text: name; textFormat: Text.PlainText; color: root.dark ? "white" : "#202430"; elide: Text.ElideRight; Layout.fillWidth: true; Layout.minimumWidth: 0 }
                        Label {
                            text: error || model.site + " · " + url
                            textFormat: Text.PlainText; color: error ? "#ed916c" : "#8490a5"
                            elide: Text.ElideRight; Layout.fillWidth: true; Layout.minimumWidth: 0
                            HoverHandler { id: detailHover }
                            ToolTip.visible: detailHover.hovered; ToolTip.text: text
                            TapHandler { onTapped: controller.copyDetails(taskRow.url) }
                        }
                        Label {
                            id: sourceLabel
                            objectName: "taskSourceLabel"
                            readonly property string sourceType: model.source_kind !== "direct" ? ""
                                : model.source_fallback ? i18n.strings.direct_source_fallback : i18n.strings.direct_source
                            readonly property string preferredQuality: i18n.options[model.resolution]
                                || (model.resolution ? model.resolution + "p" : "")
                            readonly property string preference: preferredQuality
                                ? i18n.strings.qt_quality_preference.replace("{quality}", preferredQuality) : ""
                            readonly property string sourceQuality: model.source_height > 0
                                ? i18n.strings.qt_quality_source.replace("{quality}", model.source_height + "p")
                                : i18n.strings.qt_quality_unlabelled
                            readonly property string outputQuality: model.video_width > 0 && model.video_height > 0
                                ? i18n.strings.qt_quality_output.replace("{size}", model.video_width + "×" + model.video_height)
                                : model.file_bytes >= 0 ? i18n.strings.qt_quality_output_unknown : ""
                            readonly property string resumeDetail: model.resume_hint.length
                                ? i18n.strings["direct_resume_" + model.resume_hint] : ""
                            readonly property string details: [
                                sourceType, preference, sourceQuality, outputQuality, resumeDetail
                            ].filter(part => part.length > 0).join("\n")
                            text: [sourceType, model.video_height > 0 ? outputQuality
                                   : (model.source_height > 0 || sourceType) ? sourceQuality : preference,
                                   resumeDetail].filter(part => part.length > 0).join(" · ")
                            opacity: text.length ? 1 : 0
                            textFormat: Text.PlainText; color: palette.placeholderText
                            elide: Text.ElideRight; Layout.fillWidth: true; Layout.minimumWidth: 0
                            Layout.preferredHeight: qualityMetrics.height
                            FontMetrics { id: qualityMetrics; font: sourceLabel.font }
                            HoverHandler { id: sourceHover }
                            ToolTip {
                                id: sourceTip; objectName: "taskSourceTooltip"
                                visible: sourceHover.hovered && sourceLabel.text.length > 0; delay: 500
                                text: sourceLabel.details
                                width: Math.min(480, implicitWidth, root.width - 32)
                                contentItem: Label { text: sourceTip.text; font: sourceTip.font; color: sourceTip.palette.toolTipText; wrapMode: Text.Wrap; textFormat: Text.PlainText }
                            }
                            Accessible.name: details
                            TapHandler { onTapped: controller.copyDetails(taskRow.url) }
                        }
                    }
                    Label {
                        objectName: "taskStatusLabel"
                        Layout.fillWidth: false
                        Layout.minimumWidth: taskList.stateColumnWidth; Layout.preferredWidth: taskList.stateColumnWidth; Layout.maximumWidth: taskList.stateColumnWidth
                        text: model.resume_requested && model.state === "暫停中" ? i18n.strings.pause_resume_pending : i18n.states[model.state] || model.state; textFormat: Text.PlainText; color: "#4da6ff"
                        wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
                        HoverHandler { id: statusHover }
                        ToolTip.visible: statusHover.hovered; ToolTip.delay: 500; ToolTip.text: model.resume_requested ? i18n.strings.pause_resume_pending_help : i18n.stoppingStates.indexOf(model.state) >= 0 ? i18n.strings.qt_tip_stopping : text
                    }
                    TaskTransfer { row: model; columnWidth: taskList.transferColumnWidth }
                    GridLayout {
                        columns: 2
                        columnSpacing: 6; rowSpacing: 4
                        uniformCellWidths: true
                        uniformCellHeights: true
                        Layout.minimumWidth: taskList.actionButtonWidth * 2 + columnSpacing
                        Layout.preferredWidth: Layout.minimumWidth
                        Layout.maximumWidth: Layout.minimumWidth
                        Layout.minimumHeight: 76
                        Layout.preferredHeight: 76
                        Layout.maximumHeight: 76
                        Item {
                            Layout.columnSpan: 2
                            Layout.fillWidth: true; Layout.fillHeight: true
                            ActionButton {
                                width: taskList.actionButtonWidth; height: parent.height
                                objectName: "retryTaskButton-" + taskRow.url
                                text: taskRow.action === "pause" ? i18n.strings.pause_short
                                      : taskRow.action === "resume" ? i18n.strings.resume_short
                                      : taskRow.action === "requeue" ? i18n.strings.requeue_short : i18n.strings.retry_short
                                helpText: taskRow.action === "pause" || taskRow.action === "resume" ? text
                                          : taskRow.action === "requeue" ? i18n.strings.qt_tip_requeue
                                          : taskRow.model.local ? i18n.strings.qt_tip_retry_subtitles : i18n.strings.qt_tip_retry
                                visible: taskRow.action !== ""; enabled: !controller.closing
                                onClicked: controller.retry(taskRow.url)
                            }
                        }
                        ActionButton {
                            Layout.fillWidth: true; Layout.fillHeight: true
                            objectName: "cancelTaskButton-" + taskRow.url
                            text: i18n.strings.stop_task_short; helpText: i18n.strings.stop_task_help
                            enabled: !!taskRow.model.can_cancel && !controller.closing
                            onClicked: controller.cancel(taskRow.url)
                        }
                        ActionButton {
                            Layout.fillWidth: true; Layout.fillHeight: true
                            objectName: "removeTaskButton-" + taskRow.url
                            text: i18n.strings.qt_remove; helpText: i18n.strings.qt_tip_remove_task
                            enabled: !controller.closing
                            onClicked: controller.remove(taskRow.url)
                        }
                    }
                }
            }
        }
        RowLayout {
            visible: tabs.currentIndex === root.tasksTabIndex && showMessages.checked
            Label { text: i18n.strings.qt_show_messages; Layout.fillWidth: true }
            ActionButton { objectName: "clearMessagesButton"; text: i18n.strings.qt_clear_messages; helpText: i18n.strings.qt_tip_clear_messages; onClicked: controller.clearLogs() }
        }
        ScrollView {
            id: messageScroll; visible: tabs.currentIndex === root.tasksTabIndex && showMessages.checked
            Layout.fillWidth: true; Layout.preferredHeight: 100; clip: true
            TextArea { id: messages; objectName: "downloadMessages"; textFormat: TextEdit.PlainText; readOnly: true; wrapMode: TextEdit.Wrap }
        }
        BrowsePane {
            visible: tabs.currentIndex === root.browseTabIndex
            Layout.fillWidth: true; Layout.fillHeight: true
            dark: root.dark; destination: root.downloadDestination; enabled: !controller.closing
            onTasksRequested: function(url) {
                taskFilter.currentIndex = 0
                controller.setFilter("all")
                controller.setTaskGroup(url ? "all" : "pending")
                controller.setTaskSearch(url)
                tabs.currentIndex = root.tasksTabIndex
                taskList.positionViewAtBeginning()
            }
        }
        SettingsPane { destination: root.downloadDestination; onChooseDirectoryRequested: downloadFolder.open(); visible: tabs.currentIndex === root.settingsTabIndex; Layout.fillWidth: true; Layout.fillHeight: true; watcherOnly: root.workspaceMode === "watcher"; onClearQueueRequested: clearDialog.open() }
        Loader {
            id: watchPane
            active: root.workspaceMode !== "browser"; visible: tabs.currentIndex === root.monitorTabIndex
            Layout.fillWidth: true; Layout.fillHeight: true
            sourceComponent: Component { WatcherPane { independentQuality: root.workspaceMode === "watcher" } }
        }
    }
}

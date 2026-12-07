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
    onStartupReadyChanged: {
        watcher.setStartupReady(startupReady)
        if (startupReady && hasSubscriber) subscriptionUi.startup(downloadDestination, checkSubscriptionsOnStartup)
    }
    property string workspaceMode: "all"
    property bool checkSubscriptionsOnStartup: false
    readonly property var subscriptionUi: typeof subscriber === "undefined" ? null : subscriber
    readonly property bool hasSubscriber: root.subscriptionUi !== null && root.subscriptionUi.enabled
    property bool needsLanguageChoice: false
    readonly property string applicationTitle: workspaceMode === "watcher" ? i18n.strings.st_header : workspaceMode === "browser" ? i18n.strings.app_brand_1 : i18n.strings.qt_title
    readonly property int tabCount: (workspaceMode === "watcher" ? 2 : workspaceMode === "browser" ? 3 : 4) + (hasSubscriber ? 1 : 0)
    readonly property int browseTabIndex: 0
    readonly property int tasksTabIndex: 1
    readonly property int subscriptionTabIndex: 2
    readonly property int settingsTabIndex: hasSubscriber ? 3 : 2
    readonly property int monitorTabIndex: hasSubscriber ? 4 : 3
    property string downloadDestination: initialDestination
    property Item addReturnFocus: null
    property int addReturnTab: -1
    readonly property bool desktopShortcutsEnabled: root.startupReady && root.workspaceMode !== "watcher"
                                                     && !root.shortcutBlocked()
    function shortcutBlocked() {
        for (let item = root.activeFocusItem; item; item = item.parent) {
            if (item.inputMethodComposing || item === Overlay.overlay) return true
        }
        return false
    }
    function focusAdd() {
        if (root.activeFocusItem !== urls) {
            addReturnFocus = root.activeFocusItem
            addReturnTab = tabs.currentIndex
        }
        if (tabs.currentIndex === root.monitorTabIndex) tabs.currentIndex = root.browseTabIndex
        linkImport.checked = true
        urls.forceActiveFocus(Qt.ShortcutFocusReason)
    }
    function returnFromAdd() {
        linkImport.checked = false
        if (addReturnTab >= 0) tabs.currentIndex = addReturnTab
        const target = addReturnFocus
        addReturnFocus = null
        addReturnTab = -1
        if (target && target.visible && target.enabled) target.forceActiveFocus(Qt.ShortcutFocusReason)
        else linkImport.forceActiveFocus(Qt.ShortcutFocusReason)
    }
    Shortcut {
        sequence: "Ctrl+L"
        enabled: root.desktopShortcutsEnabled
        onActivated: root.focusAdd()
    }
    Shortcut {
        sequence: "Ctrl+F"
        enabled: root.desktopShortcutsEnabled
                 && ([root.browseTabIndex, root.tasksTabIndex].includes(tabs.currentIndex)
                     || (subscriptionPane.visible && subscriptionPane.item && subscriptionPane.item.showingAuthors))
        onActivated: {
            if (tabs.currentIndex === root.tasksTabIndex) taskSearch.forceActiveFocus(Qt.ShortcutFocusReason)
            else if (subscriptionPane.visible) subscriptionPane.item.focusSearch()
            else browsePane.focusSearch()
        }
    }
    function openDownloads() {
        controller.setTaskBatch([])
        taskFilter.currentIndex = 0
        controller.setFilter("all")
        controller.setTaskGroup("all")
        controller.setTaskSearch("")
        if (subscriptionOnly.checked) subscriptionOnly.checked = false
        tabs.currentIndex = root.tasksTabIndex
        taskList.positionViewAtBeginning()
    }
    function locateTask(url) {
        const ids = url ? controller.taskIdsForUrls([url]) : controller.batchJobIds
        if (ids.length || url) taskLocation.showJobs(ids)
        else openDownloads()
    }
    function locateSubscriptionBatch(urls) {
        taskLocation.showJobs(controller.taskIdsForUrls(urls))
    }
    function locateSubscriptionTasks() {
        openDownloads()
        subscriptionOnly.checked = true
        controller.setTaskGroup("all")
    }
    function showMonitor() { tabs.currentIndex = root.monitorTabIndex }
    Dialog {
        id: watcherLaunchError
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(480, parent.width - 32)
        height: 210
        modal: true
        title: i18n.strings.qt_track_category
        standardButtons: Dialog.Ok
        contentItem: Label { text: i18n.strings.qt_track_watcher_missing; wrapMode: Text.Wrap }
    }
    function updateSubmittedDraft(snapshot, remaining) {
        if (urls.text === snapshot) {
            urls.text = remaining
            if (!remaining) linkImport.checked = false
        } else if (urls.text.startsWith(snapshot) && /\s/.test(urls.text.charAt(snapshot.length))) {
            urls.text = remaining + urls.text.slice(snapshot.length)
        }
    }
    Dialog {
        id: taskLocation
        objectName: "taskLocationDialog"
        title: i18n.strings.qt_located_tasks
        anchors.centerIn: parent
        modal: true
        width: Math.min(760, root.width - 40)
        height: Math.min(430, root.height - 40)
        property var rows: []
        property var jobIds: []
        property Item returnFocus: null
        function refreshJobs() {
            const latest = controller.taskDetails(jobIds)
            if (JSON.stringify(latest) !== JSON.stringify(rows)) rows = latest
        }
        function showJobs(ids) {
            if (!visible) returnFocus = root.activeFocusItem
            jobIds = ids
            refreshJobs()
            open()
        }
        Timer { interval: 800; repeat: true; running: taskLocation.visible; onTriggered: taskLocation.refreshJobs() }
        FileDialog {
            id: locateProductFile
            title: i18n.strings.qt_product_locate
            fileMode: FileDialog.OpenFile
            nameFilters: ["Video (*.mp4 *.mkv *.ts *.mov *.m4v *.webm *.avi)"]
            property string jobId: ""
            onAccepted: {
                if (controller.locateProduct(jobId, selectedFile)) taskLocation.refreshJobs()
            }
        }
        onClosed: {
            const target = returnFocus
            returnFocus = null
            if (target && target.visible && target.enabled) target.forceActiveFocus(Qt.OtherFocusReason)
        }
        contentItem: ListView {
            model: taskLocation.rows
            clip: true
            spacing: 10
            ScrollBar.vertical: ScrollBar {}
            Label {
                anchors.centerIn: parent
                visible: !taskLocation.rows.length
                text: i18n.strings.qt_located_tasks_missing
            }
            delegate: Column {
                id: productDetails
                required property var modelData
                width: ListView.view.width - 18
                Label { width: parent.width; textFormat: Text.PlainText; text: parent.modelData.name; font.bold: true; wrapMode: Text.Wrap }
                Label { width: parent.width; textFormat: Text.PlainText; text: parent.modelData.url; wrapMode: Text.WrapAnywhere }
                Label {
                    width: parent.width
                    textFormat: Text.PlainText
                    text: productDetails.modelData.subtitlePending ? i18n.strings.qt_product_video_ready
                          : i18n.states[productDetails.modelData.state] || productDetails.modelData.state
                }
                Label {
                    width: parent.width
                    textFormat: Text.PlainText
                    text: productDetails.modelData.error
                    visible: !!text
                    wrapMode: Text.Wrap
                }
                Label {
                    width: parent.width
                    visible: !productDetails.modelData.hasVideo || !productDetails.modelData.file
                    textFormat: Text.PlainText
                    text: productDetails.modelData.destination
                    wrapMode: Text.WrapAnywhere
                }
                Label {
                    width: parent.width
                    visible: productDetails.modelData.hasVideo
                    textFormat: Text.PlainText
                    text: productDetails.modelData.file || (productDetails.modelData.checkingFile
                          ? i18n.strings.qt_product_checking_file : i18n.strings.qt_product_file_missing)
                    wrapMode: Text.WrapAnywhere
                }
                Flow {
                    width: parent.width
                    spacing: 6
                    visible: productDetails.modelData.hasVideo
                    Button {
                        objectName: "openProductButton-" + productDetails.modelData.jobId
                        visible: !!productDetails.modelData.file
                        text: i18n.strings.qt_product_open
                        onClicked: controller.openProduct(productDetails.modelData.jobId, false)
                    }
                    Button {
                        visible: !!productDetails.modelData.file
                        text: i18n.strings.qt_product_folder
                        onClicked: controller.openProduct(productDetails.modelData.jobId, true)
                    }
                    Button {
                        text: i18n.strings.qt_product_locate
                        onClicked: {
                            locateProductFile.jobId = productDetails.modelData.jobId
                            locateProductFile.currentFolder = controller.folderUrl(productDetails.modelData.destination)
                            locateProductFile.open()
                        }
                    }
                    Button {
                        objectName: "continueProductSubtitles-" + productDetails.modelData.jobId
                        visible: productDetails.modelData.subtitlePending
                        enabled: !!productDetails.modelData.file && !controller.closing
                        text: i18n.strings.qt_product_subtitle_continue
                        onClicked: controller.continueProductSubtitles(productDetails.modelData.jobId)
                    }
                }
            }
        }
        footer: DialogButtonBox {
            Button {
                objectName: "openAllDownloadsButton"
                text: i18n.strings.qt_open_all_downloads
                onClicked: {
                    taskLocation.returnFocus = null
                    taskLocation.close()
                    draftReceipt.close()
                    root.openDownloads()
                }
            }
            Button { objectName: "returnFromTaskLocationButton"; text: i18n.strings.qt_return_to_view; onClicked: taskLocation.close() }
        }
    }
    Dialog {
        id: draftReceipt
        objectName: "draftReceiptDialog"
        title: i18n.strings.qt_draft_receipt
        anchors.centerIn: parent
        modal: true
        width: Math.min(800, root.width - 40)
        height: Math.min(480, root.height - 40)
        readonly property var ids: controller.draftReceipt.map(row => row.jobId).filter(id => id.length)
        contentItem: ListView {
            model: controller.draftReceipt
            clip: true
            spacing: 8
            ScrollBar.vertical: ScrollBar {}
            delegate: RowLayout {
                id: receiptRow
                required property var modelData
                width: ListView.view.width - 16
                ColumnLayout {
                    Layout.fillWidth: true
                    Label {
                        Layout.fillWidth: true
                        textFormat: Text.PlainText; wrapMode: Text.WrapAnywhere
                        text: receiptRow.modelData.input
                    }
                    Label {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        text: i18n.strings["qt_draft_" + receiptRow.modelData.status]
                            || i18n.strings["sub_" + receiptRow.modelData.status]
                            || i18n.strings.qt_draft_not_submitted
                    }
                }
                Button {
                    text: i18n.strings.qt_view_tasks
                    visible: receiptRow.modelData.jobId.length > 0
                    onClicked: taskLocation.showJobs([receiptRow.modelData.jobId])
                }
            }
        }
        footer: DialogButtonBox {
            Button {
                objectName: "viewDraftReceiptJobsButton"
                text: i18n.strings.qt_located_tasks
                enabled: draftReceipt.ids.length > 0
                onClicked: taskLocation.showJobs(draftReceipt.ids)
            }
            Button { text: i18n.strings.qt_return_to_view; onClicked: draftReceipt.close() }
        }
    }
    Loader {
        id: creatorReview
        active: root.hasSubscriber
        sourceComponent: Component {
            CreatorReview {
                subscription: root.subscriptionUi
                taskController: controller
                destination: root.downloadDestination
                dialogParent: root.contentItem
            }
        }
    }
    Dialog {
        id: creatorConfirmation
        objectName: "creatorConfirmation"
        property string token: ""
        property string url: ""
        title: i18n.strings.sub_identify
        anchors.centerIn: parent
        width: Math.min(620, root.width - 40)
        modal: true
        standardButtons: Dialog.Yes | Dialog.No
        onAccepted: if (root.hasSubscriber) root.subscriptionUi.confirm(token, true)
        onRejected: if (root.hasSubscriber) root.subscriptionUi.confirm(token, false)
        contentItem: Label {
            text: i18n.strings.sub_confirm_creator + "\n" + creatorConfirmation.url
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
        }
    }
    Connections {
        target: root.subscriptionUi
        function onCreatorPrompt(token, url) {
            creatorConfirmation.token = token
            creatorConfirmation.url = url
            creatorConfirmation.open()
        }
        function onBatchTasksRequested(urls) { root.locateSubscriptionBatch(urls) }
        function onBrowseCreatorEdited(result) { browsePane.finishCreatorEdit(result) }
    }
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
    FileDialog {
        id: addFilePicker
        objectName: "addFilePicker"
        title: i18n.strings.qt_choose_add_files
        fileMode: FileDialog.OpenFiles
        nameFilters: [i18n.strings.qt_add_supported_files + " (*.txt *.csv *.json *.mp4 *.mkv *.ts *.mov *.m4v *.webm *.avi)", i18n.strings.subtitle_local_all_filter + " (*)"]
        onAccepted: addedFiles.review(selectedFiles)
    }
    Dialog {
        id: addedFiles
        objectName: "addFilePreview"
        title: i18n.strings.qt_choose_add_files
        anchors.centerIn: parent
        modal: true
        width: Math.min(650, root.width - 40)
        height: Math.min(390, root.height - 40)
        property var files: []
        readonly property var lists: files.filter(file => file.kind === "list").map(file => file.url)
        readonly property var videos: files.filter(file => file.kind === "video").map(file => file.url)
        function review(urls) {
            const found = controller.inspectLocalFiles(urls)
            if (!found.length) return
            files = found
            open()
        }
        contentItem: ListView {
            model: addedFiles.files
            clip: true
            ScrollBar.vertical: ScrollBar {}
            delegate: Label {
                required property var modelData
                width: ListView.view.width - 12
                padding: 6
                elide: Text.ElideMiddle
                textFormat: Text.PlainText
                text: i18n.strings["qt_add_file_" + modelData.kind] + " · " + modelData.path
                ToolTip.text: modelData.path
                ToolTip.visible: hovered
                property bool hovered: fileHover.hovered
                HoverHandler { id: fileHover }
            }
        }
        footer: DialogButtonBox {
            Button {
                objectName: "confirmAddFiles"
                text: i18n.strings.qt_add_preview_confirm
                enabled: addedFiles.lists.length + addedFiles.videos.length > 0
                DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole
            }
            Button { text: i18n.strings.selection_preview_cancel; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
        }
        onAccepted: {
            if (lists.length) controller.importFiles(lists, root.downloadDestination)
            if (videos.length) controller.subtitleLocalFiles(videos)
        }
    }
    DropArea {
        objectName: "addDropTarget"
        anchors.fill: parent
        enabled: root.workspaceMode !== "watcher" && controller.ready && !controller.closing
        onDropped: function(drop) {
            if (drop.hasUrls && drop.urls.some(url => String(url).startsWith("file:"))) {
                addedFiles.review(drop.urls)
                drop.acceptProposedAction()
            } else if (drop.hasText && /https?:\/\//i.test(drop.text)) {
                const prefix = urls.text.trim().length ? urls.text + "\n" : ""
                urls.text = prefix + drop.text.trim()
                linkImport.checked = true
                urls.forceActiveFocus()
                drop.acceptProposedAction()
            }
        }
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
    CompletionToast {
        id: completionToast
        sourceWindow: root
        dark: root.dark
        notificationsEnabled: root.workspaceMode !== "watcher" && !controller.closing && settings.values.notify_on_complete !== false
        notificationStyle: settings.values.completion_notification_style || "strip"
        onTasksRequested: function(ids) {
            if (!ids.length) return
            if (root.visibility === Window.Minimized) root.showNormal()
            root.raise()
            root.requestActivate()
            taskLocation.showJobs(ids)
        }
    }
    Dialog {
        id: cancelDialog; anchors.centerIn: parent; title: i18n.strings.qt_cancel_queue_work
        modal: true
        width: Math.min(600, root.width - 40)
        standardButtons: Dialog.Yes | Dialog.No
        contentItem: Label { text: i18n.strings.qt_cancel_queue_confirm; wrapMode: Text.Wrap }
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
        function onInputConsumed(text) { root.updateSubmittedDraft(text, "") }
        function onInputPartiallyConsumed(text, remaining) { root.updateSubmittedDraft(text, remaining) }
        function onLogsAppended(text) {
            const nearEnd = messageScroll.contentItem.contentY >= messageScroll.contentItem.contentHeight - messageScroll.height - 30
            messages.append(text)
            if (messages.length > 120000) messages.remove(0, messages.length - 90000)
            if (nearEnd) messageScroll.contentItem.contentY = Math.max(0, messageScroll.contentItem.contentHeight - messageScroll.height)
        }
        function onLogsCleared() { messages.clear() }
        function onCompletionJobs(ids) { completionToast.present(ids.length, false, ids) }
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
        id: combinedDownload
        objectName: "combinedDownloadDialog"
        title: i18n.strings.qt_combine_download_help
        anchors.centerIn: parent
        modal: true
        width: Math.min(620, root.width - 32)
        property string draft: ""
        property var preview: ({ links: [], jobs: [], jobIds: [] })
        onAccepted: controller.submitLinksAndDownload(root.downloadDestination, draft, preview.jobIds)
        contentItem: ColumnLayout {
            Label {
                text: i18n.strings.qt_combine_links.replace("{n}", combinedDownload.preview.links.length)
                Layout.fillWidth: true; wrapMode: Text.Wrap
            }
            ScrollView {
                Layout.fillWidth: true
                Layout.preferredHeight: 92
                contentWidth: availableWidth
                TextArea {
                    objectName: "combinedDownloadLinks"
                    readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap
                    text: combinedDownload.preview.links.join("\n")
                    Accessible.name: i18n.strings.qt_combine_links.replace("{n}", combinedDownload.preview.links.length)
                }
            }
            Label {
                text: i18n.strings.qt_combine_jobs.replace("{n}", combinedDownload.preview.jobs.length)
                Layout.fillWidth: true; wrapMode: Text.Wrap
            }
            ScrollView {
                Layout.fillWidth: true
                Layout.preferredHeight: 92
                visible: combinedDownload.preview.jobs.length > 0
                contentWidth: availableWidth
                TextArea {
                    objectName: "combinedDownloadJobs"
                    readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap
                    text: combinedDownload.preview.jobs.join("\n")
                    Accessible.name: i18n.strings.qt_combine_jobs.replace("{n}", combinedDownload.preview.jobs.length)
                }
            }
            Label {
                visible: controller.control.paused
                text: i18n.strings.qt_queue_links_for_resume_help
                Layout.fillWidth: true; wrapMode: Text.Wrap
            }
        }
        footer: DialogButtonBox {
            Button {
                objectName: "confirmCombinedDownload"
                text: i18n.strings[controller.control.paused ? "qt_combine_queue" : "qt_confirm_combined_download"]
                DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole
            }
            Button { text: i18n.strings.selection_preview_cancel; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
        }
    }
    Dialog {
        id: removeRecordsDialog
        objectName: "removeRecordsDialog"
        title: i18n.strings.qt_remove_records
        anchors.centerIn: parent
        width: Math.min(560, root.width - 32)
        modal: true
        property var scope: ({jobIds: [], stopping: 0})
        function review(url, single) {
            const result = controller.removalPreview(url)
            if (!result.jobIds.length) return
            if (single && result.undoable) {
                controller.removeRecords(result.jobIds, true)
                return
            }
            scope = result
            open()
        }
        contentItem: Label {
            text: i18n.strings.qt_remove_records_confirm.replace("{n}", removeRecordsDialog.scope.jobIds.length)
                .replace("{stopping}", removeRecordsDialog.scope.stopping)
            wrapMode: Text.Wrap
        }
        footer: DialogButtonBox {
            Button {
                objectName: "confirmRemoveRecords"
                text: i18n.strings.qt_remove_records
                DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole
            }
            Button { text: i18n.strings.selection_preview_cancel; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
        }
        onAccepted: controller.removeRecords(scope.jobIds, false)
    }
    Dialog {
        id: clearDialog; title: i18n.strings.qt_clear_tasks; anchors.centerIn: parent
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
    property bool showQueueMessages: false
    ColumnLayout {
        anchors.fill: parent; anchors.margins: 16; spacing: 12
        RowLayout {
            Layout.fillWidth: true
            Label { text: root.applicationTitle; font.pixelSize: 22; color: root.dark ? "white" : "#202430"; Layout.fillWidth: true }
            ActionButton {
                id: linkImport
                objectName: "linkImportToggle"
                visible: root.workspaceMode !== "watcher"
                enabled: controller.ready && !controller.closing
                text: i18n.strings.qt_add_workspace
                helpText: i18n.strings.qt_add_workspace_help + " · Ctrl+L"
                checkable: true
                onClicked: {
                    if (checked) root.focusAdd()
                    else root.returnFromAdd()
                }
            }
            ActionButton {
                objectName: "openDownloadDirectoryButton"
                visible: tabs.currentIndex === root.browseTabIndex || tabs.currentIndex === root.tasksTabIndex
                text: i18n.strings.qt_open_destination
                helpText: i18n.strings.qt_tip_open_directory + "\n" + root.downloadDestination
                enabled: controller.ready && !controller.closing
                onClicked: controller.openFolder(root.downloadDestination)
            }
            ThemeButton { dark: root.dark }
            ActionButton {
                objectName: "openDraftReceiptButton"
                visible: root.workspaceMode !== "watcher" && controller.draftReceipt.length > 0
                text: i18n.strings.qt_draft_receipt
                helpText: text
                onClicked: draftReceipt.open()
            }
        }
        TabBar {
            id: tabs; objectName: "workspaceTabs"; Layout.fillWidth: true
            implicitWidth: 400
            currentIndex: root.workspaceMode === "watcher" ? root.monitorTabIndex : root.browseTabIndex
            Component.onCompleted: {
                if (root.hasSubscriber)
                    insertItem(root.subscriptionTabIndex, subscriptionTab.createObject(tabs))
                controller.setTaskViewActive(currentIndex === root.tasksTabIndex)
            }
            onCurrentIndexChanged: controller.setTaskViewActive(currentIndex === root.tasksTabIndex)
            TabButton { objectName: "browseTabButton"; text: i18n.strings.qt_discover; visible: root.workspaceMode !== "watcher"; enabled: visible; width: visible ? tabs.width / root.tabCount : 0 }
            TabButton { objectName: "tasksTabButton"; text: i18n.strings.qt_download_workspace; visible: root.workspaceMode !== "watcher"; enabled: visible; width: visible ? tabs.width / root.tabCount : 0 }
            TabButton { objectName: "settingsTabButton"; text: i18n.strings.tab_settings; width: tabs.width / root.tabCount }
            TabButton { objectName: "monitorTabButton"; text: i18n.strings.qt_monitor; visible: root.workspaceMode !== "browser"; enabled: visible; width: visible ? tabs.width / root.tabCount : 0 }
        }
        Component {
            id: subscriptionTab
            TabButton {
                objectName: "subscriptionTabButton"
                text: i18n.strings.qt_tracking
                width: tabs.width / root.tabCount
            }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: root.hasSubscriber && settings.values.subscription_mode === "confirm"
                     && root.subscriptionUi.pending > 0 && tabs.currentIndex !== root.subscriptionTabIndex
            Label {
                Layout.fillWidth: true
                text: root.hasSubscriber ? i18n.strings.sub_pending_count.replace("{n}", root.subscriptionUi.pending) : ""
            }
            Button { text: i18n.strings.sub_view_updates; onClicked: tabs.currentIndex = root.subscriptionTabIndex }
        }
        Flow {
            visible: tabs.currentIndex === root.tasksTabIndex
            Layout.fillWidth: true
            Layout.minimumHeight: childrenRect.height
            Layout.preferredHeight: childrenRect.height
            spacing: 6
            enabled: controller.ready && !controller.closing
            ActionButton { objectName: "pauseAllButton"; text: i18n.strings.qt_pause_queue; helpText: i18n.strings.qt_pause_queue_help; enabled: !controller.control.paused; onClicked: controller.pauseAll() }
            ActionButton { objectName: "resumeAllButton"; text: i18n.strings.qt_resume_paused_tasks; helpText: i18n.strings.qt_resume_paused_tasks_help; enabled: controller.control.paused_tasks > 0 || controller.control.pausing_tasks > 0; onClicked: controller.resumeAll() }
            ActionButton { objectName: "cancelAllButton"; text: i18n.strings.qt_cancel_queue_work; helpText: i18n.strings.qt_cancel_queue_help; onClicked: cancelDialog.open() }
            ActionButton { objectName: "downloadAllButton"; text: i18n.strings[controller.control.paused ? "qt_queue_unfinished" : "qt_start_unfinished"]; helpText: i18n.strings.qt_start_unfinished_help; onClicked: controller.downloadAll(root.downloadDestination) }
            ActionButton {
                objectName: "queueManagementButton"
                text: i18n.strings.qt_queue_manage
                helpText: text
                onClicked: queueManagement.open()
                Menu {
                    id: queueManagement
                    MenuItem { objectName: "exportQueueButton"; text: i18n.strings.export_queue; onTriggered: exportDialog.open() }
                    MenuItem { objectName: "saveQueueButton"; text: i18n.strings.qt_save_queue; onTriggered: controller.save() }
                    MenuItem {
                        objectName: "showMessages"
                        text: i18n.strings.qt_show_messages
                        checkable: true
                        checked: root.showQueueMessages
                        onTriggered: root.showQueueMessages = checked
                    }
                    MenuSeparator {}
                    MenuItem { objectName: "clearAllButton"; text: i18n.strings.qt_clear_tasks; onTriggered: clearDialog.open() }
                }
            }
        }
        SelectionReview {
            id: linkBatchReview
            objectName: "linkBatchReviewDialog"
            linkMode: true
            destination: root.downloadDestination
        }
        RowLayout {
            visible: root.workspaceMode !== "watcher" && tabs.currentIndex !== root.monitorTabIndex && linkImport.checked
            Layout.fillWidth: true
            enabled: controller.ready && !controller.closing
            TextArea {
                id: urls; objectName: "urlInput"; visible: linkImport.checked
                placeholderText: i18n.strings.qt_link_placeholder; Layout.fillWidth: true
                Layout.preferredHeight: 48; wrapMode: TextEdit.Wrap; selectByMouse: true
                background: Rectangle { color: root.palette.base; border.color: root.palette.mid }
                onTextChanged: if (text.length > 0) linkImport.checked = true
                Keys.onEscapePressed: function(event) {
                    event.accepted = !inputMethodComposing
                    if (event.accepted) root.returnFromAdd()
                }
                ToolTip.visible: hovered; ToolTip.text: i18n.strings.qt_link_help
            }
            ActionButton { objectName: "queueInputButton"; visible: linkImport.checked; text: i18n.strings.qt_link_queue; helpText: i18n.strings.qt_tip_queue_input; enabled: urls.text.trim().length > 0; onClicked: controller.queueUrls(urls.text, root.downloadDestination) }
            ActionButton { objectName: "downloadInputButton"; visible: linkImport.checked; text: i18n.strings[controller.control.paused ? "qt_queue_links_for_resume" : "qt_link_start"]; helpText: i18n.strings[controller.control.paused ? "qt_queue_links_for_resume_help" : "qt_tip_start_input"]; enabled: urls.text.trim().length > 0; onClicked: controller.enqueue(urls.text, root.downloadDestination) }
            ActionButton {
                objectName: "combinedDownloadButton"
                text: i18n.strings.qt_combine_download
                helpText: i18n.strings.qt_combine_download_help
                enabled: urls.text.trim().length > 0
                onClicked: {
                    const draft = urls.text
                    const preview = controller.combinedDownloadPreview(draft)
                    if (!preview.links || !preview.links.length) return
                    combinedDownload.draft = draft
                    combinedDownload.preview = preview
                    combinedDownload.open()
                }
            }
            ActionButton { objectName: "linkHelpButton"; visible: linkImport.checked; text: "?"; Accessible.name: i18n.strings.qt_link_compat_toggle; helpText: i18n.strings.qt_link_compat_toggle; onClicked: linkHelp.open() }
        }
        RowLayout {
            visible: root.workspaceMode !== "watcher" && tabs.currentIndex !== root.monitorTabIndex && linkImport.checked
            Layout.fillWidth: true
            Label {
                text: i18n.strings.qt_batch_parameter_summary
                    .replace("{folder}", root.downloadDestination)
                    .replace("{quality}", settings.values.resolution || "highest")
                    .replace("{subtitle}", settings.values.subtitle_mode || "none")
                textFormat: Text.PlainText
                elide: Text.ElideMiddle
                Layout.fillWidth: true
                ToolTip.visible: batchSummaryMouse.containsMouse
                ToolTip.text: text
                MouseArea { id: batchSummaryMouse; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }
            }
            Button {
                objectName: "linkBatchOptionsButton"
                text: i18n.strings.qt_selection_options
                enabled: controller.ready && !controller.closing && urls.text.trim().length > 0
                onClicked: {
                    linkBatchReview.linkDraft = urls.text
                    linkBatchReview.open()
                }
            }
        }
        Flow {
            visible: root.workspaceMode !== "watcher" && tabs.currentIndex !== root.monitorTabIndex && linkImport.checked
            Layout.fillWidth: true
            Layout.preferredHeight: childrenRect.height
            spacing: 8
            ActionButton {
                objectName: "chooseAddFilesButton"
                text: i18n.strings.qt_choose_add_files
                helpText: i18n.strings.qt_add_workspace_help
                enabled: controller.ready && !controller.closing
                onClicked: addFilePicker.open()
            }
            CheckBox {
                objectName: "autoCollectClipboard"
                visible: root.workspaceMode === "browser"
                text: i18n.strings.qt_auto_collect_clipboard
                checked: settings.values.auto_collect_clipboard !== false
                enabled: !settings.busy && !controller.closing
                onClicked: settings.saveGroup("clipboard", {auto_collect_clipboard: checked})
            }
        }
        Flow {
            visible: tabs.currentIndex === root.tasksTabIndex
            Layout.fillWidth: true; Layout.minimumHeight: childrenRect.height; Layout.preferredHeight: childrenRect.height; spacing: 6
            enabled: controller.ready && !controller.closing
            ActionButton { objectName: "importUrlsButton"; text: i18n.strings.qt_import_files; helpText: i18n.strings.qt_tip_import_files; onClicked: importDialog.open() }
            ActionButton { objectName: "localSubtitleButton"; text: i18n.strings.subtitle_local_files; helpText: i18n.strings.qt_tip_local_subtitles; onClicked: subtitleDialog.open() }
            Label { text: i18n.strings.qt_visible_task_count.replace("{n}", controller.visibleTaskCount) }
            ActionButton { objectName: "selectTasksButton"; text: i18n.strings.qt_select_task_view; helpText: i18n.strings.qt_task_select_filtered + " · Ctrl+A"; enabled: controller.visibleTaskCount > 0; onClicked: controller.selectTasks(true) }
            Label { objectName: "selectedTaskCount"; visible: controller.selectedCount > 0; text: i18n.strings.qt_selected_task_count.replace("{n}", controller.selectedCount) }
            ActionButton { objectName: "deselectTasksButton"; visible: controller.selectedCount > 0; text: i18n.strings.qt_deselect_visible; helpText: text; onClicked: controller.selectTasks(false) }
            ActionButton {
                objectName: "downloadSelectedButton"
                visible: controller.selectedStartCount > 0
                text: i18n.strings[controller.control.paused ? "qt_queue_selected_count" : "qt_start_selected_count"].replace("{n}", controller.selectedStartCount)
                helpText: text
                onClicked: controller.downloadSelected(root.downloadDestination)
            }
            ActionButton { objectName: "cancelSelectedButton"; visible: controller.selectedCount > 0; text: i18n.strings.qt_stop_selected_count.replace("{n}", controller.selectedCancellableCount); helpText: i18n.strings.stop_selected_help; enabled: controller.selectedCancellableCount > 0; onClicked: controller.cancelSelected() }
            ActionButton { objectName: "removeSelectedButton"; visible: controller.selectedCount > 0; text: i18n.strings.qt_remove_selected; helpText: i18n.strings.qt_tip_remove_selected; onClicked: removeRecordsDialog.review("", false) }
            ActionButton { objectName: "undoRemovalButton"; visible: controller.canUndoRemoval; text: i18n.strings.qt_undo_removal; helpText: text; onClicked: controller.undoRemoval() }
        }
        Label { visible: !controller.ready || controller.closing; text: controller.closing ? i18n.strings.qt_stopping : i18n.strings.qt_loading; color: "#8490a5" }
        Label {
            objectName: "queueScopeSummary"
            visible: tabs.currentIndex === root.tasksTabIndex && controller.ready
            text: i18n.strings.qt_queue_scope_summary
                .replace("{waiting}", controller.control.awaiting_dispatch || 0)
                .replace("{scheduled}", controller.control.scheduled_tasks || 0)
                .replace("{paused}", controller.control.paused_tasks || 0)
                .replace("{pausing}", controller.control.pausing_tasks || 0)
            Layout.fillWidth: true; wrapMode: Text.Wrap
        }
        RowLayout {
            Layout.fillWidth: true
            visible: root.workspaceMode !== "watcher" && (controller.control.paused || controller.control.pending_resumes > 0)
            Label {
                objectName: "globalPauseNotice"
                text: controller.control.paused ? i18n.strings.qt_queue_paused_notice : i18n.strings.pause_resume_pending_help
                color: root.dark ? "#e4b76f" : "#805400"
                wrapMode: Text.Wrap; Layout.fillWidth: true
            }
            ActionButton {
                objectName: "resumeDispatchButton"
                visible: controller.control.paused
                enabled: controller.ready && !controller.closing
                text: i18n.strings.qt_resume_queue
                helpText: i18n.strings.qt_resume_queue_help
                onClicked: controller.resumeDispatch()
            }
        }
        RowLayout {
            visible: root.workspaceMode !== "watcher" && (controller.imports.running > 0 || controller.imports.stopping > 0 || controller.imports.paused > 0 || (tabs.currentIndex === root.tasksTabIndex && controller.imports.added > 0))
            Layout.fillWidth: true
            Label {
                Layout.fillWidth: true; wrapMode: Text.Wrap
                text: controller.imports.paused > 0 ? i18n.strings.imports_paused.replace("{n}", controller.imports.paused) : controller.imports.running > 0 || controller.imports.stopping > 0 ? (controller.imports.running > 0 ? i18n.strings.crawling_url : "") + (controller.imports.stopping > 0 ? (controller.imports.running > 0 ? " · " : "") + i18n.strings.qt_import_stopping.replace("{n}", controller.imports.stopping) : "") : i18n.strings.crawl_added.replace("{n}", controller.imports.added)
                color: "#8490a5"
            }
            ActionButton {
                objectName: "stopImportsButton"
                visible: controller.imports.running + controller.imports.paused > 0
                text: i18n.strings.qt_stop_imports
                helpText: text
                enabled: controller.ready && !controller.closing
                onClicked: controller.stopImports()
            }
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
                Keys.onEscapePressed: function(event) {
                    event.accepted = !inputMethodComposing
                    if (event.accepted) controller.setTaskSearch("")
                }
                ToolTip.visible: hovered
                ToolTip.text: placeholderText + " · Ctrl+F"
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
        CheckBox {
            id: subscriptionOnly
            visible: root.hasSubscriber && tabs.currentIndex === root.tasksTabIndex
            text: i18n.strings.sub_only
            onCheckedChanged: if (root.hasSubscriber) controller.setSubscriptionOnly(checked)
        }
        RowLayout {
            visible: tabs.currentIndex === root.tasksTabIndex
                && (controller.taskBatchCount > 0 || controller.savedBatchCount > 0)
            Layout.fillWidth: true
            Label {
                Layout.fillWidth: true
                text: controller.taskBatchCount > 0
                    ? i18n.strings.sub_batch_filter.replace("{n}", controller.taskBatchCount)
                    : i18n.strings.sub_saved_subscription_count.replace("{n}", controller.savedBatchCount)
            }
            Button {
                objectName: "startSavedSubscriptionBatch"
                visible: controller.savedBatchCount > 0
                enabled: !controller.closing
                text: i18n.strings[controller.control.paused ? "sub_resume_dispatch_download"
                    : controller.taskBatchCount > 0 ? "sub_download_saved" : "sub_download_subscription_saved"]
                    .replace("{n}", controller.savedBatchCount)
                ToolTip.visible: hovered && controller.control.paused
                ToolTip.text: i18n.strings.qt_resume_queue_help
                onClicked: controller.startSavedBatch()
            }
            Button {
                text: i18n.strings.sub_show_all_tasks
                visible: controller.taskBatchCount > 0
                onClicked: controller.setTaskBatch([])
            }
        }
        ListView {
            id: taskList; objectName: "taskList"
            activeFocusOnTab: true
            Accessible.name: i18n.strings.qt_task_select_filtered + " · Ctrl+A"
            Keys.onPressed: function(event) {
                if (event.matches(StandardKey.SelectAll) && controller.ready && !controller.closing) {
                    controller.selectTasks(true)
                    event.accepted = true
                }
            }
            readonly property real transferColumnWidth: width < 1100 ? 204 : 240
            readonly property real stateColumnWidth: width < 1100 ? 112 : 140
            readonly property real actionButtonWidth: controller.control.paused
                ? Math.max(84, Math.ceil(unlockMetrics.advanceWidth(i18n.strings.sub_unlock_short)) + 18) : 84
            FontMetrics { id: unlockMetrics; font: root.font }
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
                    Label {
                        visible: root.hasSubscriber && model.task_source === "subscription"
                        Layout.preferredWidth: root.width > 1150 ? 118 : 76
                        text: i18n.strings.sub_source
                        color: root.dark ? "#c3abff" : "#6945a3"
                        wrapMode: Text.Wrap
                        Accessible.name: i18n.strings.sub_task_source + " · " + text
                        ToolTip.visible: subscriptionSourceHover.hovered
                        ToolTip.text: model.creator_name || text
                        HoverHandler { id: subscriptionSourceHover }
                    }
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
                                readonly property bool unlocksQueue: controller.control.paused
                                    && taskRow.model.task_source === "subscription"
                                    && ["resume", "start", "retry"].includes(taskRow.action) && taskRow.model.state !== "已取消"
                                readonly property bool showProduct: taskRow.model.has_video && !["pause", "resume"].includes(taskRow.action)
                                text: showProduct ? i18n.strings.qt_product_details
                                      : unlocksQueue ? i18n.strings.sub_unlock_short
                                      : taskRow.action === "pause" ? i18n.strings.pause_short
                                      : taskRow.action === "resume" ? i18n.strings.resume_short
                                      : taskRow.action === "start" ? i18n.strings.sub_start_saved
                                      : taskRow.action === "requeue" ? i18n.strings.requeue_short : i18n.strings.retry_short
                                helpText: showProduct ? text : unlocksQueue ? i18n.strings.sub_resume_dispatch_task
                                          : controller.control.paused && ["resume", "start", "retry"].includes(taskRow.action)
                                            ? i18n.strings.qt_wait_for_queue_help
                                          : ["pause", "resume", "start"].includes(taskRow.action) ? text
                                          : taskRow.action === "requeue" ? i18n.strings.qt_tip_requeue
                                          : taskRow.model.local ? i18n.strings.qt_tip_retry_subtitles : i18n.strings.qt_tip_retry
                                visible: taskRow.action !== "" || showProduct; enabled: !controller.closing
                                onClicked: {
                                    if (showProduct) taskLocation.showJobs([taskRow.model.job_id])
                                    else controller.retry(taskRow.url)
                                }
                            }
                            ActionButton {
                                width: taskList.actionButtonWidth; height: parent.height
                                objectName: "identifyTask-" + taskRow.url
                                x: taskRow.model.has_video ? taskList.actionButtonWidth + 6 : 0
                                visible: root.hasSubscriber && taskRow.action === "" && taskRow.model.site === "Hanime1"
                                text: i18n.strings.sub_identify; helpText: text
                                enabled: !root.subscriptionUi.busy && !root.subscriptionUi.downloadBusy && !controller.closing
                                onClicked: creatorReview.item.showUrl(taskRow.url)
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
                            onClicked: removeRecordsDialog.review(taskRow.url, true)
                        }
                    }
                }
            }
        }
        RowLayout {
            visible: tabs.currentIndex === root.tasksTabIndex && root.showQueueMessages
            Label { text: i18n.strings.qt_show_messages; Layout.fillWidth: true }
            ActionButton { objectName: "clearMessagesButton"; text: i18n.strings.qt_clear_messages; helpText: i18n.strings.qt_tip_clear_messages; onClicked: controller.clearLogs() }
        }
        ScrollView {
            id: messageScroll; visible: tabs.currentIndex === root.tasksTabIndex && root.showQueueMessages
            Layout.fillWidth: true; Layout.preferredHeight: 100; clip: true
            TextArea { id: messages; objectName: "downloadMessages"; textFormat: TextEdit.PlainText; readOnly: true; wrapMode: TextEdit.Wrap }
        }
        BrowsePane {
            id: browsePane
            visible: tabs.currentIndex === root.browseTabIndex
            Layout.fillWidth: true; Layout.fillHeight: true
            dark: root.dark; destination: root.downloadDestination; enabled: !controller.closing
            creatorListsAvailable: root.hasSubscriber
            creatorListsBusy: root.hasSubscriber && (root.subscriptionUi.busy || root.subscriptionUi.downloadBusy)
            onTasksRequested: function(url) { root.locateTask(url) }
            onCreatorTrackingRequested: function(url) { creatorReview.item.followWork(url) }
            onCategoryTrackingRequested: {
                const target = browser.watchTarget
                if (!target.id) return
                if (root.workspaceMode === "all") {
                    root.showMonitor()
                    watcher.offerTracking(target.site, target.id)
                } else if (!browser.openWatcher(target.site, target.id)) watcherLaunchError.open()
            }
            onCreatorListRequested: function(url, action) {
                if (root.subscriptionUi.editBrowseCreator(url, action)) browsePane.beginCreatorEdit()
            }
        }
        Loader {
            id: subscriptionPane
            property bool opened: false
            active: root.hasSubscriber && (visible || opened)
            visible: root.hasSubscriber && tabs.currentIndex === root.subscriptionTabIndex
            onVisibleChanged: if (visible) opened = true
            Layout.fillWidth: true; Layout.fillHeight: true
            sourceComponent: Component {
                SubscriberPane {
                    subscription: root.subscriptionUi
                    destination: root.downloadDestination
                    dispatchPaused: controller.control.paused
                    onReviewRequested: function(url) { creatorReview.item.showUrl(url) }
                    onScanRequested: creatorReview.item.showLocal()
                    onTasksRequested: function(url) { root.locateTask(url) }
                    onBatchTasksRequested: function(urls) { root.locateSubscriptionBatch(urls) }
                    onSubscriptionTasksRequested: root.locateSubscriptionTasks()
                    onWatcherRequested: {
                        if (root.workspaceMode === "all") root.showMonitor()
                        else if (!browser.openWatcher("", "")) watcherLaunchError.open()
                    }
                }
            }
        }
        SettingsPane {
            destination: root.downloadDestination
            subscriptionsEnabled: root.hasSubscriber
            visible: tabs.currentIndex === root.settingsTabIndex
            Layout.fillWidth: true; Layout.fillHeight: true
            watcherOnly: root.workspaceMode === "watcher"
            onChooseDirectoryRequested: downloadFolder.open()
            onClearQueueRequested: clearDialog.open()
            onPreviewCompletionRequested: completionToast.present(3, true)
        }
        Loader {
            id: watchPane
            active: root.workspaceMode !== "browser"; visible: tabs.currentIndex === root.monitorTabIndex
            Layout.fillWidth: true; Layout.fillHeight: true
            sourceComponent: Component { WatcherPane { independentQuality: root.workspaceMode === "watcher" } }
        }
    }
}

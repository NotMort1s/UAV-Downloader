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
    property bool dark: true
    property string workspaceMode: "all"
    property bool needsLanguageChoice: false
    readonly property string applicationTitle: workspaceMode === "watcher" ? i18n.strings.st_header : workspaceMode === "browser" ? i18n.strings.app_brand_1 : i18n.strings.qt_title
    readonly property int tabCount: workspaceMode === "watcher" ? 2 : workspaceMode === "browser" ? 3 : 4
    FolderDialog {
        id: downloadFolder
        currentFolder: controller.folderUrl(destinationInput.text)
        onAccepted: destinationInput.text = controller.localFolder(selectedFolder)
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
        function onValuesChanged() {
            if (settings.values.theme)
                root.dark = settings.values.theme === "dark" || (settings.values.theme === "system" && systemColors.window.hslLightness < 0.5)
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
        function onErrorOccurred(message) { errorText.text = message; errorDialog.open() }
        function onCloseNeedsDecision(message) { closeText.text = message; closeDialog.open() }
        function onCloseReady() { root.mayClose = true; root.close() }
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
    }
    Dialog {
        id: languageDialog; title: i18n.strings.lang_picker_title; anchors.centerIn: parent
        width: 360; modal: true; closePolicy: Popup.NoAutoClose
        contentItem: ColumnLayout {
            Repeater {
                model: [{code: "en", label: "English"}, {code: "zh", label: "繁體中文"},
                        {code: "zh-Hans", label: "简体中文"}, {code: "ja", label: "日本語"}]
                Button {
                    required property var modelData
                    text: modelData.label; Layout.fillWidth: true
                    enabled: controller.ready && !settings.busy && !controller.closing
                    onClicked: { settings.save({lang: modelData.code}); root.needsLanguageChoice = false; languageDialog.close() }
                }
            }
        }
    }
    Component.onCompleted: if (needsLanguageChoice) languageDialog.open()
    Dialog {
        id: errorDialog; title: i18n.strings.qt_failed; anchors.centerIn: parent
        width: Math.min(600, root.width - 40); modal: true
        contentItem: Label { id: errorText; wrapMode: Text.Wrap; textFormat: Text.PlainText }
        footer: DialogButtonBox {
            Button { text: i18n.strings.qt_ok; DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole }
            onAccepted: errorDialog.accept()
        }
    }
    Dialog {
        id: closeDialog; title: i18n.strings.qt_close_pending; anchors.centerIn: parent
        width: 580; modal: true; closePolicy: Popup.NoAutoClose
        contentItem: ColumnLayout {
            Label { id: closeText; Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText }
            Label { text: i18n.strings.qt_close_help; Layout.fillWidth: true; wrapMode: Text.Wrap }
            RowLayout {
                Button { text: i18n.strings.qt_close_retry; onClicked: { closeDialog.close(); controller.requestClose() } }
                Button { text: i18n.strings.qt_close_exit; onClicked: { closeDialog.close(); controller.discardAndClose() } }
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
        Label { text: root.applicationTitle; font.pixelSize: 22; color: root.dark ? "white" : "#202430" }
        TabBar {
            id: tabs; objectName: "workspaceTabs"; Layout.fillWidth: true
            implicitWidth: 400
            onCurrentIndexChanged: controller.setTaskViewActive(currentIndex === 0)
            TabButton { text: i18n.strings.qt_tasks; visible: root.workspaceMode !== "watcher"; enabled: visible; width: visible ? tabs.width / root.tabCount : 0 }
            TabButton { text: i18n.strings.tab_browse; visible: root.workspaceMode !== "watcher"; enabled: visible; width: visible ? tabs.width / root.tabCount : 0 }
            TabButton { text: i18n.strings.tab_settings; width: tabs.width / root.tabCount }
            TabButton { text: i18n.strings.qt_monitor; visible: root.workspaceMode !== "browser"; enabled: visible; width: visible ? tabs.width / root.tabCount : 0 }
        }
        RowLayout {
            visible: tabs.currentIndex < 2
            enabled: controller.ready && !controller.closing
            TextField { id: urls; objectName: "urlInput"; placeholderText: i18n.strings.qt_urls; Layout.fillWidth: true }
            TextField { id: destinationInput; objectName: "destinationInput"; text: initialDestination; placeholderText: i18n.strings.save_location; Layout.preferredWidth: 240 }
            Button { text: i18n.strings.browse_folder; onClicked: downloadFolder.open() }
            Button { text: i18n.strings.download_btn; enabled: urls.text.trim().length > 0; onClicked: { controller.enqueue(urls.text, destinationInput.text); urls.clear() } }
        }
        RowLayout {
            visible: tabs.currentIndex === 0
            enabled: controller.ready && !controller.closing
            Button { text: i18n.strings.cancel_all; onClicked: controller.cancelAll() }
            Button { text: i18n.strings.download_all_btn; onClicked: controller.downloadAll(destinationInput.text) }
            Button { text: i18n.strings.clear_list; onClicked: clearDialog.open() }
            Button { text: i18n.strings.qt_save_queue; onClicked: controller.save() }
            Button { text: i18n.strings.qt_theme; onClicked: root.dark = !root.dark }
            Label { text: i18n.strings.qt_task_count.replace("{n}", taskList.count); color: "#8490a5" }
        }
        Label { visible: !controller.ready || controller.closing; text: controller.closing ? i18n.strings.qt_stopping : i18n.strings.qt_loading; color: "#8490a5" }
        Label {
            visible: tabs.currentIndex < 2 && (controller.imports.running > 0 || controller.imports.added > 0)
            text: controller.imports.running > 0 ? i18n.strings.crawling_url : i18n.strings.crawl_added.replace("{n}", controller.imports.added)
            color: "#8490a5"
        }
        ListView {
            id: taskList; objectName: "taskList"
            visible: tabs.currentIndex === 0
            Layout.fillWidth: true; Layout.fillHeight: true
            clip: true; model: tasks; reuseItems: true; spacing: 8; cacheBuffer: 180
            ScrollBar.vertical: ScrollBar {}
            delegate: Rectangle {
                required property string url
                required property string name
                required property var model
                required property int progress
                required property string speed
                required property string error
                required property string action
                width: taskList.width - 16; height: 92; radius: 8
                color: root.dark ? "#252b39" : "white"
                RowLayout {
                    anchors.fill: parent; anchors.margins: 12; spacing: 12
                    ColumnLayout {
                        Layout.fillWidth: true
                        Label { text: name; textFormat: Text.PlainText; color: root.dark ? "white" : "#202430"; elide: Text.ElideRight; Layout.fillWidth: true }
                        Label { text: error || url; textFormat: Text.PlainText; color: error ? "#ed916c" : "#8490a5"; elide: Text.ElideRight; Layout.fillWidth: true }
                    }
                    Label { text: i18n.states[model.state] || model.state; textFormat: Text.PlainText; color: "#4da6ff" }
                    ColumnLayout {
                        ProgressBar { value: progress / 100; Layout.preferredWidth: 140 }
                        Label { text: progress + "%  " + speed; color: "#8490a5" }
                    }
                    Button { text: action === "requeue" ? i18n.strings.requeue_short : i18n.strings.retry_short; visible: action !== ""; enabled: !controller.closing; onClicked: controller.retry(url) }
                    Button { text: i18n.strings.qt_remove; enabled: !controller.closing; onClicked: controller.remove(url) }
                }
            }
        }
        BrowsePane { visible: tabs.currentIndex === 1; Layout.fillWidth: true; Layout.fillHeight: true; dark: root.dark; destination: destinationInput.text; enabled: !controller.closing }
        SettingsPane { visible: tabs.currentIndex === 2; Layout.fillWidth: true; Layout.fillHeight: true; watcherOnly: root.workspaceMode === "watcher"; onClearQueueRequested: clearDialog.open() }
        Loader {
            active: root.workspaceMode !== "browser"; visible: tabs.currentIndex === 3
            Layout.fillWidth: true; Layout.fillHeight: true
            sourceComponent: Component { WatcherPane { independentQuality: root.workspaceMode === "watcher" } }
        }
    }
}

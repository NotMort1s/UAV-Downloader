import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

Dialog {
    id: review
    property string destination: "download"
    property bool optionsExpanded: false
    property bool linkMode: false
    property string linkDraft: ""
    readonly property bool hasInput: linkMode ? linkDraft.trim().length > 0 : browser.selectedCount > 0
    objectName: "selectionReviewDialog"
    parent: Overlay.overlay
    anchors.centerIn: parent
    modal: true
    width: Math.min(820, parent.width - 40)
    height: Math.min(650, parent.height - 40)
    title: i18n.strings.selection_preview_title
    function submit(start) {
        const path = folder.text.trim() || destination
        const options = {
            resolution: resolution.currentText,
            filename_template: template.text,
            subtitle_mode: subtitles.currentText,
            apply_to_saved: start && applySaved.checked
        }
        if (linkMode) controller.submitLinkBatch(linkDraft, path, start, options)
        else browser.submitSelection(path, start, options)
        close()
    }
    onOpened: {
        optionsExpanded = linkMode
        resolution.currentIndex = resolution.model.indexOf(settings.values.resolution || "highest")
        subtitles.currentIndex = Math.max(0, subtitles.model.indexOf(settings.values.subtitle_mode))
        folder.text = destination
        applySaved.checked = false
        template.text = settings.values.filename_template || "{title}"
    }
    FolderDialog {
        id: chooseDirectory
        currentFolder: controller.folderUrl(folder.text)
        onAccepted: folder.text = controller.localFolder(selectedFolder)
    }
    contentItem: ColumnLayout {
        Label {
            text: i18n.strings.qt_batch_parameter_summary
                .replace("{folder}", folder.text.trim() || review.destination)
                .replace("{quality}", resolution.currentText)
                .replace("{subtitle}", subtitles.currentText)
            Layout.fillWidth: true
            wrapMode: Text.WrapAnywhere
            textFormat: Text.PlainText
        }
        Button {
            objectName: review.linkMode ? "linkSelectionOptionsButton" : "selectionOptionsButton"
            text: i18n.strings.qt_selection_options
            checkable: true
            checked: review.optionsExpanded
            onToggled: review.optionsExpanded = checked
        }
        RowLayout {
            visible: review.optionsExpanded
            Layout.fillWidth: true
            TextField {
                id: folder
                objectName: "batchDestination"
                Accessible.name: i18n.strings.qt_batch_folder
                Layout.fillWidth: true
            }
            Button { text: i18n.strings.qt_choose_directory; onClicked: chooseDirectory.open() }
        }
        RowLayout {
            visible: review.optionsExpanded
            Layout.fillWidth: true
            Label { text: i18n.strings.qt_batch_quality }
            ChoiceBox {
                id: resolution
                objectName: "batchResolution"
                Accessible.name: i18n.strings.qt_batch_quality
                model: ["highest", "lowest", "1080", "720", "480", "360"]
                Layout.fillWidth: true
            }
            Label { text: i18n.strings.qt_batch_subtitle }
            ChoiceBox {
                id: subtitles
                objectName: "batchSubtitles"
                Accessible.name: i18n.strings.qt_batch_subtitle
                model: ["none", "ja", "en", "zh", "all"]
                Layout.fillWidth: true
            }
        }
        CheckBox {
            id: applySaved
            objectName: "batchApplyToSaved"
            visible: review.optionsExpanded
            text: i18n.strings.qt_batch_apply_to_saved
        }
        TextField { id: template; visible: review.optionsExpanded; placeholderText: "{title} · {code} · {site}"; Layout.fillWidth: true }
        Label { visible: review.optionsExpanded; text: i18n.strings.filename_template_desc; wrapMode: Text.Wrap; Layout.fillWidth: true }
        ListView {
            id: rows; model: review.visible && !review.linkMode ? browser.selection : null
            visible: !review.linkMode
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true
            ScrollBar.vertical: ScrollBar {}
            delegate: RowLayout {
                required property var modelData
                width: rows.width - 16
                Label { text: modelData.title || modelData.url; textFormat: Text.PlainText; elide: Text.ElideRight; Layout.fillWidth: true }
                Button { text: i18n.strings.qt_remove; onClicked: browser.removeSelection(modelData.url) }
            }
        }
        ScrollView {
            visible: review.linkMode
            Layout.fillWidth: true; Layout.fillHeight: true
            TextArea { text: review.linkDraft; readOnly: true; wrapMode: TextEdit.WrapAnywhere }
        }
    }
    footer: DialogButtonBox {
        Button { objectName: review.linkMode ? "linkReviewQueueButton" : "reviewQueueButton"; text: i18n.strings.selection_preview_add; enabled: review.hasInput && !controller.submittingBatch; onClicked: review.submit(false) }
        ActionButton {
            objectName: review.linkMode ? "linkReviewDownloadButton" : "reviewDownloadButton"
            text: i18n.strings[controller.control.paused ? "qt_queue_for_resume" : "selection_preview_download"]
            helpText: controller.control.paused ? i18n.strings.qt_wait_for_queue_help : ""
            enabled: review.hasInput && !controller.submittingBatch
            onClicked: review.submit(true)
        }
        Button { text: i18n.strings.selection_preview_cancel; onClicked: review.close() }
    }
}

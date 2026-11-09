import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Dialog {
    id: review
    property string destination: "download"
    objectName: "selectionReviewDialog"
    parent: Overlay.overlay
    anchors.centerIn: parent
    modal: true
    width: Math.min(820, parent.width - 40)
    height: Math.min(650, parent.height - 40)
    title: i18n.strings.selection_preview_title
    onOpened: {
        resolution.currentIndex = resolution.model.indexOf(settings.values.resolution || "highest")
        template.text = settings.values.filename_template || "{title}"
    }
    contentItem: ColumnLayout {
        Label { text: i18n.strings.selection_preview_desc.replace("{count}", browser.selectedCount); wrapMode: Text.Wrap; Layout.fillWidth: true }
        ChoiceBox { id: resolution; model: ["highest", "lowest", "1080", "720", "480", "360"]; Layout.fillWidth: true }
        TextField { id: template; placeholderText: "{title} · {code} · {site}"; Layout.fillWidth: true }
        Label { text: i18n.strings.filename_template_desc; wrapMode: Text.Wrap; Layout.fillWidth: true }
        ListView {
            id: rows; model: browser.selection
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true
            ScrollBar.vertical: ScrollBar {}
            delegate: RowLayout {
                required property var modelData
                width: rows.width - 16
                Label { text: modelData.title || modelData.url; textFormat: Text.PlainText; elide: Text.ElideRight; Layout.fillWidth: true }
                Button { text: i18n.strings.qt_remove; onClicked: browser.removeSelection(modelData.url) }
            }
        }
    }
    footer: DialogButtonBox {
        Button { objectName: "reviewQueueButton"; text: i18n.strings.selection_preview_add; enabled: browser.selectedCount > 0 && !controller.submittingBatch; onClicked: { browser.submitSelection(review.destination, false, {resolution: resolution.currentText, filename_template: template.text}); review.close() } }
        Button { objectName: "reviewDownloadButton"; text: i18n.strings.selection_preview_download; enabled: browser.selectedCount > 0 && !controller.submittingBatch; onClicked: { browser.submitSelection(review.destination, true, {resolution: resolution.currentText, filename_template: template.text}); review.close() } }
        Button { text: i18n.strings.selection_preview_cancel; onClicked: review.close() }
    }
}

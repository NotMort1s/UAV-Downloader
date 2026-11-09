import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Frame {
    id: bar
    objectName: "downloadDestinationBar"
    property string directory: ""
    property string inputObjectName: "destinationInput"
    signal chooseRequested()
    signal openRequested()
    Layout.fillWidth: true
    padding: 10
    contentItem: ColumnLayout {
        spacing: 4
        RowLayout {
            Layout.fillWidth: true
            TextField {
                objectName: bar.inputObjectName; text: bar.directory; readOnly: true; selectByMouse: true
                Layout.fillWidth: true
                ToolTip.visible: hovered; ToolTip.text: text
            }
        }
        Flow {
            Layout.fillWidth: true; Layout.preferredHeight: childrenRect.height
            Layout.minimumHeight: childrenRect.height; spacing: 8
            ActionButton { objectName: "chooseDirectoryButton-" + bar.inputObjectName; text: i18n.strings.qt_choose_directory; helpText: i18n.strings.qt_tip_choose_directory; enabled: controller.ready && !controller.closing && !settings.busy; onClicked: bar.chooseRequested() }
            ActionButton { objectName: "openDirectoryButton-" + bar.inputObjectName; text: i18n.strings.qt_open_destination; helpText: i18n.strings.qt_tip_open_directory; enabled: controller.ready && !controller.closing; onClicked: bar.openRequested() }
        }
        Label { visible: settings.busyGroup === "destination"; text: i18n.strings.qt_settings_saving; wrapMode: Text.Wrap; font.pixelSize: 12; color: palette.placeholderText; Layout.fillWidth: true }
    }
}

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
            Label { text: i18n.strings.qt_save_to }
            TextField {
                objectName: bar.inputObjectName; text: bar.directory; readOnly: true; selectByMouse: true
                Layout.fillWidth: true
                ToolTip.visible: hovered; ToolTip.text: text
            }
            ActionButton { objectName: "chooseDirectoryButton-" + bar.inputObjectName; text: i18n.strings.qt_choose_directory; helpText: i18n.strings.qt_tip_choose_directory; enabled: controller.ready && !controller.closing && !settings.busy; onClicked: bar.chooseRequested() }
            ActionButton { objectName: "openDirectoryButton-" + bar.inputObjectName; text: i18n.strings.qt_open_destination; helpText: i18n.strings.qt_tip_open_directory; enabled: controller.ready && !controller.closing; onClicked: bar.openRequested() }
        }
        Label { text: settings.busyGroup === "destination" ? i18n.strings.qt_settings_saving : i18n.strings.qt_directory_scope; wrapMode: Text.Wrap; font.pixelSize: 12; color: palette.placeholderText; Layout.fillWidth: true }
    }
}

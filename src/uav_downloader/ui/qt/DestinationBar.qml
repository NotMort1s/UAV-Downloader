import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Frame {
    id: bar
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
            Button { objectName: "chooseDirectoryButton-" + bar.inputObjectName; text: i18n.strings.qt_choose_directory; enabled: controller.ready && !settings.busy; onClicked: bar.chooseRequested() }
            Button { objectName: "openDirectoryButton-" + bar.inputObjectName; text: i18n.strings.qt_open_destination; enabled: controller.ready; onClicked: bar.openRequested() }
        }
        Label { text: settings.busyGroup === "destination" ? i18n.strings.qt_settings_saving : i18n.strings.qt_directory_scope; wrapMode: Text.Wrap; font.pixelSize: 12; color: palette.placeholderText; Layout.fillWidth: true }
    }
}

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: actions
    property string group: ""
    property string buttonText: i18n.strings.qt_save_apply
    property string buttonObjectName: ""
    property string feedback: ""
    property bool dirty: false
    property bool valid: true
    signal saveRequested()
    Layout.fillWidth: true
    spacing: 8
    Button {
        objectName: actions.buttonObjectName
        text: settings.busy && settings.busyGroup === actions.group ? i18n.strings.qt_settings_saving : actions.buttonText
        enabled: actions.valid && !settings.busy && !!settings.values.filename_mode
        Layout.alignment: Qt.AlignLeft
        onClicked: actions.saveRequested()
    }
    Label {
        text: actions.feedback || (actions.dirty ? i18n.strings.qt_settings_unsaved : "")
        visible: text.length > 0
        wrapMode: Text.Wrap
        Layout.fillWidth: true
    }
}

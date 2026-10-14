import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: field
    property string label: ""
    property string hint: ""
    property string details: ""
    default property alias controls: holder.data
    Layout.fillWidth: true
    Layout.alignment: Qt.AlignTop
    spacing: 6
    data: [
        Label { text: field.label; wrapMode: Text.Wrap; Layout.fillWidth: true },
        ColumnLayout { id: holder; spacing: 6; Layout.fillWidth: true },
        Label { text: field.hint; visible: text.length > 0; wrapMode: Text.Wrap; font.pixelSize: 12; color: palette.placeholderText; Layout.fillWidth: true },
        CheckBox { id: more; text: i18n.strings.qt_more_help; visible: field.details.length > 0; Layout.fillWidth: true },
        Label { text: field.details; visible: more.checked && field.details.length > 0; wrapMode: Text.Wrap; font.pixelSize: 12; Layout.fillWidth: true }
    ]
}

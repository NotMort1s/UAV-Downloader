import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Frame {
    id: card
    property string heading: ""
    property string description: ""
    default property alias fields: body.data
    padding: 18
    Layout.fillWidth: true
    Layout.alignment: Qt.AlignTop
    background: Rectangle {
        radius: 8
        color: card.palette.base
        border.color: card.palette.mid
    }
    contentItem: ColumnLayout {
        spacing: 14
        Label { text: card.heading; font.pixelSize: 18; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
        Label { text: card.description; visible: text.length > 0; wrapMode: Text.Wrap; Layout.fillWidth: true }
        ColumnLayout { id: body; spacing: 14; Layout.fillWidth: true }
    }
}

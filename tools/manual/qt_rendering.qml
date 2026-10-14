import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: root
    width: 1280; height: 820; minimumWidth: 980; minimumHeight: 640
    visible: true
    title: "UAV — Qt Quick rendering evaluation (synthetic data)"
    property bool dark: true
    property bool closing: false
    onClosing: closing = true
    property int liveDelegates: 0
    property int peakDelegates: 0
    color: dark ? "#151820" : "#eef0f5"
    palette.windowText: dark ? "#eef0f5" : "#202430"
    function countDelegate(delta) {
        liveDelegates += delta
        peakDelegates = Math.max(peakDelegates, liveDelegates)
    }
    header: ToolBar {
        RowLayout {
            anchors.fill: parent
            Label { text: "UAV rendering evaluation"; Layout.fillWidth: true }
            Label { text: tasks.rowCount() + " tasks · " + root.liveDelegates + " delegates" }
            Button { text: "Theme"; onClicked: root.dark = !root.dark }
            Button { text: "Cards / tasks"; onClicked: pages.currentIndex = 1 - pages.currentIndex }
        }
    }
    StackLayout {
        id: pages
        objectName: "pages"
        anchors.fill: parent
        currentIndex: 1
        GridView {
            id: cards
            clip: true; model: 24; reuseItems: true
            cellWidth: width / (width >= 1500 ? 4 : width >= 1080 ? 3 : 2)
            cellHeight: 270
            ScrollBar.vertical: ScrollBar {}
            delegate: Item {
                required property int index
                width: cards.cellWidth; height: cards.cellHeight
                Rectangle {
                    anchors.fill: parent; anchors.margins: 10; radius: 8
                    color: root.dark ? "#252b39" : "#ffffff"
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 12
                        Image { source: thumbnailUrl; fillMode: Image.PreserveAspectFit; Layout.fillWidth: true; Layout.preferredHeight: 155 }
                        Label { text: "Synthetic card " + index + " — long title for responsive wrapping"; wrapMode: Text.WordWrap; Layout.fillWidth: true; color: root.palette.windowText }
                        Button { text: "Select"; checkable: true }
                    }
                }
            }
        }
        ListView {
            id: list
            objectName: "taskList"
            clip: true; model: tasks; reuseItems: true; spacing: 8
            cacheBuffer: 180
            ScrollBar.vertical: ScrollBar {}
            delegate: Rectangle {
                required property string name
                required property int progress
                required property int index
                width: list.width - 24; height: 82; x: 12; radius: 8
                color: root.dark ? "#252b39" : "#ffffff"
                Component.onCompleted: root.countDelegate(1)
                Component.onDestruction: { if (!root.closing) root.countDelegate(-1) }
                RowLayout {
                    anchors.fill: parent; anchors.margins: 12; spacing: 16
                    Label { text: "Downloading"; color: "#4da6ff" }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Label { text: name; elide: Text.ElideRight; Layout.fillWidth: true; color: root.palette.windowText }
                        Label { text: "https://example.test/task/" + index; elide: Text.ElideRight; Layout.fillWidth: true; color: "#8490a5" }
                    }
                    ProgressBar { value: progress / 100; Layout.preferredWidth: 150 }
                    Label { text: progress + "%"; Layout.preferredWidth: 40; color: root.palette.windowText }
                    Button { text: "Cancel"; enabled: false }
                }
            }
        }
    }
}

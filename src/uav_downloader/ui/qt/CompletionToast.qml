import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Window {
    id: toast
    objectName: "completionToast"
    required property Window sourceWindow
    required property bool dark
    required property bool notificationsEnabled
    required property string notificationStyle
    signal tasksRequested(var jobIds)
    property var jobIds: []
    property int count: 0
    property bool sample: false
    property rect workArea: Qt.rect(0, 0, 1024, 768)
    readonly property bool strip: notificationStyle === "strip"
    readonly property bool action: notificationStyle === "tasks"
    readonly property color foreground: dark ? "#f2f4f8" : "#1f2835"
    readonly property color muted: dark ? "#adb8cb" : "#526176"
    readonly property color accent: dark ? "#8dcbff" : "#1f5d91"
    readonly property color success: dark ? "#93dbad" : "#226642"
    readonly property int margin: 16
    visible: false
    transientParent: null
    screen: sourceWindow.screen
    flags: Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
    color: "transparent"
    title: i18n.strings.qt_completion_settings
    width: Math.min(workArea.width - 2 * margin,
        strip ? Math.max(210, Math.ceil(titleMetrics.advanceWidth(message.text)) + 88) : action ? 352 : 320)
    height: Math.ceil(body.implicitHeight) + 24
    x: workArea.x + workArea.width - width - margin
    y: workArea.y + workArea.height - height - margin
    onScreenChanged: if (visible) position()
    onNotificationsEnabledChanged: if (!notificationsEnabled) dismiss()

    function position() {
        workArea = controller.completionWorkArea(sourceWindow)
    }

    function present(amount, isSample, ids) {
        if (!notificationsEnabled || amount < 1 || (isSample && visible && !sample)) return
        const merge = visible && !isSample && !sample
        jobIds = merge ? [...new Set(jobIds.concat(ids || []))] : (ids || [])
        count = jobIds.length || (merge ? count + amount : amount)
        sample = isSample
        position()
        show()
        expiry.restart()
    }

    function dismiss() {
        expiry.stop()
        hide()
    }

    Timer { id: expiry; interval: 5000; onTriggered: toast.dismiss() }
    Rectangle {
        anchors.fill: parent
        radius: toast.strip ? 7 : 9
        color: toast.dark ? "#222834" : "#ffffff"
        border.color: toast.dark ? "#394355" : "#ced6e1"
        Rectangle {
            visible: toast.notificationStyle === "card"
            width: 3; radius: 1.5
            anchors.left: parent.left; anchors.leftMargin: 1
            anchors.top: parent.top; anchors.bottom: parent.bottom; anchors.margins: 6
            color: toast.success
        }
        ColumnLayout {
            id: body
            anchors.left: parent.left; anchors.top: parent.top; anchors.right: parent.right
            anchors.leftMargin: 12; anchors.topMargin: 12; anchors.rightMargin: 40
            spacing: 8
            RowLayout {
                visible: !toast.strip
                spacing: 7
                Rectangle {
                    Layout.preferredWidth: 20; Layout.preferredHeight: 20
                    radius: 5; color: toast.dark ? "#293d52" : "#e8f2fb"
                    Label { anchors.centerIn: parent; text: "↓"; color: toast.accent }
                }
                Label {
                    text: i18n.strings.app_brand_1
                    color: toast.muted; font.family: i18n.fontFamily; font.pixelSize: 12
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 9
                Rectangle {
                    Layout.preferredWidth: 25; Layout.preferredHeight: 25
                    radius: 13; color: toast.dark ? "#244339" : "#e3f4e8"
                    Label { anchors.centerIn: parent; text: "✓"; color: toast.success; font.pixelSize: 15 }
                }
                Label {
                    id: message
                    objectName: "completionMessage"
                    Layout.fillWidth: true
                    text: i18n.strings[toast.count === 1 ? "qt_completion_one" : "qt_completion_count"].replace("{n}", toast.count)
                    wrapMode: Text.Wrap
                    color: toast.foreground
                    font.family: i18n.fontFamily
                    font.pixelSize: toast.notificationStyle === "card" ? 17 : 14
                    font.weight: Font.DemiBold
                    Accessible.role: Accessible.AlertMessage
                    FontMetrics { id: titleMetrics; font: message.font }
                }
            }
            Button {
                objectName: "completionOpenTasks"
                visible: toast.action
                Layout.leftMargin: 34
                focusPolicy: Qt.NoFocus
                text: i18n.strings.qt_completion_open_tasks
                font.family: i18n.fontFamily
                palette.button: toast.dark ? "#293d52" : "#e8f2fb"
                palette.buttonText: toast.accent
                onClicked: { const ids = toast.jobIds; toast.dismiss(); toast.tasksRequested(ids) }
            }
        }
        Button {
            objectName: "dismissCompletionToast"
            anchors.right: parent.right; anchors.rightMargin: 6
            y: toast.strip ? (parent.height - height) / 2 : 6
            width: 28; height: 27; padding: 0
            focusPolicy: Qt.NoFocus
            text: "×"; flat: true
            Accessible.name: i18n.strings.qt_completion_dismiss
            palette.buttonText: toast.muted
            onClicked: toast.dismiss()
        }
    }
}

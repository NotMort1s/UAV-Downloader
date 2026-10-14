import QtQuick
import QtQuick.Controls

ToolButton {
    id: button
    objectName: "themeToggleButton"
    property bool dark: false
    readonly property string currentMode: settings.values.theme === "system" ? i18n.strings.qt_system + " (" + (dark ? i18n.strings.qt_dark : i18n.strings.qt_light) + ")" : dark ? i18n.strings.qt_dark : i18n.strings.qt_light
    readonly property string helpText: i18n.strings.qt_theme_toggle_help.replace("{current}", currentMode).replace("{next}", dark ? i18n.strings.qt_light : i18n.strings.qt_dark)
    text: i18n.strings.qt_theme_toggle
    display: AbstractButton.IconOnly
    icon.source: dark ? "icons/sun.svg" : "icons/moon.svg"
    icon.color: palette.buttonText
    icon.width: 22; icon.height: 22
    implicitWidth: 40; implicitHeight: 40
    enabled: controller.ready && !controller.closing && !settings.busy
    Accessible.name: text
    Accessible.description: helpText
    onClicked: settings.toggleTheme(dark)
    ToolTip {
        id: helpTip
        objectName: "themeToggleTooltip"
        text: button.helpText
        visible: button.hovered || (button.activeFocus && button.focusReason !== Qt.MouseFocusReason)
        delay: 500
        width: Math.min(360, implicitWidth)
        contentItem: Label { text: helpTip.text; font: helpTip.font; color: helpTip.palette.toolTipText; wrapMode: Text.Wrap; textFormat: Text.PlainText }
    }
}

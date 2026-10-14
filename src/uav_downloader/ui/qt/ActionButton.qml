import QtQuick
import QtQuick.Controls

Button {
    id: action
    property string helpText: ""
    Accessible.description: helpText
    ToolTip {
        id: helpTip
        objectName: action.objectName + "-tooltip"
        text: action.helpText
        visible: text.length > 0 && (action.hovered || (action.activeFocus && action.focusReason !== Qt.MouseFocusReason))
        delay: 500
        width: Math.min(360, implicitWidth)
        contentItem: Label { text: helpTip.text; font: helpTip.font; color: helpTip.palette.toolTipText; wrapMode: Text.Wrap; textFormat: Text.PlainText }
    }
}

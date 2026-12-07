import QtQuick
import QtQuick.Shapes

Item {
    id: spinner
    property bool running: false
    property color color: "#5489bd"
    implicitWidth: 24
    implicitHeight: 24
    visible: running

    Item {
        id: ring
        anchors.centerIn: parent
        width: Math.max(2, Math.min(22, spinner.width - 4, spinner.height - 4))
        height: width
        transformOrigin: Item.Center
        Rectangle {
            anchors.fill: parent
            radius: width / 2
            color: "transparent"
            border.width: 2
            border.color: spinner.color
            opacity: 0.25
        }
        Shape {
            anchors.fill: parent
            ShapePath {
                strokeColor: spinner.color
                strokeWidth: 2
                fillColor: "transparent"
                capStyle: ShapePath.RoundCap
                PathAngleArc {
                    centerX: ring.width / 2
                    centerY: ring.height / 2
                    radiusX: ring.width / 2 - 1
                    radiusY: radiusX
                    startAngle: -90
                    sweepAngle: 105
                }
            }
        }
        RotationAnimator on rotation {
            from: 0
            to: 360
            duration: 850
            loops: Animation.Infinite
            running: spinner.visible && spinner.running
        }
    }
}

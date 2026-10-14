import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: pane
    property bool dark: true
    property string destination: "download"
    Connections {
        target: browser
        function onChanged() { site.currentIndex = site.model.indexOf(browser.site) }
    }
    spacing: 10
    Dialog {
        id: filtersDialog; objectName: "hanimeFiltersDialog"
        parent: Overlay.overlay; anchors.centerIn: parent
        title: i18n.strings.hanime_filter_title; modal: true
        width: Math.min(850, parent.width - 40); height: Math.min(650, parent.height - 40)
        onOpened: { browser.openFilters(); filtersForm.restore() }
        onRejected: browser.cancelFilters()
        contentItem: HanimeFilters { id: filtersForm }
        footer: DialogButtonBox {
            Button { text: i18n.strings.hanime_filter_apply; DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole }
            Button { text: i18n.strings.st_calendar_cancel; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
            onAccepted: { browser.applyFilters(filtersForm.values()); filtersDialog.close() }
            onRejected: filtersDialog.reject()
        }
    }
    Dialog {
        id: tagsDialog; objectName: "jableTagsDialog"
        parent: Overlay.overlay; anchors.centerIn: parent
        title: i18n.strings.sidebar_title; modal: true
        width: Math.min(650, parent.width - 40); height: Math.min(600, parent.height - 40)
        onOpened: browser.filterJableTags(jableSearch.text)
        contentItem: ColumnLayout {
            TextField { id: jableSearch; placeholderText: i18n.strings.search_placeholder; Layout.fillWidth: true; onTextChanged: browser.filterJableTags(text) }
            ListView {
                id: jableTags; Layout.fillHeight: true; Layout.fillWidth: true; clip: true; reuseItems: true
                model: browser.jableTags
                ScrollBar.vertical: ScrollBar {}
                delegate: ItemDelegate {
                    required property int index
                    required property string label
                    required property string group
                    width: jableTags.width - 12
                    text: (i18n.tagGroups[group] || group) + " / " + label
                    onClicked: { browser.chooseJableTag(index); tagsDialog.close() }
                }
            }
        }
    }
    RowLayout {
        ComboBox { id: site; model: ["JableTV", "MissAV", "SupJav", "Hanime1"]; onActivated: browser.loadSite(currentText) }
        ComboBox {
            id: category; Layout.preferredWidth: 220
            model: browser.categories; textRole: "name"
            enabled: !browser.loading && count > 0
            onActivated: browser.chooseCategory(currentIndex)
        }
        TextField { id: query; placeholderText: i18n.strings.search_placeholder; Layout.fillWidth: true; onAccepted: browser.search(text) }
        Button { text: i18n.strings.search_btn; onClicked: browser.search(query.text) }
        Button { text: i18n.strings.qt_load_site; onClicked: browser.loadSite(site.currentText) }
        Button { text: i18n.strings.sidebar_title; visible: site.currentText === "JableTV"; onClicked: tagsDialog.open() }
        Button { text: browser.filtersActive ? i18n.strings.hanime_filter_active : i18n.strings.hanime_filter_button; visible: site.currentText === "Hanime1"; onClicked: filtersDialog.open() }
    }
    RowLayout {
        enabled: !browser.loading
        Button { text: i18n.strings.select_all_btn; onClicked: browser.selectAll(true) }
        Button { text: i18n.strings.qt_deselect_visible; onClicked: browser.selectAll(false) }
        Button { text: i18n.strings.add_to_queue; enabled: controller.ready && !controller.closing; onClicked: browser.queueSelected(pane.destination) }
        Label { visible: browser.filtersActive; text: i18n.strings.hanime_filter_result; Layout.fillWidth: true; elide: Text.ElideRight }
    }
    RowLayout {
        Button { text: i18n.strings.prev_page; enabled: browser.page > 1 && !browser.loading; onClicked: browser.turnPage(-1) }
        Label { text: i18n.strings.page_n.replace("{n}", browser.page); color: pane.dark ? "white" : "#202430" }
        Button { objectName: "nextPageButton"; text: i18n.strings.next_page; enabled: !browser.loading && browser.hasNext; onClicked: browser.turnPage(1) }
        TextField { id: jump; objectName: "jumpPageInput"; Layout.preferredWidth: 70; validator: IntValidator { bottom: 1; top: 1000000 } onAccepted: if (acceptableInput) { browser.jumpPage(Number(text)); clear() } }
        Button { objectName: "jumpPageButton"; text: i18n.strings.qt_go_page; enabled: jump.acceptableInput && !browser.loading; onClicked: { browser.jumpPage(Number(jump.text)); jump.clear() } }
        BusyIndicator { running: browser.loading; visible: running; Layout.preferredWidth: 30; Layout.preferredHeight: 30 }
        Item { Layout.fillWidth: true }
        Button { text: i18n.strings.download_selected; enabled: controller.ready && !controller.closing && !browser.loading; onClicked: browser.downloadSelected(pane.destination) }
    }
    GridView {
        id: cards; objectName: "browseCards"
        Layout.fillWidth: true; Layout.fillHeight: true
        clip: true; model: videos; reuseItems: true
        cellWidth: width / (width >= 1450 ? 4 : width >= 1050 ? 3 : 2)
        cellHeight: 285
        ScrollBar.vertical: ScrollBar {}
        Label {
            anchors.centerIn: parent
            visible: cards.count === 0 && !browser.loading
            text: i18n.strings.qt_empty_browse
            color: "#8490a5"
        }
        delegate: Item {
            required property int index
            required property string title
            required property string url
            required property string duration
            required property string imageSource
            required property bool selected
            required property string versionBadge
            width: cards.cellWidth; height: cards.cellHeight
            Rectangle {
                anchors.fill: parent; anchors.margins: 8; radius: 8
                color: pane.dark ? "#252b39" : "white"
                border.color: selected ? "#4da6ff" : "transparent"; border.width: 2
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 12
                    Image { source: imageSource; asynchronous: true; fillMode: Image.PreserveAspectFit; Layout.fillWidth: true; Layout.preferredHeight: 165 }
                    Label { text: title; textFormat: Text.PlainText; color: pane.dark ? "white" : "#202430"; Layout.fillWidth: true; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight }
                    RowLayout {
                        Label {
                            visible: versionBadge !== ""
                            text: versionBadge === "uncensored" ? i18n.strings.qt_badge_uncensored : i18n.strings.qt_badge_chinese
                            color: versionBadge === "uncensored" ? "#ed916c" : "#4da6ff"
                        }
                        Label { text: duration; textFormat: Text.PlainText; color: "#8490a5"; Layout.fillWidth: true }
                        CheckBox { text: i18n.strings.select; checked: selected; onClicked: browser.select(index, checked) }
                        Button { text: i18n.strings.open_btn; onClicked: Qt.openUrlExternally(url) }
                    }
                }
            }
        }
    }
}

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: pane
    property bool dark: true
    property string destination: "download"
    property bool syncing: false
    function syncFilters() {
        syncing = true
        site.currentIndex = site.model.indexOf(browser.site)
        category.currentIndex = browser.categoryIndex
        query.text = browser.query
        syncing = false
    }
    Component.onCompleted: syncFilters()
    Connections {
        target: browser
        function onChanged() { pane.syncFilters() }
    }
    spacing: 6
    SelectionReview { id: selectionReview; destination: pane.destination }
    Dialog {
        id: filtersDialog; objectName: "hanimeFiltersDialog"
        parent: Overlay.overlay; anchors.centerIn: parent
        title: i18n.strings.hanime_filter_title; modal: true
        width: Math.min(850, parent.width - 40); height: Math.min(650, parent.height - 40)
        onOpened: { browser.openFilters(); filtersForm.restore() }
        onRejected: browser.cancelFilters()
        contentItem: ColumnLayout {
            RowLayout {
                visible: browser.catalogLoading
                BusyIndicator { running: browser.catalogLoading; palette.dark: palette.highlight; Layout.preferredWidth: 28; Layout.preferredHeight: 28 }
                Label { text: i18n.strings.qt_catalog_loading; Layout.fillWidth: true; wrapMode: Text.Wrap }
            }
            HanimeFilters { id: filtersForm; Layout.fillWidth: true; Layout.fillHeight: true }
        }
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
        objectName: "browseFiltersBar"
        Layout.fillWidth: true; spacing: 8
        ComboBox {
            id: site; objectName: "browseSiteChoice"; Layout.preferredWidth: 110
            palette.dark: palette.buttonText; model: browser.siteNames
            Accessible.name: i18n.strings.qt_browse_site
            ToolTip.visible: hovered; ToolTip.text: i18n.strings.qt_browse_site
            onActivated: browser.loadSite(currentText)
        }
        ComboBox {
            id: category; objectName: "browseCategoryChoice"; Layout.preferredWidth: 155
            palette.dark: palette.buttonText; model: browser.categories; textRole: "name"
            Accessible.name: i18n.strings.qt_browse_category
            ToolTip.visible: hovered; ToolTip.text: i18n.strings.qt_browse_category + ": " + displayText
            displayText: currentIndex >= 0 ? currentText : browser.query ? i18n.strings.qt_browse_site_search : count > 0 ? i18n.strings.qt_browse_all_categories : i18n.strings.qt_browse_no_categories
            enabled: !browser.loading && count > 0
            onActivated: browser.chooseCategory(currentIndex)
        }
        TextField {
            id: query; objectName: "browseSearchInput"
            Layout.fillWidth: true; Layout.minimumWidth: 100; Layout.maximumWidth: 280
            placeholderText: i18n.strings.search_placeholder
            enabled: !browser.loading; onAccepted: browser.search(text)
        }
        ActionButton { objectName: "browseSearchButton"; text: i18n.strings.search_btn; helpText: text; enabled: !browser.loading; onClicked: browser.search(query.text) }
        ActionButton { objectName: "browseRefreshButton"; text: i18n.strings.qt_refresh; helpText: text; enabled: !browser.loading; onClicked: browser.refresh() }
        ActionButton { text: i18n.strings.sidebar_title; helpText: text; visible: site.currentText === "JableTV"; onClicked: tagsDialog.open() }
        ActionButton { text: browser.filtersActive ? i18n.strings.hanime_filter_active : i18n.strings.hanime_filter_button; helpText: text; visible: site.currentText === "Hanime1"; onClicked: filtersDialog.open() }
        Item { Layout.fillWidth: true; Layout.minimumWidth: 0 }
    }
    RowLayout {
        Layout.fillWidth: true
        BusyIndicator { objectName: "browseLoadingIndicator"; running: browser.loading; visible: running; padding: 2; palette.dark: palette.highlight; Layout.preferredWidth: 32; Layout.preferredHeight: 32 }
        Label {
            objectName: "browseLoadStatus"; Layout.fillWidth: true; Layout.minimumWidth: 0
            elide: Text.ElideRight; textFormat: Text.PlainText
            text: browser.loading ? i18n.strings.qt_browse_loading.replace("{site}", browser.site).replace("{page}", browser.requestedPage).replace("{seconds}", browser.elapsedSeconds)
                  : browser.status === "error" ? i18n.strings.qt_browse_failed.replace("{error}", browser.loadError)
                  : browser.status === "empty" ? i18n.strings.qt_browse_empty
                  : browser.status === "end" ? i18n.strings.qt_browse_end
                  : browser.status === "success" ? i18n.strings.qt_browse_loaded.replace("{n}", cards.count) : i18n.strings.qt_browse_idle
            HoverHandler { id: statusHover }
            ToolTip.visible: statusHover.hovered; ToolTip.text: text
        }
        Button { objectName: "browseRetryButton"; visible: browser.status === "error"; text: i18n.strings.retry_short; onClicked: browser.retryLoad() }
    }
    ColumnLayout {
        objectName: "browseFeedback"
        visible: browser.selectionMessage.length > 0 || controller.summary.length > 0
        Layout.fillWidth: true; Layout.minimumHeight: implicitHeight; spacing: 4
        Label {
            objectName: "browseSelectionMessage"; visible: browser.selectionMessage.length > 0
            text: browser.selectionMessage; textFormat: Text.PlainText; wrapMode: Text.Wrap
            Layout.fillWidth: true; Layout.minimumHeight: implicitHeight
        }
        Label {
            objectName: "browseQueueSummary"; visible: controller.summary.length > 0
            text: controller.summary; textFormat: Text.PlainText; wrapMode: Text.Wrap
            Layout.fillWidth: true; Layout.minimumHeight: implicitHeight
        }
    }
    GridView {
        id: cards; objectName: "browseCards"
        Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumHeight: 0
        clip: true; model: videos; reuseItems: true
        cellWidth: width / (width >= 1450 ? 4 : width >= 1050 ? 3 : 2)
        cellHeight: Math.min(285, Math.max(210, height))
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
                    Image { id: cover; source: imageSource; asynchronous: true; fillMode: Image.PreserveAspectFit; Layout.fillWidth: true; Layout.preferredHeight: Math.max(70, cards.cellHeight - 120) }
                    Label { visible: cover.status === Image.Loading; text: i18n.strings.qt_cover_loading; font.pixelSize: 12; Layout.fillWidth: true }
                    Label { text: title; textFormat: Text.PlainText; color: pane.dark ? "white" : "#202430"; Layout.fillWidth: true; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight }
                    RowLayout {
                        Label {
                            visible: versionBadge !== ""
                            text: versionBadge === "uncensored" ? i18n.strings.qt_badge_uncensored : i18n.strings.qt_badge_chinese
                            color: versionBadge === "uncensored" ? "#ed916c" : "#4da6ff"
                        }
                        Label { text: duration; textFormat: Text.PlainText; color: "#8490a5"; Layout.fillWidth: true }
                        CheckBox { text: i18n.strings.select; checked: selected; onClicked: browser.select(index, checked) }
                        Button { text: i18n.strings.preview_browser; onClicked: browser.preview(url); ToolTip.visible: hovered; ToolTip.text: i18n.strings.preview_opened }
                    }
                }
            }
        }
    }
    RowLayout {
        objectName: "browseActionsBar"
        Layout.fillWidth: true; spacing: 8
        ActionButton { objectName: "previousPageButton"; text: "‹"; Layout.preferredWidth: 40; Accessible.name: i18n.strings.prev_page; helpText: i18n.strings.prev_page; enabled: browser.page > 1 && !browser.loading; onClicked: browser.turnPage(-1) }
        Label { text: i18n.strings.page_n.replace("{n}", browser.page) }
        ActionButton { objectName: "nextPageButton"; text: "›"; Layout.preferredWidth: 40; Accessible.name: i18n.strings.next_page; helpText: i18n.strings.next_page; enabled: !browser.loading && browser.hasNext; onClicked: browser.turnPage(1) }
        TextField { id: jump; objectName: "jumpPageInput"; Layout.preferredWidth: 64; Accessible.name: i18n.strings.qt_go_page; validator: IntValidator { bottom: 1; top: 1000000 } onAccepted: if (acceptableInput) { browser.jumpPage(Number(text)); clear() } }
        Button { objectName: "jumpPageButton"; text: i18n.strings.qt_go_page; enabled: jump.acceptableInput && !browser.loading; onClicked: { browser.jumpPage(Number(jump.text)); jump.clear() } }
        Item { Layout.fillWidth: true; Layout.minimumWidth: 0 }
        BusyIndicator { running: browser.scanning; visible: running; Layout.preferredWidth: 24; Layout.preferredHeight: 24 }
        Button { objectName: "cancelSelectionScanButton"; text: i18n.strings.selection_preview_cancel; visible: browser.scanning; onClicked: browser.cancelSelectionScan() }
        Label { objectName: "browseSelectedCount"; text: i18n.strings.qt_selected_tasks.replace("{n}", browser.selectedCount) }
        Button {
            id: selectionButton; objectName: "browseSelectionMenuButton"
            text: i18n.strings.select + " ▾"
            onClicked: selectionMenu.popup()
            Menu {
                id: selectionMenu; objectName: "browseSelectionMenu"
                y: -height
                MenuItem { objectName: "selectVisibleMenuItem"; text: i18n.strings.select_all_btn; enabled: !browser.loading && !browser.scanning; onTriggered: browser.selectAll(true) }
                MenuItem { objectName: "deselectVisibleMenuItem"; text: i18n.strings.qt_deselect_visible; enabled: !browser.loading && !browser.scanning; onTriggered: browser.selectAll(false) }
                MenuSeparator {}
                MenuItem { objectName: "selectAllResultsMenuItem"; text: i18n.strings.select_all_results_btn; enabled: !browser.loading && !browser.scanning; onTriggered: browser.selectAllResults() }
                MenuItem { objectName: "clearSelectionMenuItem"; text: i18n.strings.clear_selection_btn; enabled: !browser.scanning && browser.selectedCount > 0; onTriggered: browser.clearSelection() }
            }
        }
        Button { objectName: "reviewSelectionButton"; text: i18n.strings.review_selected_btn; highlighted: true; enabled: controller.ready && !controller.closing && !browser.scanning && browser.selectedCount > 0; onClicked: selectionReview.open() }
    }

}

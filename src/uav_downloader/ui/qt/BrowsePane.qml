import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Shapes

ColumnLayout {
    id: pane
    signal tasksRequested(string url)
    signal creatorListRequested(string url, string action)
    signal creatorTrackingRequested(string url)
    signal categoryTrackingRequested()
    property bool creatorListsAvailable: false
    property bool creatorListsBusy: false
    property string creatorFeedback: ""
    property int creatorEditListing: -1
    property bool dark: true
    readonly property bool canSubmit: controller.ready && !controller.closing
                                      && !browser.loading && !browser.scanning
                                      && !controller.submittingBatch && browser.selectedCount > 0
    property string destination: "download"
    property bool syncing: false
    property real refreshScroll: -1
    readonly property var previousPicks: browser.previousPicks
    function focusSearch() { query.forceActiveFocus(Qt.ShortcutFocusReason) }

    component CoverBadge: Label {
        id: badge
        property color fill: "#d0151c28"
        textFormat: Text.PlainText
        padding: 3; leftPadding: 6; rightPadding: 6
        color: "white"
        background: Rectangle { radius: 3; color: badge.fill }
    }

    function beginCreatorEdit() {
        creatorFeedbackTimer.stop()
        creatorEditListing = browser.listingRevision
        creatorFeedback = i18n.strings.sub_browse_identifying
    }

    function finishCreatorEdit(result) {
        if (result.error) creatorFeedback = result.error
        else if (!result.name) creatorFeedback = i18n.strings.sub_browse_unverified
        else {
            const message = result.removal
                ? result.removed ? "sub_browse_removed" : "sub_browse_not_listed"
                : result.previous === result.list ? "sub_browse_already_listed" : "sub_browse_listed"
            creatorFeedback = i18n.strings[message].replace("{name}", result.name)
                .replace("{list}", i18n.strings["sub_" + (result.removal ? result.previous : result.list)] || "")
            if (result.previous !== result.list && creatorEditListing === browser.listingRevision)
                refreshAfterCreatorEdit()
        }
        creatorFeedbackTimer.restart()
    }

    function refreshAfterCreatorEdit() {
        if (!pane.visible || browser.site !== "Hanime1" || browser.loading
                || !settings.values.browse_refresh_after_creator_edit) return
        refreshScroll = Math.max(0, cards.contentY - cards.originY)
        browser.refresh()
    }

    function openCreatorMenu(url, membership, creatorName, position) {
        if (!creatorListsAvailable || browser.site !== "Hanime1" || browser.loading) return
        creatorMenu.workUrl = url
        creatorMenu.membership = membership
        creatorMenu.creatorKnown = !!creatorName
        creatorMenu.popup(Overlay.overlay, position)
    }
    function syncFilters() {
        syncing = true
        syncSiteChoice()
        category.currentIndex = browser.categoryIndex
        query.text = browser.query
        syncing = false
    }
    function syncSiteChoice() { site.currentIndex = site.model.indexOf(browser.site) }
    Component.onCompleted: syncFilters()
    Connections {
        target: browser
        function onChanged() {
            pane.syncFilters()
            if (!browser.loading) Qt.callLater(cards.requestVisibleBadges)
            if (pane.refreshScroll < 0 || browser.loading) return
            const offset = pane.refreshScroll
            pane.refreshScroll = -1
            cards.forceLayout()
            cards.contentY = cards.originY + Math.min(offset, Math.max(0, cards.contentHeight - cards.height))
        }
    }
    spacing: 6
    SelectionReview { id: selectionReview; destination: pane.destination }
    Dialog {
        id: connectionDetails
        objectName: "browseConnectionDetails"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(610, parent.width - 32)
        modal: true
        title: i18n.strings.qt_hanime_diagnostic
        property bool copied: false
        onOpened: copied = false
        contentItem: Label {
            objectName: "browseConnectionReport"
            text: browser.loadDiagnosticText
            textFormat: Text.PlainText
            wrapMode: Text.WrapAnywhere
        }
        footer: DialogButtonBox {
            Button {
                objectName: "browseCopyConnectionReport"
                text: connectionDetails.copied ? i18n.strings.qt_hanime_diagnostic_copied : i18n.strings.qt_hanime_copy_diagnostic
                onClicked: {
                    browser.copyLoadDiagnostic()
                    connectionDetails.copied = true
                }
            }
            Button { text: i18n.strings.sub_dialog_close; onClicked: connectionDetails.close() }
        }
    }
    Dialog {
        id: previousPicksDialog
        objectName: "previousPicksDialog"
        title: i18n.strings.qt_browse_draft_title
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true
        width: Math.min(660, parent.width - 40)
        height: Math.min(430, parent.height - 40)
        readonly property int available: pane.previousPicks.filter(pick => pick.available).length
        contentItem: ColumnLayout {
            Label {
                text: i18n.strings.qt_browse_draft_review
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
            ListView {
                id: previousPickList
                model: pane.previousPicks
                Layout.fillWidth: true; Layout.fillHeight: true
                clip: true
                ScrollBar.vertical: ScrollBar {}
                delegate: Label {
                    required property var modelData
                    width: previousPickList.width - 16
                    padding: 6
                    textFormat: Text.PlainText
                    wrapMode: Text.WrapAnywhere
                    text: (modelData.title ? modelData.title + "\n" : "") + modelData.url
                        + (modelData.available ? "" : " · " + i18n.strings.qt_browse_draft_invalid)
                    ToolTip.text: modelData.url
                    ToolTip.visible: hovered && modelData.available
                    property bool hovered: pickHover.hovered
                    HoverHandler { id: pickHover }
                }
            }
        }
        footer: DialogButtonBox {
            Button {
                objectName: "restorePreviousPicksButton"
                text: i18n.strings.qt_browse_draft_restore
                enabled: previousPicksDialog.available > 0 && !browser.scanning
                onClicked: {
                    browser.restorePreviousPicks()
                    previousPicksDialog.close()
                }
            }
            Button {
                objectName: "discardPreviousPicksButton"
                text: i18n.strings.qt_browse_draft_discard
                onClicked: {
                    browser.discardPreviousPicks()
                    previousPicksDialog.close()
                }
            }
            Button { text: i18n.strings.qt_return_to_view; onClicked: previousPicksDialog.close() }
        }
    }
    RowLayout {
        Layout.fillWidth: true
        visible: pane.previousPicks.length > 0 || browser.previousPicksUnreadable
        Label {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: browser.previousPicksUnreadable ? i18n.strings.qt_browse_draft_read_failed
                  : i18n.strings.qt_browse_draft_count.replace("{count}", pane.previousPicks.length)
        }
        Button {
            objectName: "continuePreviousPicksButton"
            visible: pane.previousPicks.length > 0
            text: i18n.strings.qt_browse_draft_title
            onClicked: previousPicksDialog.open()
        }
    }
    Timer { id: creatorFeedbackTimer; interval: 8000; onTriggered: pane.creatorFeedback = "" }
    Menu {
        id: creatorMenu
        objectName: "browseCreatorMenu"
        property string workUrl: ""
        property string membership: ""
        property bool creatorKnown: false
        popupType: Popup.Item
        MenuItem {
            objectName: "browseTrackAuthor"
            text: i18n.strings.sub_browse_review_follow
            enabled: !pane.creatorListsBusy && !browser.loading
            onTriggered: pane.creatorTrackingRequested(creatorMenu.workUrl)
        }
        MenuItem {
            objectName: "browseCreatorAllow"
            readonly property bool removing: creatorMenu.membership === "white"
            text: i18n.strings[removing ? "sub_browse_remove_white"
                               : creatorMenu.membership === "black" ? "sub_move_white" : "sub_browse_add_white"]
            enabled: !pane.creatorListsBusy && !browser.loading
            onTriggered: pane.creatorListRequested(creatorMenu.workUrl, removing ? "remove_white" : "white")
        }
        MenuItem {
            objectName: "browseCreatorBlock"
            readonly property bool removing: creatorMenu.membership === "black"
            text: i18n.strings[removing ? "sub_browse_remove_black"
                               : creatorMenu.membership === "white" ? "sub_move_black" : "sub_browse_add_black"]
            enabled: !pane.creatorListsBusy && !browser.loading
            onTriggered: pane.creatorListRequested(creatorMenu.workUrl, removing ? "remove_black" : "black")
        }
        MenuItem {
            objectName: "browseCreatorRemove"
            visible: !creatorMenu.creatorKnown && !creatorMenu.membership
            height: visible ? implicitHeight : 0
            text: i18n.strings.sub_browse_remove_unknown
            enabled: visible && !pane.creatorListsBusy && !browser.loading
            onTriggered: pane.creatorListRequested(creatorMenu.workUrl, "remove")
        }
    }
    Dialog {
        id: pornhubDialog; objectName: "pornhubFiltersDialog"
        parent: Overlay.overlay; anchors.centerIn: parent
        title: "Pornhub · " + i18n.strings.hanime_filter_button
        modal: true; width: Math.min(560, parent.width - 40)
        property var draft: ({})
        onOpened: draft = Object.assign({}, browser.pornhubFilters)
        contentItem: ColumnLayout {
            Repeater {
                model: [{key: "o", label: i18n.strings.hanime_filter_sort},
                        {key: "t", label: i18n.strings.hanime_filter_date},
                        {key: "duration", label: i18n.strings.hanime_filter_duration},
                        {key: "hd", label: "HD"}]
                delegate: RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    Label { text: modelData.label; Layout.preferredWidth: 130 }
                    ComboBox {
                        objectName: "pornhubFilter_" + modelData.key
                        Layout.fillWidth: true
                        model: browser.pornhubFilterCatalog[modelData.key]
                        textRole: "label"; valueRole: "value"
                        currentIndex: Math.max(0, model.findIndex(row => row.value === (pornhubDialog.draft[modelData.key] || "")))
                        onActivated: {
                            const values = Object.assign({}, pornhubDialog.draft)
                            values[modelData.key] = currentValue
                            pornhubDialog.draft = values
                        }
                    }
                }
            }
            Button { text: i18n.strings.hanime_filter_reset; onClicked: pornhubDialog.draft = ({}) }
        }
        footer: DialogButtonBox {
            Button { text: i18n.strings.hanime_filter_apply; DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole }
            Button { text: i18n.strings.st_calendar_cancel; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
            onAccepted: { browser.applyPornhubFilters(pornhubDialog.draft); pornhubDialog.close() }
            onRejected: pornhubDialog.reject()
        }
    }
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
                LoadingSpinner { running: browser.catalogLoading; color: palette.highlight; Layout.preferredWidth: 28; Layout.preferredHeight: 28 }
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
            onModelChanged: pane.syncSiteChoice()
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
            ToolTip.visible: hovered
            ToolTip.text: placeholderText + " · Ctrl+F"
            enabled: !browser.loading; onAccepted: browser.search(text)
        }
        ActionButton { objectName: "browseSearchButton"; text: i18n.strings.search_btn; helpText: text; enabled: !browser.loading; onClicked: browser.search(query.text) }
        ActionButton { objectName: "browseRefreshButton"; text: i18n.strings.qt_refresh; helpText: text; enabled: !browser.loading; onClicked: browser.refresh() }
        ActionButton { text: i18n.strings.sidebar_title; helpText: text; visible: site.currentText === "JableTV"; onClicked: tagsDialog.open() }
        ActionButton { text: browser.filtersActive ? i18n.strings.hanime_filter_active : i18n.strings.hanime_filter_button; helpText: text; visible: site.currentText === "Hanime1"; onClicked: filtersDialog.open() }
        ActionButton { objectName: "pornhubFilterButton"; text: browser.filtersActive ? i18n.strings.hanime_filter_active : i18n.strings.hanime_filter_button; helpText: text; visible: site.currentText === "Pornhub"; onClicked: pornhubDialog.open() }
        Item { Layout.fillWidth: true; Layout.minimumWidth: 0 }
    }
    Dialog {
        id: trackingUnavailable
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(460, parent.width - 32)
        height: 210
        modal: true
        title: i18n.strings.qt_track_category
        standardButtons: Dialog.Ok
        contentItem: Label {
            text: i18n.strings.qt_track_category_unavailable
            wrapMode: Text.Wrap
        }
    }
    RowLayout {
        Layout.fillWidth: true
        Layout.minimumHeight: 32
        Layout.preferredHeight: 32
        LoadingSpinner { objectName: "browseLoadingIndicator"; running: browser.loading; color: palette.highlight; Layout.preferredWidth: 32; Layout.preferredHeight: 32 }
        Label {
            objectName: "browseLoadStatus"; Layout.fillWidth: true; Layout.minimumWidth: 0
            visible: !creatorFeedbackLabel.visible || browser.status === "error"
            elide: Text.ElideRight; textFormat: Text.PlainText
            text: browser.loading ? i18n.strings.qt_browse_loading.replace("{site}", browser.site).replace("{page}", browser.requestedPage).replace("{seconds}", browser.elapsedSeconds)
                  : browser.status === "error" ? i18n.strings.qt_browse_failed.replace("{error}", browser.loadError)
                  : browser.status === "empty" ? i18n.strings.qt_browse_empty
                  : browser.status === "end" ? i18n.strings.qt_browse_end
                  : browser.status === "success" ? i18n.strings.qt_browse_loaded.replace("{n}", cards.count) : i18n.strings.qt_browse_idle
            HoverHandler { id: statusHover }
            ToolTip.visible: statusHover.hovered; ToolTip.text: text
        }
        Label {
            id: creatorFeedbackLabel
            objectName: "browseCreatorFeedback"
            Layout.fillWidth: true; Layout.minimumWidth: 0
            visible: !!pane.creatorFeedback && browser.site === "Hanime1" && browser.status !== "error"
            text: pane.creatorFeedback
            textFormat: Text.PlainText
            elide: Text.ElideRight
            ToolTip.visible: feedbackHover.hovered
            ToolTip.text: text
            HoverHandler { id: feedbackHover }
        }
        Button { objectName: "browseRetryButton"; Layout.preferredHeight: 32; visible: browser.status === "error"; text: i18n.strings.retry_short; onClicked: browser.retryLoad() }
        Button {
            objectName: "browseOpenConnectionDetails"
            Layout.preferredHeight: 32
            visible: browser.status === "error" && !!browser.loadDiagnostic.reason
            text: i18n.strings.qt_hanime_diagnostic
            onClicked: connectionDetails.open()
        }
        ActionButton {
            objectName: "browseFollowSelected"
            visible: pane.creatorListsAvailable && browser.site === "Hanime1" && browser.selectedCount === 1
            text: i18n.strings.qt_track_author
            helpText: text
            Layout.preferredHeight: 32
            enabled: !pane.creatorListsBusy && !browser.loading
            onClicked: pane.creatorTrackingRequested(browser.selection[0].url)
        }
        ActionButton {
            objectName: "browseTrackCategory"
            text: i18n.strings.qt_track_category
            helpText: browser.watchTarget.id ? text : i18n.strings.qt_track_category_unavailable
            Layout.preferredHeight: 32
            enabled: !browser.loading
            onClicked: {
                if (browser.watchTarget.id) pane.categoryTrackingRequested()
                else trackingUnavailable.open()
            }
        }
    }
    ColumnLayout {
        objectName: "browseFeedback"
        visible: browser.scanning || controller.submittingBatch || browser.selectionMessage.length > 0 || controller.summary.length > 0
        Layout.fillWidth: true; Layout.minimumHeight: implicitHeight; spacing: 4
        RowLayout {
            visible: browser.scanning || controller.submittingBatch
            Layout.fillWidth: true
            LoadingSpinner {
                objectName: "browseOperationSpinner"
                running: parent.visible
                color: palette.highlight
            }
            Label {
                objectName: "browseOperationStatus"
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: {
                    if (controller.submittingBatch) {
                        const checks = controller.batchProgress
                        return checks.length ? i18n.strings.qt_browse_submit_checking.replace("{done}", checks[0])
                            .replace("{total}", checks[1]) : i18n.strings.qt_browse_submitting
                    }
                    const progress = browser.selectionProgress
                    if (progress[0] === "checking")
                        return i18n.strings.qt_browse_select_checking.replace("{done}", progress[1]).replace("{total}", progress[2])
                    if (progress[0] === "pages" && progress[1])
                        return i18n.strings.qt_browse_select_pages.replace("{page}", progress[1]).replace("{count}", progress[2])
                    return i18n.strings.qt_browse_select_scanning
                }
            }
        }
        Label {
            objectName: "browseSelectionMessage"; visible: browser.selectionMessage.length > 0
            text: browser.selectionMessage; textFormat: Text.PlainText; wrapMode: Text.Wrap
            Layout.fillWidth: true; Layout.minimumHeight: implicitHeight
        }
        RowLayout {
            visible: controller.summary.length > 0
            Layout.fillWidth: true
            Label {
                objectName: "browseQueueSummary"
                text: controller.summary; textFormat: Text.PlainText; wrapMode: Text.Wrap
                Layout.fillWidth: true; Layout.minimumHeight: implicitHeight
            }
            ActionButton {
                objectName: "browseViewTasksButton"
                text: i18n.strings.qt_view_tasks
                onClicked: pane.tasksRequested("")
            }
            ActionButton {
                objectName: "browseViewDuplicateButton"
                visible: controller.duplicateUrl.length > 0
                text: i18n.strings.qt_view_duplicate
                helpText: controller.duplicateUrl
                onClicked: pane.tasksRequested(controller.duplicateUrl)
            }
        }
    }
    GridView {
        id: cards; objectName: "browseCards"
        Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumHeight: 0
        clip: true; model: videos; reuseItems: true
        readonly property int columns: Math.max(1, Math.floor(width / 300))
        readonly property int gap: 10
        cellWidth: width / columns
        cellHeight: Math.ceil(Math.max(0, cellWidth - gap) * 9 / 16) + gap
        function requestVisibleBadges() {
            if (!visible || browser.loading || browser.site !== "Hanime1" || cellWidth <= 0) return
            const first = Math.max(0, Math.floor((contentY - originY) / cellHeight) * columns)
            browser.requestBadges(first, first + columns * (Math.ceil(height / cellHeight) + 1))
        }
        onContentYChanged: requestVisibleBadges()
        onCellHeightChanged: Qt.callLater(requestVisibleBadges)
        onHeightChanged: Qt.callLater(requestVisibleBadges)
        onVisibleChanged: if (visible) Qt.callLater(requestVisibleBadges)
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
            required property bool downloaded
            required property bool localLinked
            required property bool downloadIncomplete
            required property bool downloadQueued
            required property string creatorMark
            required property string creatorName
            width: cards.cellWidth; height: cards.cellHeight
            Control {
                id: card
                readonly property bool hasDownloadStatus: downloaded || downloadQueued || localLinked
                readonly property bool hasStatus: hasDownloadStatus || creatorMark === "white" || creatorMark === "black"
                readonly property int cornerRadius: 7
                readonly property color statusColor: hasDownloadStatus ? (pane.dark ? "#6ccf9d" : "#257450")
                    : creatorMark === "black" ? (pane.dark ? "#e7808a" : "#9d3e4b")
                    : creatorMark === "white" ? (pane.dark ? "#baa0f1" : "#7653a8") : "transparent"
                readonly property color selectionColor: pane.dark ? "#58b0ff" : "#287abb"
                readonly property string downloadStatus: downloaded ? i18n.strings.sub_downloaded
                    : downloadQueued ? i18n.strings.qt_browse_download_queued
                    : localLinked ? i18n.strings.sub_local_linked
                    : downloadIncomplete ? i18n.strings.qt_browse_download_incomplete : ""
                readonly property string downloadHelp: downloaded ? i18n.strings.qt_browse_downloaded_before_help
                    : downloadQueued ? i18n.strings.qt_browse_download_queued_help : ""
                objectName: "browseCard-" + url
                anchors.fill: parent; anchors.margins: cards.gap / 2
                activeFocusOnTab: true
                Accessible.role: Accessible.CheckBox
                Accessible.name: title
                Accessible.description: (creatorName ? i18n.strings.sub_creator_badge.replace("{name}", creatorName) + " · " : "")
                    + (card.downloadStatus ? card.downloadStatus + " · " : "")
                    + i18n.strings.qt_browse_card_help
                Accessible.checked: selected
                Accessible.onPressAction: browser.select(index, !selected)
                Keys.onSpacePressed: browser.select(index, !selected)
                Keys.onReturnPressed: browser.preview(url)
                Keys.onPressed: function(event) {
                    if (event.key === Qt.Key_Menu || (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier))) {
                        pane.openCreatorMenu(url, creatorMark, creatorName, card.mapToItem(Overlay.overlay, card.width / 2, card.height / 2))
                        event.accepted = true
                    }
                }
                TapHandler {
                    enabled: pane.creatorListsAvailable && browser.site === "Hanime1"
                    acceptedButtons: Qt.RightButton
                    onTapped: function(point) {
                        pane.openCreatorMenu(url, creatorMark, creatorName, card.mapToItem(Overlay.overlay, point.position))
                    }
                }
                TapHandler {
                    property string firstTapUrl: ""
                    property bool selectedBeforeTap: false
                    gesturePolicy: TapHandler.DragThreshold
                    acceptedButtons: Qt.LeftButton
                    onSingleTapped: {
                        firstTapUrl = url
                        selectedBeforeTap = selected
                        card.forceActiveFocus(Qt.MouseFocusReason)
                        // Qt does not update the reason when this control already has focus.
                        card.focusReason = Qt.MouseFocusReason
                        browser.select(index, !selected)
                    }
                    onDoubleTapped: {
                        if (firstTapUrl !== url) return
                        firstTapUrl = ""
                        // The first click already gave immediate feedback.
                        browser.select(index, selectedBeforeTap)
                        browser.preview(url)
                    }
                }
                Rectangle {
                    id: coverSlot
                    objectName: "browseCoverSlot"
                    anchors.fill: parent
                    color: pane.dark ? "#1c2130" : "#e0e4ed"
                    clip: true
                    Image {
                        objectName: "browseCoverBackdrop"
                        anchors.fill: parent
                        source: cover.status === Image.Ready
                            && (cover.paintedWidth < width - 1 || cover.paintedHeight < height - 1)
                            ? imageSource + "/soft" : ""
                        asynchronous: true; fillMode: Image.PreserveAspectCrop
                        smooth: true; opacity: 0.65
                    }
                    Image {
                        id: cover
                        objectName: "browseCardCover"
                        anchors.fill: parent
                        source: imageSource; asynchronous: true; fillMode: Image.PreserveAspectFit
                    }
                    Rectangle {
                        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                        height: parent.height * 0.52
                        gradient: Gradient {
                            GradientStop { position: 0; color: "transparent" }
                            GradientStop { position: 1; color: "#dc0b1119" }
                        }
                    }
                    Flow {
                        id: statusBadges
                        anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 7
                        width: Math.max(0, parent.width - creatorBadges.width - 21)
                        spacing: 3
                        CoverBadge {
                            objectName: "browseDownloadedBadge"
                            visible: card.hasDownloadStatus
                            text: card.downloadStatus
                            fill: "#275f48"
                            ToolTip.visible: visible && downloadBadgeHover.hovered && !!card.downloadHelp
                            ToolTip.text: card.downloadHelp
                            HoverHandler { id: downloadBadgeHover }
                        }
                        CoverBadge {
                            objectName: "browseIncompleteBadge"
                            visible: downloadIncomplete && !card.hasDownloadStatus
                            text: card.downloadStatus
                            fill: "#704c27"
                        }
                        CoverBadge {
                            objectName: "browseCreatorBadge"
                            visible: creatorMark !== ""
                            text: creatorMark === "black" ? i18n.strings.sub_block_artist : i18n.strings.sub_allow_artist
                            fill: creatorMark === "black" ? "#853c45" : "#635087"
                        }
                        CoverBadge {
                            visible: versionBadge !== ""
                            text: versionBadge === "uncensored" ? i18n.strings.qt_badge_uncensored : i18n.strings.qt_badge_chinese
                            color: versionBadge === "uncensored" ? "#ffc3a3" : "#bce1ff"
                        }
                    }
                    Row {
                        id: creatorBadges
                        anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 7
                        spacing: 3
                        CoverBadge {
                            objectName: "browseCreatorNameBadge"
                            visible: creatorName !== ""
                            width: Math.min(implicitWidth, coverSlot.width * 0.42)
                            text: creatorName
                            elide: Text.ElideRight
                            ToolTip.visible: visible && creatorBadgeHover.hovered
                            ToolTip.text: i18n.strings.sub_creator_badge.replace("{name}", creatorName)
                            HoverHandler { id: creatorBadgeHover }
                        }
                        CoverBadge {
                            visible: selected
                            text: "✓"
                            Accessible.name: i18n.strings.qt_browse_selected_badge
                            fill: "#245d92"
                        }
                    }
                    CoverBadge {
                        anchors.centerIn: parent
                        visible: cover.status === Image.Loading || cover.status === Image.Error
                        text: cover.status === Image.Loading ? i18n.strings.qt_cover_loading : i18n.strings.qt_cover_unavailable
                        font.pixelSize: 12
                    }
                    CoverBadge {
                        id: durationBadge
                        objectName: "browseDurationBadge"
                        anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 7
                        visible: duration !== ""
                        text: duration
                    }
                    CoverBadge {
                        id: cardTitle
                        objectName: "browseCardTitle"
                        anchors.left: parent.left; anchors.bottom: parent.bottom; anchors.margins: 7
                        width: Math.min(implicitWidth, Math.max(0, (durationBadge.visible ? durationBadge.x - 6 : parent.width - 7) - x))
                        text: title
                        wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
                        font.weight: Font.DemiBold
                        HoverHandler { id: titleHover }
                        ToolTip.visible: titleHover.hovered && cardTitle.truncated
                        ToolTip.text: title
                    }
                }
                Shape {
                    anchors.fill: parent
                    // The rounded corner paths cover only the pixels outside the card.
                    ShapePath {
                        strokeWidth: -1
                        fillColor: card.palette.window
                        PathSvg {
                            path: {
                                const w = card.width, h = card.height, r = Math.min(card.cornerRadius, w / 2, h / 2)
                                const arc = `A ${r} ${r} 0 0 0`
                                return `M 0 0 H ${r} ${arc} 0 ${r} Z
                                    M ${w} 0 V ${r} ${arc} ${w-r} 0 Z
                                    M ${w} ${h} H ${w-r} ${arc} ${w} ${h-r} Z
                                    M 0 ${h} V ${h-r} ${arc} ${r} ${h} Z`
                            }
                        }
                    }
                }
                Rectangle {
                    objectName: "browseStatusOutline"
                    anchors.fill: parent
                    anchors.margins: selected && !card.hasDownloadStatus ? 3 : 0
                    visible: card.hasStatus
                    color: "transparent"
                    border.color: card.statusColor; border.width: 3
                    radius: card.cornerRadius - anchors.margins
                }
                Rectangle {
                    objectName: "browseSelectionOutline"
                    anchors.fill: parent
                    anchors.margins: card.hasStatus && (card.hasDownloadStatus || !selected) ? 3 : 0
                    visible: selected || card.visualFocus
                    color: "transparent"
                    border.color: card.selectionColor
                    border.width: selected ? (card.hasDownloadStatus ? 2 : 3) : 1
                    radius: card.cornerRadius - anchors.margins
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
        Button { objectName: "cancelSelectionScanButton"; text: i18n.strings.selection_preview_cancel; visible: browser.scanning; onClicked: browser.cancelSelectionScan() }
        Button {
            id: selectionButton; objectName: "browseSelectionMenuButton"
            property bool openedByHover: false
            text: i18n.strings.select + " ▾"
            onHoveredChanged: {
                if (hovered && !selectionMenu.visible) openSelectionMenu.restart()
                else openSelectionMenu.stop()
            }
            onClicked: {
                openSelectionMenu.stop()
                openedByHover = false
                if (!selectionMenu.visible) selectionMenu.open()
                else selectionMenu.contentItem.forceActiveFocus()
            }
            Timer {
                id: openSelectionMenu
                interval: 250
                onTriggered: {
                    if (!selectionButton.hovered || selectionMenu.visible) return
                    selectionButton.openedByHover = true
                    selectionMenu.open()
                }
            }
            Timer {
                interval: 300
                running: selectionMenu.visible && selectionButton.openedByHover
                         && !selectionButton.hovered && !menuHover.hovered
                onTriggered: selectionMenu.close()
            }
            Menu {
                id: selectionMenu; objectName: "browseSelectionMenu"
                y: -height
                focus: !selectionButton.openedByHover
                modal: false
                HoverHandler { id: menuHover; parent: selectionMenu.contentItem }
                MenuItem { objectName: "selectVisibleMenuItem"; text: i18n.strings.qt_browse_select_page; enabled: !browser.loading && !browser.scanning; onTriggered: browser.selectAll(true) }
                MenuItem { objectName: "deselectVisibleMenuItem"; text: i18n.strings.qt_deselect_visible; enabled: !browser.loading && !browser.scanning; onTriggered: browser.selectAll(false) }
                MenuSeparator {}
                MenuItem { objectName: "selectAllResultsMenuItem"; text: i18n.strings.qt_browse_select_filtered; enabled: !browser.loading && !browser.scanning; onTriggered: browser.selectAllResults() }
                MenuItem { objectName: "clearSelectionMenuItem"; text: i18n.strings.clear_selection_btn; enabled: !browser.scanning && browser.selectedCount > 0; onTriggered: browser.clearSelection() }
            }
        }
        Button {
            objectName: "reviewSelectionButton"
            text: i18n.strings.qt_selected_tasks.replace("{n}", browser.selectedCount)
            enabled: pane.canSubmit
            onClicked: selectionReview.open()
        }
        ActionButton {
            objectName: "quickSaveSelectionButton"
            text: i18n.strings.qt_save_selected
            helpText: i18n.strings.qt_save_selected_help
            enabled: pane.canSubmit && !settings.busy
            onClicked: browser.submitSelection(pane.destination, false, {})
        }
        ActionButton {
            objectName: "quickDownloadButton"
            text: controller.submittingBatch ? i18n.strings.qt_browse_submitting
                  : i18n.strings[controller.control.paused ? "qt_queue_selection" : "qt_download_selection"]
                      .replace("{n}", browser.selectedCount)
            helpText: i18n.strings[controller.control.paused ? "qt_wait_for_queue_help" : "qt_download_selection_help"]
            highlighted: true; enabled: pane.canSubmit && !settings.busy
            palette.dark: enabled ? "#276393" : pane.dark ? "#303848" : "#e0e4ed"
            palette.brightText: enabled ? "white" : palette.placeholderText
            onClicked: browser.submitSelection(pane.destination, true, {
                resolution: settings.values.resolution,
                filename_template: settings.values.filename_template
            })
        }
    }
    Label {
        Layout.fillWidth: true
        text: i18n.strings.qt_browse_card_help
            + (pane.creatorListsAvailable && browser.site === "Hanime1" ? " · " + i18n.strings.sub_browse_context_help : "")
        color: palette.placeholderText
        font.pixelSize: 12
    }

}

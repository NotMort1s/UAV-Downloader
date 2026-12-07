import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

Dialog {
    id: review
    required property var subscription
    required property var taskController
    required property string destination
    required property var dialogParent
    property bool local: false
    property bool reviewed: false
    property bool committing: false
    property bool followMode: false
    property var decisions: ({})
    readonly property var chosen: Object.values(decisions).filter(row => !!row.list)
    readonly property var followCandidate: identified.length === 1 && !!identified[0].artist_source
                                           && !identified[0].membership ? identified[0] : null
    readonly property var identified: reviewed ? subscription.review.filter(row => !!row.artist) : []
    readonly property var unresolved: reviewed ? subscription.review.filter(row => !row.artist) : []
    readonly property var displayed: !reviewed ? [] : !local ? subscription.review
        : (resultTabs.currentIndex === 0 ? identified : unresolved).filter(matchesSearch)
    readonly property var eligible: displayed.filter(row => row.artist_source && !row.membership
        && [undefined, "", "white"].includes(decisions[row.artist_source]?.list))
    readonly property int selectedWhite: eligible.filter(row => decisions[row.artist_source]?.list === "white").length
    readonly property var scanProgress: subscription.operation === "scan" ? subscription.progress : ({})
    objectName: "creatorReviewDialog"
    title: followMode ? i18n.strings.qt_track_author : local ? i18n.strings.sub_scan : i18n.strings.sub_identify
    modal: true
    closePolicy: subscription.busy ? Popup.NoAutoClose : Popup.CloseOnEscape
    parent: dialogParent
    width: Math.min(820, parent.width - 40)
    height: Math.min(560, parent.height - 40)
    anchors.centerIn: parent

    function matchesSearch(row) {
        const query = resultSearch.text.trim().toLowerCase()
        if (!query) return true
        return [row.artist, row.title, row.file].concat(row.files || []).some(
            value => value && value.toLowerCase().includes(query))
    }

    function showUrl(url) {
        followMode = false
        local = false
        reviewed = !!url
        decisions = ({})
        committing = false
        reference.text = url
        open()
        if (url) subscription.identify(url)
    }

    function followWork(url) {
        showUrl(url)
        followMode = true
    }

    function showLocal() {
        followMode = false
        local = true
        reviewed = false
        decisions = ({})
        committing = false
        folder.text = destination
        resultSearch.clear()
        resultTabs.currentIndex = 0
        open()
    }

    Connections {
        target: subscription
        function onChanged() {
            if (subscription.busy) return
            if (review.committing) {
                review.committing = false
                if (!subscription.error) review.close()
            }
        }
    }

    function setDecision(row, value, aliasId) {
        const next = Object.assign({}, decisions)
        next[row.artist_source] = Object.assign({}, row, {list: value, alias_id: aliasId || ""})
        decisions = next
    }

    function selectWhite(checked) {
        const next = Object.assign({}, decisions)
        for (const row of eligible) {
            if (checked && !next[row.artist_source]?.list)
                next[row.artist_source] = Object.assign({}, row, {list: "white"})
            else if (!checked && next[row.artist_source]?.list === "white")
                delete next[row.artist_source]
        }
        decisions = next
    }

    FolderDialog {
        id: chooseScanDirectory
        currentFolder: taskController.folderUrl(folder.text)
        onAccepted: folder.text = taskController.localFolder(selectedFolder)
    }

    contentItem: ColumnLayout {
        RowLayout {
            visible: !review.local
            Layout.fillWidth: true
            TextField {
                id: reference
                objectName: "creatorReviewLink"
                Layout.fillWidth: true
                placeholderText: i18n.strings.sub_link_placeholder
                onAccepted: if (enabled && !subscription.busy && text.trim()) {
                    review.reviewed = true
                    review.decisions = ({})
                    subscription.identify(text)
                }
            }
            Button {
                objectName: "creatorReviewCheck"
                text: i18n.strings.sub_check
                enabled: !subscription.busy && reference.text.trim().length > 0
                onClicked: reference.accepted()
            }
        }
        RowLayout {
            visible: review.local
            Layout.fillWidth: true
            TextField { id: folder; objectName: "creatorScanDirectory"; Layout.fillWidth: true; enabled: !subscription.busy }
            Button { text: i18n.strings.qt_choose_directory; enabled: !subscription.busy; onClicked: chooseScanDirectory.open() }
        }
        RowLayout {
            visible: review.local
            CheckBox { id: recursive; text: i18n.strings.sub_recursive; checked: true; enabled: !subscription.busy }
            Button {
                objectName: "creatorScanStart"
                text: i18n.strings.sub_start_scan
                enabled: !subscription.busy && folder.text.trim().length > 0
                onClicked: {
                    review.reviewed = true
                    review.decisions = ({})
                    resultSearch.clear()
                    resultTabs.currentIndex = 0
                    subscription.scan(folder.text, recursive.checked)
                }
            }
        }
        Label {
            objectName: "creatorScanStatus"
            Layout.fillWidth: true
            text: {
                if (subscription.error) return subscription.error
                if (!review.reviewed) return review.local ? i18n.strings.sub_scan_intro : ""
                const p = review.scanProgress
                if (subscription.cancelled) return subscription.busy ? i18n.strings.sub_stopping : i18n.strings.sub_scan_stopped
                if (subscription.busy && subscription.retryWait)
                    return i18n.strings.sub_rate_wait.replace("{n}", subscription.retryWait)
                if (subscription.busy && p.phase)
                    return i18n.strings["sub_scan_" + p.phase].replace("{done}", p.done).replace("{total}", p.total)
                if (subscription.busy) return i18n.strings.sub_working
                if (review.local)
                    return i18n.strings.sub_scan_skipped.replace("{n}", subscription.scanCounts.skipped || 0)
                return ""
            }
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
        }
        Label {
            visible: review.followMode
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            text: i18n.strings.qt_track_author_policy
                .replace("{mode}", i18n.strings["sub_mode_" + (settings.values.subscription_mode || "off")])
                .replace("{folder}", review.destination)
        }
        ProgressBar {
            Layout.fillWidth: true
            visible: subscription.busy && !review.committing
            indeterminate: !review.scanProgress.total || subscription.cancelled || subscription.retryWait > 0
            to: review.scanProgress.total || 1
            value: review.scanProgress.done || 0
        }
        RowLayout {
            visible: review.local && review.reviewed && !subscription.busy
            Layout.fillWidth: true
            TabBar {
                id: resultTabs
                objectName: "creatorScanResultTabs"
                Layout.fillWidth: true
                TabButton { text: i18n.strings.sub_scan_identified.replace("{n}", review.identified.length) }
                TabButton { text: i18n.strings.sub_scan_unresolved.replace("{n}", review.unresolved.length) }
                onCurrentIndexChanged: results.positionViewAtBeginning()
            }
            TextField {
                id: resultSearch
                objectName: "creatorScanFilter"
                Layout.preferredWidth: 180
                placeholderText: i18n.strings.sub_scan_filter
                onTextChanged: results.positionViewAtBeginning()
            }
        }
        RowLayout {
            visible: review.local && review.reviewed && !subscription.busy && review.eligible.length > 0
            Button {
                objectName: "creatorReviewSelectAll"
                text: review.selectedWhite === review.eligible.length ? i18n.strings.sub_clear_white : i18n.strings.sub_select_white
                onClicked: review.selectWhite(review.selectedWhite !== review.eligible.length)
            }
            Label {
                Layout.fillWidth: true
                text: i18n.strings.sub_review_count.replace("{n}", review.chosen.length)
                wrapMode: Text.Wrap
            }
        }
        ListView {
            id: results
            objectName: "creatorReviewList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 5
            ScrollBar.vertical: ScrollBar {}
            model: review.displayed
            Label {
                anchors.centerIn: parent
                text: review.local && resultSearch.text.trim() ? i18n.strings.sub_empty_filter
                    : !review.local ? i18n.strings.sub_no_items
                    : resultTabs.currentIndex === 0 ? i18n.strings.sub_scan_no_new : i18n.strings.sub_scan_no_unresolved
                visible: review.reviewed && results.count === 0 && !subscription.busy
            }
            delegate: Control {
                id: entry
                required property int index
                required property var modelData
                width: results.width - 14
                padding: 8
                background: Rectangle { radius: 5; color: entry.palette.alternateBase }
                contentItem: RowLayout {
                    ColumnLayout {
                        Layout.minimumWidth: 0
                        Layout.fillWidth: true
                        Label {
                            Layout.fillWidth: true
                            text: (entry.modelData.artist || i18n.strings["sub_" + (entry.modelData.reason || "unknown_creator")])
                                  + (entry.modelData.membership ? " · " + (review.followMode
                                      ? i18n.strings[entry.modelData.membership === "white" ? "qt_track_already_author" : "qt_track_blocked_author"]
                                      : i18n.strings["sub_" + entry.modelData.membership]) : "")
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                        }
                        Label {
                            Layout.fillWidth: true
                            text: (entry.modelData.files || []).length
                                ? (entry.modelData.files || []).join(" · ")
                                : entry.modelData.title || entry.modelData.file || entry.modelData.url || ""
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            ToolTip.visible: fileHover.hovered
                            ToolTip.text: text
                            HoverHandler { id: fileHover }
                        }
                        RowLayout {
                            visible: !!entry.modelData.file && !entry.modelData.url && entry.modelData.reason !== "scan_directory_error"
                            Layout.fillWidth: true
                            TextField {
                                id: matchingLink
                                Layout.fillWidth: true
                                placeholderText: i18n.strings.sub_original_link
                            }
                            Button {
                                text: i18n.strings.sub_check
                                enabled: !subscription.busy && matchingLink.text.trim().length > 0
                                onClicked: {
                                    subscription.resolveLocal(entry.modelData.file, matchingLink.text)
                                }
                            }
                        }
                    }
                    Button {
                        visible: !!entry.modelData.url
                        text: i18n.strings.sub_open
                        onClicked: Qt.openUrlExternally(entry.modelData.url)
                    }
                    ComboBox {
                        id: choice
                        objectName: "creatorListDecision-" + entry.index
                        visible: !review.followMode && !!entry.modelData.artist_source
                        enabled: !subscription.busy
                        Layout.preferredWidth: 160
                        model: [i18n.strings.sub_skip, i18n.strings.sub_white, i18n.strings.sub_black].concat(
                                   subscription.authors.map(row => i18n.strings.sub_alias.replace("{name}", row.name)))
                        currentIndex: {
                            const decision = review.decisions[entry.modelData.artist_source]
                            if (!decision) return 0
                            if (decision.list !== "alias") return ["", "white", "black"].indexOf(decision.list)
                            return 3 + subscription.authors.findIndex(row => row.id === decision.alias_id)
                        }
                        onActivated: {
                            if (currentIndex < 3) review.setDecision(entry.modelData, ["", "white", "black"][currentIndex])
                            else review.setDecision(entry.modelData, "alias", subscription.authors[currentIndex - 3].id)
                        }
                    }
                    ComboBox {
                        id: confirmAuthor
                        visible: !entry.modelData.artist_source && !!entry.modelData.url && subscription.authors.length > 0
                        Layout.preferredWidth: 150
                        model: subscription.authors
                        textRole: "name"
                    }
                    Button {
                        visible: confirmAuthor.visible
                        enabled: !subscription.busy && confirmAuthor.currentIndex >= 0
                        text: i18n.strings.sub_assign
                        onClicked: subscription.assign(entry.modelData.url, subscription.authors[confirmAuthor.currentIndex].id)
                    }
                }
            }
        }
        RowLayout {
            Layout.alignment: Qt.AlignRight
            Button {
                objectName: "creatorReviewClose"
                text: subscription.busy && !review.committing
                    ? (subscription.cancelled ? i18n.strings.sub_stopping : i18n.strings.sub_cancel_work)
                    : i18n.strings.sub_dialog_close
                enabled: !subscription.busy || subscription.cancellable
                onClicked: subscription.busy ? subscription.cancel() : review.close()
            }
            Button {
                objectName: "creatorReviewApply"
                text: review.followMode ? i18n.strings.qt_track_author : i18n.strings.sub_apply
                enabled: !subscription.busy && (review.followMode
                         ? !!review.followCandidate && !subscription.error : review.chosen.length > 0)
                onClicked: {
                    review.committing = true
                    subscription.apply(review.followMode
                        ? [Object.assign({}, review.followCandidate, {list: "white", follow_only: true})]
                        : review.chosen)
                }
            }
        }
    }
}

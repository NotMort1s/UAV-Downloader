import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: pane
    required property var subscription
    required property string destination
    required property bool dispatchPaused
    signal reviewRequested(string url)
    signal scanRequested()
    signal tasksRequested(string url)
    signal batchTasksRequested(var urls)
    signal subscriptionTasksRequested()
    signal watcherRequested()
    property var selected: ({})
    property string whiteSearch: ""
    property string blackSearch: ""
    readonly property bool showingAuthors: views.currentIndex !== 0
    readonly property string authorSearchKey: subscription.authorSearchKey(views.currentIndex === 1 ? whiteSearch : blackSearch)
    readonly property bool off: settings.values.subscription_mode === "off"
    readonly property bool checking: subscription.operation === "check" || subscription.operation === "baseline"
    readonly property bool canManage: !subscription.busy && !subscription.downloadBusy
    readonly property var authors: subscription.authors
    readonly property var white: authors.filter(row => row.list === "white")
    readonly property var black: authors.filter(row => row.list === "black")
    readonly property var authorProgress: subscription.authorProgress
    readonly property var incomplete: white.filter(row => {
        if (row.paused) return false
        const phase = authorProgress[row.id]?.phase
        if (phase === "complete") return false
        if (phase === "partial" || phase === "failed" || phase === "deferred") return true
        return !row.baselined || row.scan_page > 1 || row.error_code
    })
    readonly property int unresolvedWorks: subscription.updates.filter(row => !!row.error_code).length
    readonly property var lastBatch: subscription.batchResult
    readonly property var works: subscription.updates.filter(row => row.state !== "baseline" || earlier.checked)
    readonly property var unprocessed: works.filter(row => !row.job_url && !row.local && row.state !== "ignored" && row.state !== "handed")
    readonly property var existing: works.filter(row => !!row.job_url)
    readonly property var activeAuthors: views.currentIndex === 1 ? (problems.checked ? incomplete : white) : black
    readonly property var shown: views.currentIndex === 0
        ? [unprocessed, existing, works][workFilter.currentIndex]
        : authorSearchKey ? activeAuthors.filter(row => subscription.authorSearchKey(row.name).includes(authorSearchKey))
        : activeAuthors
    readonly property var selectable: views.currentIndex === 0 ? shown.filter(row => row.ready && !row.job_url &&
        row.state !== "ignored" && row.state !== "handed") : []
    readonly property var selection: selectable.filter(row => selected[key(row)])

    function key(row) { return row.author_id + "|" + row.url }
    function focusSearch() {
        if (showingAuthors) authorSearch.forceActiveFocus(Qt.ShortcutFocusReason)
    }
    function select(row, checked) {
        const copy = Object.assign({}, selected)
        copy[key(row)] = checked
        selected = copy
    }

    function selectBatch(rows) {
        const next = {}
        for (const row of rows) next[key(row)] = true
        selected = next
    }

    function issue(row) {
        if (!row.error_code) return ""
        const label = i18n.strings["sub_error_" + row.error_code] || i18n.strings.sub_error_check_error
        return row.http_status ? label + " (HTTP " + row.http_status + ")" : label
    }

    function checkingPage(activity) {
        return i18n.strings["sub_author_" + activity.phase].replace("{page}", activity.page)
    }

    function resultText(activity) {
        if (!activity.name) return ""
        if (activity.error_code) return pane.issue(activity)
        const label = activity.phase === "partial" ? i18n.strings.sub_author_partial
            : activity.initial ? i18n.strings.sub_author_baseline_done : i18n.strings.sub_author_complete
        if (activity.candidates > 0)
            return label + " · " + i18n.strings.sub_author_found.replace("{n}", activity.candidates)
        return activity.phase === "complete" && !activity.initial
            ? label + " · " + i18n.strings.sub_author_no_update : label
    }

    function locateProgress() {
        const running = subscription.activeAuthors
        const id = subscription.busy && running.length ? running[0].author : subscription.latestAuthor.author
        views.currentIndex = 1
        problems.checked = false
        if (id && !shown.some(row => row.id === id)) whiteSearch = ""
        Qt.callLater(() => {
            const index = pane.shown.findIndex(row => row.id === id)
            if (index >= 0) items.positionViewAtIndex(index, ListView.Contain)
        })
    }

    Connections {
        target: subscription
        function onBatchTasksRequested(urls) { pane.selected = ({}) }
    }

    Dialog {
        id: clearList
        objectName: "subscriptionClearListDialog"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(500, parent.width - 40)
        modal: true
        property string targetList: ""
        property int authorCount: 0
        title: i18n.strings["sub_remove_all_" + targetList] || ""
        footer: DialogButtonBox {
            Button {
                objectName: "subscriptionConfirmClearList"
                text: i18n.strings.sub_remove_all
                DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole
            }
            Button {
                text: i18n.strings.st_calendar_cancel
                DialogButtonBox.buttonRole: DialogButtonBox.RejectRole
            }
            onAccepted: clearList.accept()
            onRejected: clearList.reject()
        }
        onAccepted: subscription.clearList(targetList)
        contentItem: Label {
            wrapMode: Text.Wrap
            text: (i18n.strings["sub_remove_all_" + clearList.targetList + "_confirm"] || "")
                .replace("{n}", clearList.authorCount)
        }
    }

    Dialog {
        id: guide
        objectName: "subscriptionGuide"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(640, parent.width - 40)
        height: Math.min(490, parent.height - 40)
        title: i18n.strings.sub_guide
        modal: true
        standardButtons: Dialog.Close
        contentItem: ScrollView {
            id: guideScroll
            contentWidth: availableWidth
            clip: true
            ColumnLayout {
                width: guideScroll.availableWidth - 14
                spacing: 10
                Repeater {
                    model: ["updates", "white", "black", "mode"]
                    delegate: ColumnLayout {
                        required property string modelData
                        Layout.fillWidth: true
                        Label { text: i18n.strings["sub_" + modelData]; font.bold: true }
                        Label {
                            Layout.fillWidth: true
                            text: i18n.strings["sub_help_" + modelData]
                            wrapMode: Text.Wrap
                        }
                    }
                }
            }
        }
    }

    Flow {
        Layout.fillWidth: true
        spacing: 8
        Button {
            objectName: "subscriptionCheck"
            text: i18n.strings.sub_check_all
            enabled: pane.canManage && !subscription.retryWait && pane.white.some(row => !row.paused)
            onClicked: subscription.check("", pane.destination)
        }
        Button {
            objectName: "subscriptionRetryIncomplete"
            text: i18n.strings.sub_retry_incomplete
            visible: pane.incomplete.length > 0 || pane.unresolvedWorks > 0
            enabled: pane.canManage && !subscription.retryWait
            onClicked: subscription.retryChecks(pane.destination)
        }
        Button { objectName: "subscriptionAdd"; text: i18n.strings.sub_link; enabled: pane.canManage; onClicked: pane.reviewRequested("") }
        Button { objectName: "subscriptionScan"; text: i18n.strings.sub_scan; enabled: pane.canManage; onClicked: pane.scanRequested() }
        Button { objectName: "subscriptionHelp"; text: i18n.strings.sub_guide; onClicked: guide.open() }
        ActionButton {
            objectName: "trackingOpenWatcher"
            text: i18n.strings.qt_track_open_watcher
            helpText: i18n.strings.qt_track_watcher_owner
            onClicked: pane.watcherRequested()
        }
        Button {
            text: i18n.strings.sub_view_subscription_tasks
            visible: subscription.updates.some(row => row.state === "handed" && row.job_url)
            onClicked: pane.subscriptionTasksRequested()
        }
    }
    TabBar {
        id: views
        objectName: "subscriptionViews"
        Layout.fillWidth: true
        TabButton { text: i18n.strings.sub_updates }
        TabButton { text: i18n.strings.sub_tab_count.replace("{list}", i18n.strings.sub_white).replace("{n}", pane.white.length) }
        TabButton { text: i18n.strings.sub_tab_count.replace("{list}", i18n.strings.sub_black).replace("{n}", pane.black.length) }
    }
    Label {
        Layout.fillWidth: true
        visible: pane.off || subscription.error.length > 0 || (!subscription.busy && subscription.retryWait > 0)
        text: subscription.error || (subscription.retryWait && !subscription.busy
            ? i18n.strings.sub_rate_resume.replace("{n}", subscription.retryWait) : i18n.strings.sub_off_help)
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
    }
    RowLayout {
        visible: pane.checking && (subscription.busy || !!subscription.progress.phase || subscription.cancelled)
        Layout.fillWidth: true
        Label {
            objectName: "subscriptionCheckStatus"
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: {
                if (!pane.checking) return ""
                const p = subscription.progress
                if (subscription.cancelled) return subscription.busy ? i18n.strings.sub_stopping : i18n.strings.sub_check_stopped
                if (!subscription.busy)
                    return i18n.strings.sub_check_summary.replace("{done}", p.complete || 0)
                        .replace("{partial}", p.partial || 0).replace("{failed}", p.failed || 0)
                        .replace("{new}", subscription.pending)
                        + (p.deferred ? " · " + i18n.strings.sub_check_deferred.replace("{n}", p.deferred) : "")
                        + (p.verify_failed ? " · " + i18n.strings.sub_check_work_retry.replace("{n}", p.verify_failed) : "")
                        + (p.queued ? " · " + i18n.strings.sub_check_queued.replace("{n}", p.queued) : "")
                if (subscription.retryWait) return i18n.strings.sub_rate_wait.replace("{n}", subscription.retryWait)
                if (!p.phase) return i18n.strings.sub_working
                const key = p.phase === "profiles" && subscription.operation === "baseline" ? "baseline" : p.phase
                return i18n.strings["sub_check_" + key].replace("{done}", p.done).replace("{total}", p.total)
            }
        }
        ProgressBar {
            Layout.preferredWidth: 135
            visible: subscription.busy && !subscription.cancelled
            indeterminate: !subscription.progress.total || subscription.retryWait > 0
            to: subscription.progress.total || 1
            value: subscription.progress.done || 0
        }
        Button {
            objectName: "subscriptionStopCheck"
            visible: subscription.busy && subscription.cancellable
            text: i18n.strings.sub_cancel_work
            onClicked: subscription.cancel()
        }
    }
    RowLayout {
        Layout.fillWidth: true
        visible: pane.checking && ((subscription.busy && subscription.activeAuthors.length > 0) || !!subscription.latestAuthor.name)
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 1
            Label {
                objectName: "subscriptionActiveAuthors"
                Layout.fillWidth: true
                visible: subscription.busy && subscription.activeAuthors.length > 0
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                text: i18n.strings.sub_active_authors.replace("{names}", subscription.activeAuthors.map(
                    row => i18n.strings.sub_active_author_page.replace("{name}", row.name).replace("{page}", row.page)).join(" · "))
            }
            Label {
                objectName: "subscriptionLatestAuthor"
                Layout.fillWidth: true
                visible: !!subscription.latestAuthor.name
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                text: i18n.strings.sub_latest_author.replace("{name}", subscription.latestAuthor.name || "")
                    .replace("{result}", pane.resultText(subscription.latestAuthor))
            }
        }
        Button {
            objectName: "subscriptionLocateProgress"
            text: i18n.strings.sub_author_progress
            onClicked: pane.locateProgress()
        }
    }
    Label {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        text: i18n.strings[["sub_hint_updates", "sub_hint_white", "sub_hint_black"][views.currentIndex]]
    }
    RowLayout {
        visible: views.currentIndex !== 0
        Layout.fillWidth: true
        TextField {
            id: authorSearch
            objectName: "subscriptionAuthorSearch"
            Layout.fillWidth: true
            placeholderText: i18n.strings.sub_search_author
            Accessible.name: placeholderText
            text: views.currentIndex === 1 ? pane.whiteSearch : pane.blackSearch
            onTextEdited: {
                if (views.currentIndex === 1) pane.whiteSearch = text
                else pane.blackSearch = text
                items.positionViewAtBeginning()
            }
        }
        Button {
            objectName: "subscriptionClearSearch"
            visible: !!authorSearch.text
            text: i18n.strings.sub_clear_search
            onClicked: {
                if (views.currentIndex === 1) pane.whiteSearch = ""
                else pane.blackSearch = ""
                items.positionViewAtBeginning()
                pane.focusSearch()
            }
        }
        CheckBox {
            id: problems
            objectName: "subscriptionOnlyIncomplete"
            visible: views.currentIndex === 1
            text: i18n.strings.sub_only_incomplete.replace("{n}", pane.incomplete.length)
            onToggled: items.positionViewAtBeginning()
        }
        Button {
            objectName: "subscriptionClearList"
            text: i18n.strings[views.currentIndex === 1 ? "sub_remove_all_white" : "sub_remove_all_black"]
            enabled: pane.canManage && !pane.authorSearchKey && (views.currentIndex === 1 ? pane.white.length : pane.black.length) > 0
            onClicked: {
                clearList.targetList = views.currentIndex === 1 ? "white" : "black"
                clearList.authorCount = views.currentIndex === 1 ? pane.white.length : pane.black.length
                clearList.open()
            }
        }
    }
    RowLayout {
        visible: views.currentIndex === 0
        Layout.fillWidth: true
        ComboBox {
            id: workFilter
            objectName: "subscriptionWorkFilter"
            Accessible.name: i18n.strings.sub_work_filter
            readonly property var counts: [pane.unprocessed.length, pane.existing.length, pane.works.length]
            model: ["unprocessed", "existing", "all"]
            function label(index) {
                return i18n.strings["sub_filter_" + model[index]] + " (" + counts[index] + ")"
            }
            displayText: label(currentIndex)
            delegate: ItemDelegate {
                required property int index
                required property string modelData
                text: workFilter.label(index)
                width: ListView.view.width
            }
            onCurrentIndexChanged: items.positionViewAtBeginning()
        }
        CheckBox { id: earlier; text: i18n.strings.sub_backfill }
        Button {
            objectName: "subscriptionSelectAll"
            visible: pane.selectable.length > 0
            enabled: !pane.off && subscription.canDownload
            text: pane.selection.length === pane.selectable.length ? i18n.strings.sub_clear_selection : i18n.strings.sub_select_all
            onClicked: pane.selectBatch(pane.selection.length === pane.selectable.length ? [] : pane.selectable)
        }
        Item { Layout.fillWidth: true }
    }
    RowLayout {
        visible: views.currentIndex === 0
        Layout.fillWidth: true
        Label {
            Layout.fillWidth: true
            text: i18n.strings.sub_destination.replace("{path}", subscription.downloadDestination(pane.destination))
            textFormat: Text.PlainText
            elide: Text.ElideMiddle
        }
        Button {
            objectName: "subscriptionAddToQueue"
            text: i18n.strings.sub_save_only.replace("{n}", pane.selection.length)
            ToolTip.visible: hovered
            ToolTip.text: i18n.strings.sub_save_only_tip
            enabled: !pane.off && subscription.canDownload && pane.selection.length > 0
            onClicked: subscription.download(pane.selection, pane.destination, false)
        }
        Button {
            objectName: "subscriptionDownload"
            text: i18n.strings[pane.dispatchPaused ? "sub_resume_dispatch_download" : "sub_download_now"]
                .replace("{n}", pane.selection.length)
            ToolTip.visible: hovered && pane.dispatchPaused
            ToolTip.text: i18n.strings.qt_resume_queue_help
            enabled: !pane.off && subscription.canDownload && pane.selection.length > 0
            onClicked: subscription.download(pane.selection, pane.destination, true)
        }
    }
    Label {
        Layout.fillWidth: true
        visible: views.currentIndex === 0 && (subscription.downloadBusy || !!subscription.downloadError)
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        text: subscription.downloadError || i18n.strings.sub_check_queueing
    }
    RowLayout {
        visible: views.currentIndex === 0 && !!pane.lastBatch.requested
        Layout.fillWidth: true
        Label {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: i18n.strings.sub_batch_result.replace("{added}", pane.lastBatch.added || 0)
                .replace("{started}", pane.lastBatch.started || 0).replace("{existing}", pane.lastBatch.duplicates || 0)
                .replace("{skipped}", Object.keys(pane.lastBatch.notices || {}).length)
        }
        Button {
            text: i18n.strings.sub_view_batch
            visible: (pane.lastBatch.urls || []).length > 0
            onClicked: pane.batchTasksRequested(pane.lastBatch.urls)
        }
    }
    ListView {
        id: items
        objectName: "subscriptionList"
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        spacing: 5
        model: pane.shown
        ScrollBar.vertical: ScrollBar {}
        Label {
            anchors.centerIn: parent
            visible: items.count === 0
            text: views.currentIndex === 0
                ? workFilter.currentIndex === 1 ? i18n.strings.sub_no_existing
                : pane.checking && subscription.busy ? i18n.strings.sub_works_arrive
                : i18n.strings.sub_no_items
                : !subscription.initialized ? (subscription.error ? i18n.strings.sub_check_load_failed : i18n.strings.sub_check_loading_lists)
                : pane.authorSearchKey && pane.activeAuthors.length ? i18n.strings.sub_no_author_matches
                : views.currentIndex === 1 && problems.checked && pane.white.length ? i18n.strings.sub_no_incomplete
                : i18n.strings.sub_no_authors
        }
        delegate: Control {
            id: entry
            required property var modelData
            readonly property var row: modelData
            readonly property bool work: views.currentIndex === 0
            readonly property var activity: work || !pane.checking ? ({}) : pane.authorProgress[row.id] || ({})
            readonly property string notice: work ? (pane.lastBatch.notices || {})[row.url] || "" : ""
            width: items.width - 14
            padding: 8
            background: Rectangle { radius: 5; color: entry.palette.alternateBase }
            contentItem: RowLayout {
                spacing: 7
                CheckBox {
                    objectName: entry.work ? "selectSubscription-" + entry.row.url : ""
                    visible: entry.work
                    enabled: entry.work && !pane.off && subscription.canDownload && entry.row.ready && !entry.row.job_url
                             && entry.row.state !== "ignored" && entry.row.state !== "handed"
                    checked: entry.work && !!pane.selected[pane.key(entry.row)]
                    Accessible.name: entry.work ? entry.row.title : ""
                    onClicked: pane.select(entry.row, checked)
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Label {
                        Layout.fillWidth: true
                        text: entry.work ? entry.row.author + " · " + entry.row.title : entry.row.name
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                    }
                    Label {
                        objectName: entry.work ? "" : "subscriptionAuthorState-" + entry.row.id
                        Layout.fillWidth: true
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        opacity: 0.8
                        text: entry.work
                            ? entry.row.job_url ? i18n.strings.sub_filter_existing
                            : entry.row.local ? i18n.strings.sub_local_linked
                            : entry.notice ? (i18n.strings["sub_" + entry.notice]
                                              || i18n.strings["sub_error_" + entry.notice]
                                              || i18n.strings.sub_error_check_error)
                            : (entry.row.state === "pending" && !entry.row.ready
                                ? (pane.issue(entry.row) || (entry.row.known ? i18n.strings.sub_unavailable : i18n.strings.sub_unknown_creator))
                                : i18n.strings[entry.row.state === "handed" ? "sub_job_removed" : "sub_" + entry.row.state])
                            : "Hanime1" + entry.authorStatus()
                        ToolTip.visible: authorStatusHover.hovered && !!text
                        ToolTip.text: text
                        HoverHandler { id: authorStatusHover }
                    }
                }
                Button {
                    visible: entry.work && !!entry.row.job_url
                    text: i18n.strings.qt_view_tasks
                    enabled: !!entry.row.job_url
                    onClicked: pane.tasksRequested(entry.row.job_url)
                }
                Button {
                    visible: entry.work && !entry.row.job_url && entry.row.state !== "handed"
                    enabled: pane.canManage
                    text: i18n.strings.sub_identify
                    onClicked: pane.reviewRequested(entry.row.url)
                }
                Button {
                    visible: entry.work && !entry.row.job_url && entry.row.state !== "handed" && entry.row.state !== "intent"
                    enabled: pane.canManage
                    text: entry.row.state === "ignored" ? i18n.strings.sub_restore : i18n.strings.sub_ignore
                    onClicked: subscription.ignore(entry.row.author_id, entry.row.url, entry.row.state !== "ignored")
                }
                Button {
                    visible: !entry.work && entry.row.list === "white"
                    enabled: pane.canManage && !subscription.retryWait && !entry.row.paused
                    text: i18n.strings.sub_check
                    onClicked: subscription.check(entry.row.id, pane.destination)
                }
                Button {
                    visible: !entry.work && entry.row.list === "white"
                    enabled: pane.canManage
                    objectName: "subscriptionTogglePause-" + entry.row.id
                    text: entry.row.paused ? i18n.strings.sub_resume : i18n.strings.sub_pause
                    onClicked: subscription.changeAuthor(entry.row.id, "pause")
                }
                Button {
                    visible: !entry.work
                    enabled: pane.canManage
                    objectName: "subscriptionMoveAuthor-" + entry.row.id
                    text: entry.row.list === "white" ? i18n.strings.sub_move_black : i18n.strings.sub_move_white
                    onClicked: subscription.changeAuthor(entry.row.id, entry.row.list === "white" ? "black" : "white")
                }
                Button {
                    visible: !entry.work
                    enabled: pane.canManage
                    text: i18n.strings.sub_remove
                    onClicked: subscription.changeAuthor(entry.row.id, "")
                }
            }
            function authorStatus() {
                if (row.list !== "white") return " · " + i18n.strings.sub_author_blocklisted
                if (row.paused) return " · " + i18n.strings.sub_paused
                if (subscription.busy && (activity.phase === "checking" || activity.phase === "preparing"))
                    return " · " + pane.checkingPage(activity)
                if (subscription.busy && activity.phase === "queued") return " · " + i18n.strings.sub_author_queued
                if (activity.phase === "complete" || activity.phase === "partial" || activity.error_code)
                    return " · " + pane.resultText(activity)
                if (row.error_code) return " · " + pane.issue(row)
                if (row.scan_page > 1) return " · " + i18n.strings.sub_resume_at.replace("{page}", row.scan_page)
                if (!row.baselined) return " · " + i18n.strings.sub_baseline_waiting
                if (row.checked) return " · " + i18n.strings.sub_last_check + " " + new Date(row.checked * 1000).toLocaleString()
                return ""
            }
        }
    }
}

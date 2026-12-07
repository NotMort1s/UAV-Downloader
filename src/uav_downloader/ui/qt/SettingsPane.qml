import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ScrollView {
    id: pane
    objectName: "settingsScroll"
    signal clearQueueRequested()
    signal chooseDirectoryRequested()
    signal previewCompletionRequested()
    property string destination: "download"
    property bool watcherOnly: false
    property bool subscriptionsEnabled: false
    property bool syncing: false
    property bool initialized: false
    property var dirty: ({})
    property var feedback: ({})
    property var siteOrder: []
    property string defaultSite: ""
    readonly property bool loaded: !!settings.values.filename_mode
    clip: true
    contentWidth: availableWidth

    function choose(control, value) {
        const index = control.model.indexOf(value)
        if (index >= 0) control.currentIndex = index
    }
    function message(group, text) {
        const copy = Object.assign({}, feedback)
        copy[group] = text
        feedback = copy
    }
    function mark(group) {
        if (syncing || !initialized) return
        const copy = Object.assign({}, dirty)
        copy[group] = true
        dirty = copy
        message(group, "")
    }
    function clean(group) {
        const copy = Object.assign({}, dirty)
        copy[group] = false
        dirty = copy
    }
    function syncValues(force) {
        if (!loaded) return
        const values = settings.values
        syncing = true
        if (!dirty.download || force === "download") {
            concurrency.value = values.download_concurrency
            workers.value = values.max_workers_per_video
            slowRequeue.value = values.slow_requeue_kbps
            speed.text = String(values.speed_limit_mbps || 0)
            autoRetry.value = values.auto_retry_count || 0
            schedule.text = values.download_schedule || ""
            minimumFree.text = String(values.minimum_free_gb === undefined ? 0.5 : values.minimum_free_gb)
        }
        if (!dirty.output || force === "output") {
            choose(resolution, values.resolution)
            choose(filename, values.filename_mode)
            filenameTemplate.text = values.filename_template || "{title}"
        }
        if (!dirty.subtitles || force === "subtitles") {
            choose(subtitles, values.subtitle_mode)
            choose(quality, values.recognition_quality)
        }
        if (!dirty.proxy || force === "proxy") {
            choose(proxyMode, values.proxy_mode)
            proxy.text = values.proxy_url
        }
        if (!dirty.appearance || force === "appearance") {
            choose(theme, values.theme)
            choose(language, values.lang)
        }
        if (!dirty.discovery || force === "discovery") {
            const order = values.browse_site_order || []
            if (JSON.stringify(siteOrder) !== JSON.stringify(order)) siteOrder = order
            defaultSite = values.browse_default_site || ""
        }
        syncing = false
    }
    function save(group, values) {
        message(group, "")
        settings.saveGroup(group, values)
    }
    function moveSite(direction) {
        const order = siteOrder.slice()
        const index = siteOrderChoice.currentIndex
        const target = index + direction
        const site = order[index]
        order[index] = order[target]
        order[target] = site
        siteOrder = order
        siteOrderChoice.currentIndex = target
        mark("discovery")
    }
    function systemProxyText() {
        const status = settings.systemProxy.status || "unknown"
        const text = i18n.strings["qt_proxy_status_" + status] || i18n.strings.qt_proxy_status_unknown
        return text.replace("{endpoint}", settings.systemProxy.endpoint || "")
    }
    function syncProfile() {
        if (!settings.profile.provider) return
        choose(provider, settings.profile.provider)
        endpoint.text = settings.profile.base_url || ""
        translationModel.text = settings.profile.model || ""
        apiKey.clear()
        clearKey.checked = false
        clean("translation")
    }
    function syncCloudflare() {
        if (!settings.cloudflare.host) return
        cfHost.model = settings.cloudflare.available || []
        choose(cfHost, settings.cloudflare.host)
        cfAgent.text = settings.cloudflare.ua || ""
        cfCookie.clear()
        clean("cloudflare")
    }
    Component.onCompleted: { syncValues(""); syncProfile(); syncCloudflare(); initialized = true }
    Connections {
        target: settings
        function onValuesChanged() { pane.syncValues("") }
        function onGroupSaved(group) {
            if (group === "theme") {
                pane.syncing = true
                pane.choose(theme, settings.values.theme)
                pane.syncing = false
                if (language.currentText === settings.values.lang) {
                    pane.clean("appearance")
                    pane.message("appearance", i18n.strings.qt_settings_saved)
                }
                return
            }
            pane.clean(group)
            pane.syncValues(group)
            pane.message(group, i18n.strings.qt_settings_saved)
        }
        function onGroupError(group, message) {
            pane.message(group, i18n.strings.qt_settings_error.replace("{message}", message))
        }
        function onProfileChanged() { pane.syncProfile() }
        function onCloudflareChanged() { pane.syncCloudflare() }
    }
    ColumnLayout {
        width: pane.availableWidth
        spacing: 16
        enabled: !controller.closing
        Label { text: i18n.strings.tab_settings; font.pixelSize: 22; font.bold: true; Layout.fillWidth: true }
        Label { text: i18n.strings.qt_settings_intro; wrapMode: Text.Wrap; Layout.fillWidth: true }
        Label {
            objectName: "settingsBusyLabel"
            visible: settings.busy
            text: pane.loaded ? i18n.strings.qt_settings_busy : i18n.strings.qt_settings_loading
            wrapMode: Text.Wrap; Layout.fillWidth: true
        }
        GridLayout {
            id: cards
            objectName: "settingsCards"
            columns: pane.availableWidth >= 1060 ? 2 : 1
            uniformCellWidths: true
            columnSpacing: 16; rowSpacing: 16
            Layout.fillWidth: true

            SettingsCard {
                objectName: "directorySettingsCard"
                visible: !pane.watcherOnly
                Layout.columnSpan: cards.columns
                heading: i18n.strings.qt_save_to
                description: i18n.strings.qt_directory_scope
                DestinationBar {
                    directory: pane.destination
                    onChooseRequested: pane.chooseDirectoryRequested()
                    onOpenRequested: controller.openFolder(pane.destination)
                }
            }
            SettingsCard {
                objectName: "downloadSettingsCard"
                heading: i18n.strings.qt_settings_performance
                description: i18n.strings.qt_help_performance
                enabled: pane.loaded && !(settings.busy && settings.busyGroup === "download")
                GridLayout {
                    columns: width >= 520 ? 2 : 1; uniformCellWidths: true; columnSpacing: 18; rowSpacing: 16; Layout.fillWidth: true
                    SettingField {
                        label: i18n.strings.concurrent_setting; hint: i18n.strings.qt_help_concurrency; visible: !pane.watcherOnly
                        SpinBox { id: concurrency; objectName: "downloadConcurrencyInput"; from: 1; to: 32; editable: true; Layout.fillWidth: true; onValueChanged: pane.mark("download") }
                    }
                    SettingField {
                        label: i18n.strings.max_workers_per_video_setting; hint: i18n.strings.qt_help_workers
                        SpinBox { id: workers; objectName: "downloadWorkersInput"; from: 1; to: 16; editable: true; Layout.fillWidth: true; onValueChanged: pane.mark("download") }
                    }
                    SettingField {
                        label: i18n.strings.qt_speed; hint: i18n.strings.qt_help_speed
                        TextField { id: speed; objectName: "downloadSpeedInput"; text: "0"; Layout.fillWidth: true; validator: DoubleValidator { bottom: 0; top: 10000; locale: "C" } onTextChanged: pane.mark("download") }
                    }
                    SettingField {
                        label: i18n.strings.slow_requeue_setting; hint: i18n.strings.qt_help_slow; details: i18n.strings.slow_requeue_desc.replace("{grace}", "60").replace("{n}", "3"); visible: !pane.watcherOnly
                        SpinBox { id: slowRequeue; objectName: "slowRequeueInput"; from: 0; to: 100000; editable: true; Layout.fillWidth: true; onValueChanged: pane.mark("download") }
                    }
                }
                SettingField { label: i18n.strings.auto_retry_setting; hint: i18n.strings.auto_retry_desc; visible: !pane.watcherOnly
                    SpinBox { id: autoRetry; from: 0; to: 10; onValueChanged: pane.mark("download") }
                }
                SettingField { label: i18n.strings.download_schedule_setting; hint: i18n.strings.download_schedule_desc; visible: !pane.watcherOnly
                    TextField { id: schedule; placeholderText: "HH:MM"; Layout.fillWidth: true; onTextEdited: pane.mark("download") }
                }
                SettingField { label: i18n.strings.minimum_free_setting; hint: i18n.strings.minimum_free_desc; visible: !pane.watcherOnly
                    TextField { id: minimumFree; validator: DoubleValidator { bottom: 0; top: 1024; locale: "C" } Layout.fillWidth: true; onTextEdited: pane.mark("download") }
                }
                SettingsActions {
                    group: "download"; buttonObjectName: "saveDownloadSettingsButton"
                    buttonText: i18n.strings.qt_save_download; valid: speed.acceptableInput && minimumFree.acceptableInput
                    dirty: !!pane.dirty.download; feedback: pane.feedback.download || ""
                    onSaveRequested: {
                        const values = {max_workers_per_video: workers.value, speed_limit_mbps: Number(speed.text)}
                        if (!pane.watcherOnly) { values.download_concurrency = concurrency.value; values.slow_requeue_kbps = slowRequeue.value; values.auto_retry_count = autoRetry.value; values.download_schedule = schedule.text; values.minimum_free_gb = Number(minimumFree.text) }
                        pane.save("download", values)
                    }
                }
            }
            SettingsCard {
                objectName: "completionNotificationSettings"
                visible: !pane.watcherOnly
                heading: i18n.strings.qt_completion_settings
                description: i18n.strings.qt_completion_settings_help
                enabled: pane.loaded && !settings.busy
                CheckBox {
                    id: notifyComplete
                    objectName: "notifyOnComplete"
                    text: i18n.strings.qt_completion_enable
                    checked: settings.values.notify_on_complete !== false
                    onClicked: pane.save("completion", {notify_on_complete: checked})
                }
                RowLayout {
                    Layout.fillWidth: true
                    enabled: notifyComplete.checked
                    ComboBox {
                        id: completionStyle
                        objectName: "completionNotificationStyle"
                        model: ["strip", "card", "tasks"]
                        currentIndex: Math.max(0, model.indexOf(settings.values.completion_notification_style))
                        Layout.fillWidth: true
                        Accessible.name: i18n.strings.qt_completion_style
                        displayText: i18n.strings["qt_completion_style_" + currentText] || ""
                        delegate: ItemDelegate {
                            required property string modelData
                            width: completionStyle.width
                            text: i18n.strings["qt_completion_style_" + modelData]
                        }
                        onActivated: pane.save("completion", {completion_notification_style: currentText})
                    }
                    Button {
                        objectName: "previewCompletionNotification"
                        text: i18n.strings.qt_completion_preview
                        onClicked: pane.previewCompletionRequested()
                    }
                }
                Label {
                    text: pane.feedback.completion || ""
                    visible: text.length > 0
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                }
            }
            SettingsCard {
                objectName: "outputSettingsCard"
                heading: i18n.strings.qt_settings_output
                description: i18n.strings.qt_settings_new_jobs
                enabled: pane.loaded && !(settings.busy && settings.busyGroup === "output")
                GridLayout {
                    columns: width >= 520 ? 2 : 1; uniformCellWidths: true; columnSpacing: 18; rowSpacing: 16; Layout.fillWidth: true
                    SettingField {
                        label: i18n.strings.resolution_setting; hint: i18n.strings.qt_help_resolution; visible: !pane.watcherOnly
                        ChoiceBox { id: resolution; objectName: "resolutionChoice"; model: ["highest", "lowest", "1080", "720", "480", "360"]; Layout.fillWidth: true; onCurrentIndexChanged: pane.mark("output") }
                    }
                    SettingField {
                        label: i18n.strings.filename_mode_setting; hint: i18n.strings.qt_help_filename
                        ChoiceBox { id: filename; objectName: "filenameChoice"; model: ["full-title", "code-only"]; Layout.fillWidth: true; onCurrentIndexChanged: pane.mark("output") }
                    }
                }
                SettingField { label: i18n.strings.filename_template_setting; hint: i18n.strings.filename_template_desc
                    TextField { id: filenameTemplate; Layout.fillWidth: true; onTextEdited: pane.mark("output") }
                }
                SettingsActions {
                    group: "output"; buttonObjectName: "saveOutputSettingsButton"
                    dirty: !!pane.dirty.output; feedback: pane.feedback.output || ""
                    onSaveRequested: {
                        const values = {filename_mode: filename.currentText, filename_template: filenameTemplate.text}
                        if (!pane.watcherOnly) values.resolution = resolution.currentText
                        pane.save("output", values)
                    }
                }
            }
            SettingsCard {
                objectName: "proxySettingsCard"
                heading: i18n.strings.proxy_card_title
                description: i18n.strings.qt_proxy_scope
                enabled: pane.loaded && !(settings.busy && settings.busyGroup === "proxy")
                SettingField {
                    label: i18n.strings.qt_proxy_mode
                    hint: proxyMode.currentText === "manual" ? i18n.strings.qt_proxy_manual_help : proxyMode.currentText === "system" ? i18n.strings.qt_proxy_system_help : i18n.strings.qt_proxy_direct_help
                    ChoiceBox {
                        id: proxyMode; objectName: "proxyModeChoice"; model: ["direct", "system", "manual"]
                        labels: ({direct: i18n.strings.qt_direct, system: i18n.strings.qt_proxy_system, manual: i18n.strings.qt_manual})
                        Layout.fillWidth: true
                        onCurrentIndexChanged: pane.mark("proxy")
                    }
                }
                SettingField {
                    label: i18n.strings.qt_proxy_address
                    hint: i18n.strings.qt_proxy_example
                    visible: proxyMode.currentText === "manual"
                    TextField {
                        id: proxy; objectName: "proxyUrlInput"; Layout.fillWidth: true
                        placeholderText: "http://127.0.0.1:7890"
                        echoMode: revealProxy.checked ? TextInput.Normal : TextInput.Password
                        selectByMouse: true
                        onTextChanged: pane.mark("proxy")
                    }
                    CheckBox { id: revealProxy; objectName: "showProxyAddress"; text: i18n.strings.qt_proxy_reveal; Layout.fillWidth: true }
                    Label {
                        objectName: "proxyValidationLabel"
                        text: settings.validateProxyUrl(proxy.text) === "empty" ? i18n.strings.qt_proxy_required : i18n.strings.qt_proxy_invalid
                        visible: settings.validateProxyUrl(proxy.text) !== "valid"
                        wrapMode: Text.Wrap; Layout.fillWidth: true
                    }
                }
                ColumnLayout {
                    visible: proxyMode.currentText === "system"; Layout.fillWidth: true
                    Label { objectName: "systemProxyStatus"; text: pane.systemProxyText(); wrapMode: Text.Wrap; Layout.fillWidth: true }
                    Button {
                        objectName: "refreshSystemProxyButton"
                        text: i18n.strings.qt_proxy_refresh; enabled: !settings.busy
                        onClicked: { pane.message("proxy-detect", ""); settings.refreshSystemProxy() }
                    }
                    Label { text: pane.feedback["proxy-detect"] || ""; visible: text.length > 0; wrapMode: Text.Wrap; Layout.fillWidth: true }
                }
                SettingsActions {
                    group: "proxy"; buttonObjectName: "saveProxySettingsButton"
                    dirty: !!pane.dirty.proxy; feedback: pane.feedback.proxy || ""
                    valid: proxyMode.currentText !== "manual" || settings.validateProxyUrl(proxy.text) === "valid"
                    onSaveRequested: {
                        const values = {proxy_mode: proxyMode.currentText}
                        if (proxyMode.currentText === "manual") values.proxy_url = proxy.text
                        pane.save("proxy", values)
                    }
                }
            }
            SettingsCard {
                objectName: "appearanceSettingsCard"
                heading: i18n.strings.qt_settings_appearance
                enabled: pane.loaded && !(settings.busy && settings.busyGroup === "appearance")
                GridLayout {
                    columns: width >= 520 ? 2 : 1; uniformCellWidths: true; columnSpacing: 18; rowSpacing: 16; Layout.fillWidth: true
                    SettingField {
                        label: i18n.strings.qt_theme; hint: i18n.strings.qt_help_theme
                        ChoiceBox { id: theme; objectName: "themeChoice"; model: ["system", "light", "dark"]; Layout.fillWidth: true; onCurrentIndexChanged: pane.mark("appearance") }
                    }
                    SettingField {
                        label: i18n.strings.lang_label; hint: i18n.strings.qt_help_language
                        ChoiceBox { id: language; objectName: "languageChoice"; model: ["en", "zh", "zh-Hans", "ja", "th"]; labels: ({en: "English", zh: "繁體中文", "zh-Hans": "简体中文", ja: "日本語", th: "ไทย"}); Layout.fillWidth: true; onCurrentIndexChanged: pane.mark("appearance") }
                    }
                }
                SettingsActions {
                    group: "appearance"; buttonObjectName: "saveAppearanceSettingsButton"
                    dirty: !!pane.dirty.appearance; feedback: pane.feedback.appearance || ""
                    onSaveRequested: pane.save("appearance", {theme: theme.currentText, lang: language.currentText})
                }
            }
            SettingsCard {
                objectName: "subtitleSettingsCard"
                heading: i18n.strings.qt_settings_subtitles
                description: i18n.strings.qt_settings_new_jobs
                Layout.columnSpan: cards.columns
                ColumnLayout {
                    Layout.fillWidth: true
                    enabled: pane.loaded && !(settings.busy && settings.busyGroup === "subtitles")
                    GridLayout {
                        columns: width >= 520 ? 2 : 1; uniformCellWidths: true; columnSpacing: 18; rowSpacing: 16; Layout.fillWidth: true
                        SettingField {
                            label: i18n.strings.subtitle_setting; hint: i18n.strings.qt_help_subtitles; visible: !pane.watcherOnly
                            ChoiceBox { id: subtitles; objectName: "subtitleModeChoice"; model: ["none", "ja", "en", "zh", "all"]; Layout.fillWidth: true; onCurrentIndexChanged: pane.mark("subtitles") }
                        }
                        SettingField {
                            label: i18n.strings.recognition_quality_setting; hint: i18n.strings.qt_help_quality
                            ChoiceBox { id: quality; objectName: "recognitionQualityChoice"; model: ["auto", "quality", "balanced", "fast"]; Layout.fillWidth: true; onCurrentIndexChanged: pane.mark("subtitles") }
                        }
                    }
                    SettingsActions {
                        group: "subtitles"; buttonObjectName: "saveSubtitleSettingsButton"
                        dirty: !!pane.dirty.subtitles; feedback: pane.feedback.subtitles || ""
                        onSaveRequested: {
                            const values = {recognition_quality: quality.currentText}
                            if (!pane.watcherOnly) values.subtitle_mode = subtitles.currentText
                            pane.save("subtitles", values)
                        }
                    }
                }
                Rectangle { Layout.fillWidth: true; height: 1; color: palette.mid }
                Label { text: i18n.strings.translation_dialog_title; font.bold: true; wrapMode: Text.Wrap; Layout.fillWidth: true }
                Label { text: i18n.strings.qt_translation_help; wrapMode: Text.Wrap; Layout.fillWidth: true }
                GridLayout {
                    columns: width >= 620 ? 2 : 1; uniformCellWidths: true; columnSpacing: 18; rowSpacing: 16; Layout.fillWidth: true
                    enabled: !settings.busy
                    SettingField {
                        label: i18n.strings.translation_provider_setting; hint: i18n.strings.qt_help_translation_provider
                        ChoiceBox { id: provider; objectName: "translationProvider"; model: ["local", "openai", "anthropic", "gemini", "openai-compatible"]; Layout.fillWidth: true; onActivated: settings.loadProfile(currentText) }
                    }
                    SettingField {
                        label: i18n.strings.translation_compatible_preset; hint: i18n.strings.qt_help_translation_preset; visible: provider.currentText === "openai-compatible"
                        ComboBox {
                            id: preset; objectName: "translationPreset"; Layout.fillWidth: true; palette.dark: palette.buttonText
                            property var presets: settings.compatiblePresets()
                            model: [i18n.strings.translation_compatible_custom].concat(presets.map(item => item.name))
                            onActivated: if (currentIndex > 0) { endpoint.text = presets[currentIndex - 1].base_url; translationModel.text = presets[currentIndex - 1].model }
                        }
                    }
                    SettingField {
                        label: i18n.strings.translation_base_url_label; hint: i18n.strings.qt_help_translation_endpoint; visible: provider.currentText !== "local"
                        TextField { id: endpoint; objectName: "translationEndpoint"; Layout.fillWidth: true; onTextEdited: pane.mark("translation") }
                    }
                    SettingField {
                        label: i18n.strings.translation_model_label; hint: i18n.strings.qt_help_translation_model; visible: provider.currentText !== "local"
                        TextField { id: translationModel; objectName: "translationModel"; Layout.fillWidth: true; onTextEdited: pane.mark("translation") }
                    }
                    SettingField {
                        label: i18n.strings.translation_api_key_label; visible: provider.currentText !== "local"
                        TextField { id: apiKey; objectName: "translationApiKey"; Layout.fillWidth: true; echoMode: TextInput.Password; placeholderText: i18n.strings.translation_api_key_placeholder; onTextEdited: pane.mark("translation") }
                    }
                }
                CheckBox { id: clearKey; text: i18n.strings.qt_clear_key; visible: provider.currentText !== "local"; enabled: !settings.busy; Layout.fillWidth: true; onToggled: pane.mark("translation") }
                Label { text: i18n.strings.qt_key_help.replace("{source}", i18n.strings["qt_key_" + (settings.profile.key_source || "none")] || settings.profile.key_source); wrapMode: Text.Wrap; Layout.fillWidth: true }
                SettingsActions {
                    group: "translation"; buttonObjectName: "saveTranslationSettingsButton"; buttonText: i18n.strings.qt_save_translation
                    feedback: pane.feedback.translation || ""
                    dirty: !!pane.dirty.translation
                    onSaveRequested: { pane.message("translation", ""); settings.saveProfile({provider: provider.currentText, base_url: endpoint.text, model: translationModel.text, api_key: apiKey.text || null, clear_key: clearKey.checked}) }
                }
            }
            SettingsCard {
                objectName: "cloudflareSettingsCard"
                heading: i18n.strings.cf_card_title
                description: i18n.strings.cf_card_desc
                Layout.columnSpan: cards.columns
                GridLayout {
                    columns: width >= 620 ? 2 : 1; uniformCellWidths: true; columnSpacing: 18; rowSpacing: 16; Layout.fillWidth: true
                    enabled: !settings.busy
                    SettingField {
                        label: i18n.strings.cf_host_label; hint: i18n.strings.qt_help_cf_host
                        ComboBox { id: cfHost; objectName: "cloudflareHost"; editable: true; Layout.fillWidth: true; palette.dark: palette.buttonText; onActivated: settings.loadCloudflare(currentText) }
                    }
                    SettingField {
                        label: i18n.strings.cf_cookie_label; hint: i18n.strings.qt_help_cf_cookie
                        TextField { id: cfCookie; objectName: "cloudflareCookie"; Layout.fillWidth: true; echoMode: TextInput.Password; placeholderText: i18n.strings.qt_cf_blank; onTextEdited: pane.mark("cloudflare") }
                    }
                    SettingField {
                        label: i18n.strings.cf_ua_label; hint: i18n.strings.qt_help_cf_agent
                        TextField { id: cfAgent; objectName: "cloudflareAgent"; Layout.fillWidth: true; onTextEdited: pane.mark("cloudflare") }
                    }
                }
                Label { text: settings.cloudflare.has_cookie ? i18n.strings.qt_cf_present : i18n.strings.qt_cf_absent; wrapMode: Text.Wrap; Layout.fillWidth: true }
                Flow {
                    Layout.fillWidth: true; spacing: 10
                    Button { text: i18n.strings.cf_save; enabled: !settings.busy; onClicked: { pane.message("cloudflare", ""); settings.saveCloudflare({host: cfHost.currentText, cookie: cfCookie.text || null, ua: cfAgent.text}) } }
                    Button { text: i18n.strings.cf_clear; enabled: !settings.busy; onClicked: { pane.message("cloudflare", ""); settings.saveCloudflare({host: cfHost.currentText, clear: true}) } }
                }
                Label { text: pane.feedback.cloudflare || ""; visible: text.length > 0; wrapMode: Text.Wrap; Layout.fillWidth: true }
                Label { text: settings.cloudflare.hosts && settings.cloudflare.hosts.length ? i18n.strings.cf_status.replace("{hosts}", settings.cloudflare.hosts.join(", ")) : i18n.strings.cf_status_none; wrapMode: Text.Wrap; Layout.fillWidth: true }
                CheckBox { id: cfHelp; text: i18n.strings.qt_cf_help; Layout.fillWidth: true }
                Label { visible: cfHelp.checked; text: i18n.strings.cf_help; wrapMode: Text.Wrap; Layout.fillWidth: true }
            }
            SettingsCard {
                heading: i18n.strings.update_card_title
                Label { text: i18n.strings.update_current.replace("{version}", updates.currentVersion); wrapMode: Text.Wrap; Layout.fillWidth: true }
                Label { text: updates.status; wrapMode: Text.Wrap; Layout.fillWidth: true }
                CheckBox {
                    objectName: "disableAutomaticUpdate"
                    text: i18n.strings.sub_disable_update
                    checked: !!settings.values.disable_auto_update
                    enabled: pane.loaded && !settings.busy
                    onClicked: settings.saveGroup("updates", {disable_auto_update: checked})
                }
                Label { text: i18n.strings.sub_disable_update_help; wrapMode: Text.Wrap; Layout.fillWidth: true }
                Label { visible: !updates.canApply; text: updates.sourceBuild ? i18n.strings.update_from_source : i18n.strings.qt_update_preview; wrapMode: Text.Wrap; Layout.fillWidth: true }
                Flow {
                    Layout.fillWidth: true; spacing: 10
                    Button { text: i18n.strings.update_check_btn; enabled: !updates.busy; onClicked: updates.check() }
                    Button { text: i18n.strings.update_now_btn; visible: updates.canApply; enabled: updates.available && !updates.busy; onClicked: updates.download() }
                    Button { text: i18n.strings.qt_release_page; enabled: updates.releaseUrl.length > 0; onClicked: Qt.openUrlExternally(updates.releaseUrl) }
                }
            }
            SettingsCard {
                visible: pane.subscriptionsEnabled
                heading: i18n.strings.sub_mode
                CheckBox {
                    objectName: "subscription_check_on_startup"
                    text: i18n.strings.sub_subscription_check_on_startup
                    checked: !!settings.values.subscription_check_on_startup
                    enabled: pane.loaded && !settings.busy
                    onClicked: settings.saveGroup("subscriptions", {subscription_check_on_startup: checked})
                }
                Label {
                    text: i18n.strings.sub_startup_check_help
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                }
                ComboBox {
                    id: subscriptionMode
                    objectName: "subscriptionMode"
                    model: ["confirm", "silent", "off"]
                    currentIndex: Math.max(0, model.indexOf(settings.values.subscription_mode))
                    enabled: pane.loaded && !settings.busy
                    displayText: i18n.strings["sub_mode_" + currentText]
                    delegate: ItemDelegate {
                        required property string modelData
                        width: subscriptionMode.width
                        text: i18n.strings["sub_mode_" + modelData]
                    }
                    Layout.preferredWidth: Math.min(pane.availableWidth - 48, 380)
                    onActivated: settings.saveGroup("subscriptions", {subscription_mode: currentText})
                }
                Label {
                    text: i18n.strings.sub_off_help
                    visible: settings.values.subscription_mode === "off"
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                }
            }
            SettingsCard {
                visible: pane.subscriptionsEnabled
                heading: i18n.strings.sub_block_settings
                Repeater {
                    model: ["block_subscription", "block_browse", "block_browse_single", "block_browse_batch",
                            "block_links", "block_file_import", "block_clipboard", "block_retry", "block_resume"]
                    CheckBox {
                        required property string modelData
                        objectName: modelData
                        text: i18n.strings["sub_" + modelData]
                        checked: !!settings.values[modelData]
                        enabled: pane.loaded && !settings.busy &&
                                 (!modelData.startsWith("block_browse_") || !!settings.values.block_browse)
                        onClicked: {
                            const values = {}
                            values[modelData] = checked
                            settings.saveGroup("subscriptions", values)
                        }
                    }
                }
                ComboBox {
                    id: unknownCreator
                    model: ["hold", "ask"]
                    currentIndex: Math.max(0, model.indexOf(settings.values.unknown_artist))
                    enabled: pane.loaded && !settings.busy
                    displayText: i18n.strings["sub_unknown_" + currentText]
                    delegate: ItemDelegate {
                        required property string modelData
                        width: unknownCreator.width
                        text: i18n.strings["sub_unknown_" + modelData]
                    }
                    Layout.preferredWidth: Math.min(pane.availableWidth - 48, 400)
                    onActivated: settings.saveGroup("subscriptions", {unknown_artist: currentText})
                }
            }
            SettingsCard {
                visible: !pane.watcherOnly
                heading: i18n.strings.qt_discover
                objectName: "discoverySettingsCard"
                ColumnLayout {
                    Layout.fillWidth: true
                    enabled: pane.loaded && !settings.busy
                    Label { text: i18n.strings.qt_default_discovery_site }
                    ComboBox {
                        objectName: "defaultDiscoverySite"
                        Accessible.name: i18n.strings.qt_default_discovery_site
                        model: pane.siteOrder
                        currentIndex: pane.siteOrder.indexOf(pane.defaultSite)
                        onActivated: {
                            pane.defaultSite = currentText
                            pane.mark("discovery")
                        }
                    }
                    Label { text: i18n.strings.qt_discovery_site_order; Layout.topMargin: 8 }
                    ListView {
                        id: siteOrderChoice
                        objectName: "discoverySiteOrder"
                        Accessible.name: i18n.strings.qt_discovery_site_order
                        Layout.fillWidth: true
                        Layout.preferredHeight: contentHeight
                        interactive: false
                        keyNavigationEnabled: true
                        activeFocusOnTab: true
                        model: pane.siteOrder
                        delegate: ItemDelegate {
                            required property int index
                            required property string modelData
                            width: ListView.view.width
                            text: modelData
                            highlighted: ListView.isCurrentItem
                            onClicked: siteOrderChoice.currentIndex = index
                        }
                    }
                    RowLayout {
                        Button {
                            objectName: "discoverySiteUp"
                            text: i18n.strings.qt_move_site_up
                            enabled: siteOrderChoice.currentIndex > 0
                            onClicked: pane.moveSite(-1)
                        }
                        Button {
                            objectName: "discoverySiteDown"
                            text: i18n.strings.qt_move_site_down
                            enabled: siteOrderChoice.currentIndex >= 0 && siteOrderChoice.currentIndex < pane.siteOrder.length - 1
                            onClicked: pane.moveSite(1)
                        }
                    }
                }
                SettingsActions {
                    group: "discovery"
                    dirty: !!pane.dirty.discovery
                    valid: dirty
                    buttonObjectName: "saveDiscoverySettings"
                    feedback: pane.feedback.discovery || ""
                    onSaveRequested: pane.save(group, {browse_site_order: pane.siteOrder, browse_default_site: pane.defaultSite})
                }
            }
            SettingsCard {
                visible: pane.subscriptionsEnabled
                heading: i18n.strings.sub_selection
                Repeater {
                    model: ["select_skip_downloaded", "select_skip_blacklist", "browse_refresh_after_creator_edit"]
                    CheckBox {
                        required property string modelData
                        objectName: modelData
                        text: i18n.strings["sub_" + modelData]
                        checked: !!settings.values[modelData]
                        enabled: pane.loaded && !settings.busy
                        onClicked: {
                            const values = {}
                            values[modelData] = checked
                            settings.saveGroup("subscriptions", values)
                        }
                    }
                }
            }
            SettingsCard {
                visible: !pane.watcherOnly
                heading: i18n.strings.queue_card_title
                description: i18n.strings.queue_card_desc
                TextField { text: controller.queuePath; readOnly: true; Layout.fillWidth: true }
                Flow {
                    Layout.fillWidth: true; spacing: 10
                    Button { text: i18n.strings.open_queue_folder; onClicked: Qt.openUrlExternally(controller.folderUrl(controller.queueFolder)) }
                    Button { text: i18n.strings.qt_clear_tasks; onClicked: pane.clearQueueRequested() }
                }
            }
        }
    }
}

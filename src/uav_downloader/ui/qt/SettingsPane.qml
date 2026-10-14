import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ScrollView {
    id: pane
    objectName: "settingsScroll"
    signal clearQueueRequested()
    property bool watcherOnly: false
    clip: true
    contentWidth: availableWidth
    function choose(control, value) {
        const index = control.model.indexOf(value)
        if (index >= 0) control.currentIndex = index
    }
    Connections {
        target: settings
        function onValuesChanged() {
            if (!settings.values.resolution) return
            const values = settings.values
            pane.choose(resolution, values.resolution)
            pane.choose(subtitles, values.subtitle_mode)
            pane.choose(quality, values.recognition_quality)
            pane.choose(filename, values.filename_mode)
            pane.choose(proxyMode, values.proxy_mode)
            pane.choose(theme, values.theme)
            pane.choose(language, values.lang)
            concurrency.value = values.download_concurrency
            workers.value = values.max_workers_per_video
            slowRequeue.value = values.slow_requeue_kbps
            proxy.text = values.proxy_url
        }
        function onProfileChanged() {
            pane.choose(provider, settings.profile.provider)
            endpoint.text = settings.profile.base_url
            translationModel.text = settings.profile.model
            apiKey.clear()
            clearKey.checked = false
        }
        function onSaved() { savedLabel.text = i18n.strings.proxy_saved }
        function onCloudflareChanged() {
            cfHost.model = settings.cloudflare.available
            pane.choose(cfHost, settings.cloudflare.host)
            cfAgent.text = settings.cloudflare.ua
            cfCookie.clear()
        }
    }
    ColumnLayout {
        width: pane.availableWidth; spacing: 12
        enabled: !settings.busy && !controller.closing
        Label { text: i18n.strings.download_settings; font.pixelSize: 20 }
        GridLayout {
            columns: pane.availableWidth < 1150 ? 2 : 4; columnSpacing: 16; rowSpacing: 10
            Label { text: i18n.strings.concurrent_setting; visible: !pane.watcherOnly }
            SpinBox { id: concurrency; from: 1; to: 32; editable: true; visible: !pane.watcherOnly }
            Label { text: i18n.strings.max_workers_per_video_setting }
            SpinBox { id: workers; from: 1; to: 16; editable: true }
            Label { text: i18n.strings.slow_requeue_setting; visible: !pane.watcherOnly }
            SpinBox { id: slowRequeue; objectName: "slowRequeueInput"; from: 0; to: 100000; editable: true; visible: !pane.watcherOnly }
            Label { text: i18n.strings.resolution_setting; visible: !pane.watcherOnly }
            ChoiceBox { id: resolution; model: ["highest", "lowest", "1080", "720", "480", "360"]; visible: !pane.watcherOnly }
            Label { text: i18n.strings.filename_mode_setting }
            ChoiceBox { id: filename; model: ["full-title", "code-only"] }
            Label { text: i18n.strings.subtitle_setting; visible: !pane.watcherOnly }
            ChoiceBox { id: subtitles; objectName: "subtitleModeChoice"; model: ["none", "ja", "en", "zh", "all"]; visible: !pane.watcherOnly }
            Label { text: i18n.strings.recognition_quality_setting }
            ChoiceBox { id: quality; model: ["auto", "quality", "balanced", "fast"] }
            Label { text: i18n.strings.qt_theme }
            ChoiceBox { id: theme; model: ["system", "light", "dark"] }
            Label { text: i18n.strings.qt_speed }
            TextField { id: speed; text: "0"; validator: DoubleValidator { bottom: 0; top: 10000; locale: "C" } }
            Label { text: i18n.strings.proxy_card_title }
            ChoiceBox { id: proxyMode; model: ["direct", "system", "manual"] }
            TextField { id: proxy; Layout.columnSpan: 2; Layout.fillWidth: true; enabled: proxyMode.currentText === "manual"; placeholderText: "http://127.0.0.1:7890"; echoMode: TextInput.PasswordEchoOnEdit }
            Label { text: i18n.strings.lang_label }
            ChoiceBox { id: language; objectName: "languageChoice"; model: ["en", "zh", "zh-Hans", "ja"]; labels: ({en: "English", zh: "繁體中文", "zh-Hans": "简体中文", ja: "日本語"}) }
        }
        Label { text: i18n.strings.proxy_help; wrapMode: Text.Wrap; Layout.fillWidth: true }
        Label { text: i18n.strings.qt_session_help; wrapMode: Text.Wrap; Layout.fillWidth: true }
        Label { text: i18n.strings.slow_requeue_desc.replace("{grace}", "60").replace("{n}", "3"); visible: !pane.watcherOnly; wrapMode: Text.Wrap; Layout.fillWidth: true }
        RowLayout {
            Button {
                objectName: "saveDownloadSettingsButton"
                text: i18n.strings.qt_save_download; enabled: speed.acceptableInput
                onClicked: {
                    savedLabel.text = ""
                    const values = {resolution: resolution.currentText, subtitle_mode: subtitles.currentText,
                        recognition_quality: quality.currentText, filename_mode: filename.currentText,
                        download_concurrency: concurrency.value, max_workers_per_video: workers.value,
                        proxy_mode: proxyMode.currentText, proxy_url: proxy.text, theme: theme.currentText, lang: language.currentText,
                        speed_limit_mbps: Number(speed.text)}
                    if (!pane.watcherOnly) values.slow_requeue_kbps = slowRequeue.value
                    if (pane.watcherOnly) {
                        delete values.resolution
                        delete values.subtitle_mode
                        delete values.download_concurrency
                    }
                    settings.save(values)
                }
            }
            Label { id: savedLabel }
        }
        Rectangle { Layout.fillWidth: true; height: 1; color: "#8490a5" }
        Label { text: i18n.strings.translation_dialog_title; font.pixelSize: 20 }
        Label { text: i18n.strings.qt_translation_help; wrapMode: Text.Wrap; Layout.fillWidth: true }
        GridLayout {
            columns: 2; Layout.fillWidth: true
            Label { text: i18n.strings.translation_provider_setting }
            ChoiceBox { id: provider; objectName: "translationProvider"; model: ["local", "openai", "anthropic", "gemini", "openai-compatible"]; onActivated: settings.loadProfile(currentText) }
            Label { text: i18n.strings.translation_compatible_preset; visible: provider.currentText === "openai-compatible" }
            ComboBox {
                id: preset; objectName: "translationPreset"; visible: provider.currentText === "openai-compatible"
                property var presets: settings.compatiblePresets()
                model: [i18n.strings.translation_compatible_custom].concat(presets.map(item => item.name))
                onActivated: if (currentIndex > 0) { endpoint.text = presets[currentIndex - 1].base_url; translationModel.text = presets[currentIndex - 1].model }
            }
            Label { text: i18n.strings.translation_base_url_label; visible: provider.currentText !== "local" }
            TextField { id: endpoint; objectName: "translationEndpoint"; visible: provider.currentText !== "local"; Layout.fillWidth: true }
            Label { text: i18n.strings.translation_model_label; visible: provider.currentText !== "local" }
            TextField { id: translationModel; objectName: "translationModel"; visible: provider.currentText !== "local"; Layout.fillWidth: true }
            Label { text: i18n.strings.translation_api_key_label; visible: provider.currentText !== "local" }
            TextField { id: apiKey; visible: provider.currentText !== "local"; Layout.fillWidth: true; echoMode: TextInput.Password; placeholderText: i18n.strings.translation_api_key_placeholder }
        }
        CheckBox { id: clearKey; text: i18n.strings.qt_clear_key; visible: provider.currentText !== "local" }
        Label { text: i18n.strings.qt_key_help.replace("{source}", i18n.strings["qt_key_" + (settings.profile.key_source || "none")] || settings.profile.key_source); wrapMode: Text.Wrap; Layout.fillWidth: true }
        Button {
            text: i18n.strings.qt_save_translation
            onClicked: {
                savedLabel.text = ""
                settings.saveProfile({provider: provider.currentText, base_url: endpoint.text,
                    model: translationModel.text, api_key: apiKey.text || null, clear_key: clearKey.checked})
                apiKey.clear()
            }
        }
        Rectangle { Layout.fillWidth: true; height: 1; color: "#8490a5" }
        Label { text: i18n.strings.cf_card_title; font.pixelSize: 20 }
        Label { text: i18n.strings.cf_card_desc; Layout.fillWidth: true; wrapMode: Text.Wrap }
        GridLayout {
            columns: 2; Layout.fillWidth: true
            Label { text: i18n.strings.cf_host_label }
            ComboBox { id: cfHost; editable: true; Layout.fillWidth: true; onActivated: settings.loadCloudflare(currentText) }
            Label { text: i18n.strings.cf_cookie_label }
            TextField { id: cfCookie; Layout.fillWidth: true; echoMode: TextInput.Password; placeholderText: i18n.strings.qt_cf_blank }
            Label { text: i18n.strings.cf_ua_label }
            TextField { id: cfAgent; Layout.fillWidth: true }
        }
        Label { text: settings.cloudflare.has_cookie ? i18n.strings.qt_cf_present : i18n.strings.qt_cf_absent }
        RowLayout {
            Button { text: i18n.strings.cf_save; onClicked: settings.saveCloudflare({host: cfHost.currentText, cookie: cfCookie.text || null, ua: cfAgent.text}) }
            Button { text: i18n.strings.cf_clear; onClicked: settings.saveCloudflare({host: cfHost.currentText, clear: true}) }
        }
        Label { text: settings.cloudflare.hosts && settings.cloudflare.hosts.length ? i18n.strings.cf_status.replace("{hosts}", settings.cloudflare.hosts.join(", ")) : i18n.strings.cf_status_none; Layout.fillWidth: true; wrapMode: Text.Wrap }
        CheckBox { id: cfHelp; text: i18n.strings.qt_cf_help }
        Label { visible: cfHelp.checked; text: i18n.strings.cf_help; Layout.fillWidth: true; wrapMode: Text.Wrap }
        Rectangle { Layout.fillWidth: true; height: 1; color: "#8490a5" }
        Label { text: i18n.strings.update_card_title; font.pixelSize: 20 }
        Label { text: i18n.strings.update_current.replace("{version}", updates.currentVersion) }
        Label { text: updates.status; Layout.fillWidth: true; wrapMode: Text.Wrap }
        Label { visible: !updates.canApply; text: updates.sourceBuild ? i18n.strings.update_from_source : i18n.strings.qt_update_preview; Layout.fillWidth: true; wrapMode: Text.Wrap }
        RowLayout {
            Button { text: i18n.strings.update_check_btn; enabled: !updates.busy; onClicked: updates.check() }
            Button { text: i18n.strings.update_now_btn; visible: updates.canApply; enabled: updates.available && !updates.busy; onClicked: updates.download() }
            Button { text: i18n.strings.qt_release_page; enabled: updates.releaseUrl.length > 0; onClicked: Qt.openUrlExternally(updates.releaseUrl) }
        }
        ColumnLayout {
        visible: !pane.watcherOnly; Layout.fillWidth: true
        Rectangle { Layout.fillWidth: true; height: 1; color: "#8490a5" }
        Label { text: i18n.strings.queue_card_title; font.pixelSize: 20 }
        Label { text: i18n.strings.queue_card_desc; Layout.fillWidth: true; wrapMode: Text.Wrap }
        TextField { text: controller.queuePath; readOnly: true; Layout.fillWidth: true }
        RowLayout {
            Button { text: i18n.strings.open_queue_folder; onClicked: Qt.openUrlExternally(controller.folderUrl(controller.queueFolder)) }
            Button { text: i18n.strings.clear_saved_queue; onClicked: pane.clearQueueRequested() }
        }
        }
    }
}

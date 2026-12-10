{#
    Copyright (C) 2026 Umur Gorur
    All rights reserved.

    Redistribution and use in source and binary forms, with or without
    modification, are permitted provided that the following conditions are met:

    1. Redistributions of source code must retain the above copyright notice,
       this list of conditions and the following disclaimer.

    2. Redistributions in binary form must reproduce the above copyright
       notice, this list of conditions and the following disclaimer in the
       documentation and/or other materials provided with the distribution.

    THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
    INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
    AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
    AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
    OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
    SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
    INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
    CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
    ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
    POSSIBILITY OF SUCH DAMAGE.
#}

<script>
    $(document).ready(function() {
        const data_get_map = {'frm_GeneralSettings': "/api/zapret/settings/get"};
        const isRussian = ((document.documentElement.lang || '').toLowerCase().indexOf('ru') === 0);
        const runtimeText = {
            title: isRussian ? 'Служба Zapret2' : 'Zapret2 Service',
            repositoryReleases: isRussian ? 'Релизы репозитория' : 'Repository Releases',
            started: isRussian ? 'Запущена' : 'Started',
            stopped: isRussian ? 'Остановлена' : 'Stopped',
            error: '{{ lang._("Error") }}',
            start: '{{ lang._("Start") }}',
            stop: '{{ lang._("Stop") }}',
            apply: isRussian ? 'Установить версию' : 'Install Version',
            applying: isRussian ? 'Применение…' : 'Applying…',
            installing: isRussian ? 'Установка…' : 'Installing…',
            loading: isRussian ? 'Загрузка…' : 'Loading…',
            unavailable: isRussian ? 'Недоступно' : 'Unavailable',
            notInstalled: isRussian ? 'Не установлен' : 'Not installed',
            statusUnavailable: isRussian
                ? 'Невозможно достоверно определить состояние службы'
                : 'The service state cannot be verified',
            operationFailed: isRussian
                ? 'Установка Zapret2 завершилась с ошибкой. Подробности: /var/log/zapret2/setup.log'
                : 'Zapret2 installation failed. See /var/log/zapret2/setup.log for details.',
            setupError: isRussian ? 'Ошибка установки Zapret2' : 'Zapret2 setup error',
            applyError: isRussian ? 'Ошибка применения настроек' : 'Settings Apply failed',
            serviceError: isRussian ? 'Ошибка управления службой' : 'Service operation failed',
            strategiesReview: isRussian
                ? 'Результат применения настроек не подтверждён. Не повторяйте применение до проверки состояния Shared Apply и службы.'
                : 'Settings Apply result is unconfirmed. Do not retry until Shared Apply and service state have been inspected.',
            applyReview: isRussian
                ? 'Результат обновления upstream не подтверждён. Обновите страницу и проверьте версию и службу перед повтором. Подробности: /var/log/zapret2/setup.log'
                : 'Upstream update result is unconfirmed. Reload and inspect the version and service before retrying. See /var/log/zapret2/setup.log.'
        };
        const extrasText = {
            install: isRussian ? 'Установить дополнительные ресурсы' : 'Install Additional Resources',
            remove: isRussian ? 'Удалить дополнительные ресурсы' : 'Remove Additional Resources',
            removePlanTitle: isRussian ? 'План удаления дополнительных ресурсов' : 'Additional Resources removal plan',
            removePlanInfo: isRussian ? 'Будут удалены дополнительные файлы: ' : 'Additional files selected for removal: ',
            removeWarning: isRussian
                ? 'Будут безвозвратно удалены только дополнительные Lua/BIN. Zapret2 будет остановлен и запущен с сохранёнными Strategies+Voice. Для подтверждения введите: '
                : 'Only additional Lua/BIN will be permanently deleted. Zapret2 will restart using saved Strategies+Voice. Type to confirm: ',
            removeConfirm: isRussian ? 'Подтвердить удаление' : 'Confirm removal',
            removeCancel: isRussian ? 'Отмена' : 'Cancel',
            removeRejected: isRussian ? 'Удаление отклонено. Проверьте состояние и повторно откройте актуальный план.' :
                'Removal rejected. Check the state and open a new plan before another request.',
            removeUncertain: isRussian ? 'Результат удаления не подтверждён. Не повторяйте запрос; проверьте состояние операции.' :
                'Removal outcome is unconfirmed. Do not repeat the request; inspect the operation state.',
            removeFailed: isRussian ? 'Удаление не завершено. Проверьте восстановление и журнал.' :
                'Removal failed. Review recovery state and the log.',
            removeRestored: isRussian
                ? 'Удаление не завершено. Исходные дополнительные ресурсы и состояние службы восстановлены.'
                : 'Removal failed. The original Additional Resources and service state were restored.',
            removeCompleted: isRussian ? 'Дополнительные ресурсы удалены' : 'Additional Resources removed',
            removeNoop: isRussian ? 'Дополнительных файлов для удаления нет.' : 'No additional resources require removal.',
            removePlanError: isRussian ? 'Не удалось получить подтверждённый план удаления. Файлы не изменены.' :
                'Could not obtain the verified removal plan. No files were changed.',
            firstStart: isRussian ? 'Сначала запустите Zapret2' : 'Start Zapret2 first',
            unavailable: isRussian ? 'Состояние ресурсов недоступно' : 'Resource status unavailable',
            notInstalled: isRussian ? 'Дополнительные ресурсы не установлены' : 'Additional Resources not installed',
            downloading: isRussian ? 'Загрузка ресурсов…' : 'Downloading resources…',
            verifying: isRussian ? 'Проверка файлов…' : 'Verifying resources…',
            installing: isRussian ? 'Установка и перезапуск Zapret2…' : 'Installing and restarting Zapret2…',
            recovering: isRussian ? 'Восстановление после ошибки…' : 'Restoring previous resources…',
            failed: isRussian ? 'Не удалось установить ресурсы' : 'Resource installation failed',
            restoreFailed: isRussian ? 'Не удалось восстановить прежнее состояние' : 'Previous state could not be restored',
            review: isRussian ? 'Требуется проверка результата перед повторной попыткой' :
                'Review the previous result before trying again',
            ready: isRussian ? 'Установлено' : 'Installed',
            restored: isRussian ? 'Дополнительные ресурсы восстановлены' : 'Additional Resources restored',
            removing: isRussian ? 'Удаление дополнительных ресурсов…' : 'Removing Additional Resources…',
            lua: 'Lua', bin: 'BIN',
            native: isRussian ? 'Из установленной версии Zapret2' : 'Included in installed Zapret2',
            other: isRussian ? 'Остальные установленные ресурсы' : 'Other installed resources',
            installHelp: isRussian
                ? 'Дополнительные ресурсы пока не установлены. Нажмите «Установить дополнительные ресурсы», чтобы добавить новые .lua и .bin файлы.'
                : 'Additional Resources have not been installed. Click “Install Additional Resources” to add extra .lua and .bin files.',
            listUnavailable: isRussian ? 'Кэш списка ресурсов недоступен. Обновление списка выполняется после установки или смены версии Zapret2.'
                : 'The resource list cache is unavailable. It is updated after installation or a Zapret2 version change.',
            none: isRussian ? 'Нет установленных файлов' : 'No installed files',
            log: '/var/log/zapret2/extra-resources.log'
        };
        let extraPoll = null;
        let extraPollAttempts = 0;
        let helpInventoryLoaded = false;
        let helpInventoryRequest = false;
        let helpInventoryPendingRefresh = false;
        let resourceHelpWasVisible = false;
        let helpInventoryLastInstalled = false;
        let extraStateKnown = false;
        let extraBusy = false;
        let extraInstallPending = false;
        let extraRemovePending = false;
        let extraRemoveOperation = '';
        let extraExpectedOperation = '';
        let extraNeedsReview = false;
        let runtimePoll = null;
        let runtimeWasBusy = false;
        let runtimeStatusInFlight = false;
        let releaseNeedsReview = false;
        let releaseExpectedVersion = '';
        let releaseOperationId = '';
        let releaseOriginalVersion = '';
        let releaseOriginalService = '';
        let releaseObservedBusy = false;
        let releaseApplyStartedAt = 0;
        const releaseApplyDeadlineMs = 10 * 60 * 1000;
        let currentServiceState = 'error';
        let currentRuntimeInstalled = false;
        let releaseApplyPending = false;
        let strategiesApplyPending = false;
        let previewPending = false;
        let strategiesApplyNeedsReview = false;

        // The Telegram IPSET is also editable on Voice Transmission. Include
        // its original value in the Strategies POST as a concurrency token.
        // A stale browser tab is rejected before the model or runtime changes.
        const telegramBaseline = $('<input/>', {
            type: 'hidden', id: 'zapret.sync.telegramips_baseline'
        });
        $('#frm_GeneralSettings').append(telegramBaseline);


        // P3: one UI-only dictionary, keyed by immutable native form IDs.
        // English native OPNsense form text remains the fallback.
        const strategiesLabelsRU = {
            'zapret.general.enabled': 'Включить',
            'zapret.general.waninterface': 'Интерфейс WAN',
            'zapret.general.divertport': 'Порт Divert',
            'zapret.general.autorestart': 'Автоперезагрузка',
            'zapret.strategy.trafficargs': 'Стратегия обработки трафика',
            'zapret.strategy.extraargs': 'Дополнительные аргументы',
            'zapret.hostlist.mode': 'Режим выбора целей',
            'zapret.hostlist.youtubedomains': 'Домены YouTube',
            'zapret.hostlist.telegramips': 'IPSET Telegram',
            'zapret.hostlist.userdomains': 'Пользовательские домены',
            'zapret.hostlist.excludedomains': 'Исключить домены'
        };
        const strategiesHelpRU = {
            'zapret.general.enabled':
                'Включить общую службу Zapret2 для стратегий и голосовых профилей.',
            'zapret.general.waninterface':
                'Интерфейс WAN, на котором применяется обход DPI. Voice использует тот же WAN.',
            'zapret.general.divertport':
                'Порт сокета ipfw divert (обычно 989). Меняйте при конфликте с другой службой.',
            'zapret.general.autorestart':
                'Необязательный периодический перезапуск только ЗАПУЩЕННОЙ службы через штатный общий lifecycle. ' +
                'Независим от минутного Auto-detect. При скрытии «Расширенного режима» значение сохраняется; ' +
                'Off отключает расписание. Остановленная служба никогда не запускается автоматически.',
            'zapret.strategy.trafficargs':
                'Нативная стратегия <code>dvtws2</code>. Независимые профили разделяются <code>--new</code>; ' +
                'для потока выбирается первый подходящий профиль по порядку движка. ' +
                'Один HOSTLIST/IPSET можно использовать в разных профилях.<br/>' +
                'Внутри одного профиля допускаются несколько последовательных <code>--payload</code> и ' +
                '<code>--lua-desync</code>. Не разделяйте их <code>--new</code> без необходимости.<br/>' +
                '<code>--filter-tcp</code>/<code>--filter-udp</code> выбирают порты профиля и влияют на охват ' +
                'IPFW; <code>--filter-l7</code> выбирает протокол. Диапазоны, payload и Lua принадлежат ' +
                'выбранному профилю.<br/>' +
                'Цели: <code>&lt;HOSTLIST:youtube&gt;</code>, <code>&lt;HOSTLIST:user&gt;</code>, ' +
                '<code>&lt;IPSET:telegram&gt;</code>. Нельзя дважды подключать один и тот же ' +
                'файл списка одного типа внутри профиля. Нативный dry-run проверяет синтаксис, а не успех обхода DPI.<br/>' +
                'Фильтры <code>--payload</code> (тип полезной нагрузки), <code>--in-range</code> и ' +
                '<code>--out-range</code> (диапазоны входящих/исходящих счётчиков conntrack) действуют на ' +
                'следующие <code>--lua-desync</code> внутри профиля до переопределения. ' +
                '<code>--new</code> начинает независимый профиль, а не следующий обработчик той же цепочки. ' +
                'Перед переносом из Лаборатории сравните порт, L7, цель и порядок профилей.<br/>' +
                '<b>Примеры фильтров протокола и полезной нагрузки (не готовые стратегии):</b> ' +
                '<code>TCP/80: --filter-l7=http + --payload=http_req</code>; ' +
                '<code>TCP/443: --filter-l7=tls + --payload=tls_client_hello</code>; ' +
                '<code>UDP/443: --filter-l7=quic + --payload=quic_initial</code>.<br/>' +
                'Для произвольного UDP нужен фактический порт <code>--filter-udp</code>; ' +
                'не считайте нераспознанные пакеты QUIC или STUN. Если установленный движок распознаёт протокол: ' +
                'STUN — <code>--filter-l7=stun</code>/<code>--payload=stun</code>, ' +
                'WireGuard — <code>--filter-l7=wireguard</code>/<code>--payload=wireguard_initiation</code>. ' +
                'STUN может обрабатываться общим Voice; остальной UDP относится к Стратегиям. ' +
                'Это только примеры фильтров, а не подтверждение Lua/BIN: перед добавлением полной стратегии ' +
                'проверьте установленный движок, ресурсы и нативный dry-run. ' +
                'Успех проверки синтаксиса не доказывает обход DPI или успешный голосовой вызов.',
            'zapret.strategy.extraargs':
                'Добавляются после Traffic Strategy в итоговую командную строку <code>dvtws2</code>. ' +
                '<b>Не обязательно глобальные:</b> параметры профиля могут относиться к последнему профилю. ' +
                'Перед изменением проверьте объединённую команду.',
            'zapret.hostlist.mode':
                'Действует только для профилей без явного <code>&lt;HOSTLIST:name&gt;</code> или ' +
                '<code>&lt;IPSET:name&gt;</code>.<br/>' +
                '«Весь трафик» не ограничивает списки целей; «Только из списков» использует YouTube, Telegram IPs ' +
                'и пользовательские домены; «Автоопределение» активирует только обнаружение. ' +
                'Общий список применяется лишь при явном <code>&lt;HOSTLIST:auto&gt;</code>.<br/>' +
                'Это выбор цели движком, а не фильтр портов перехвата IPFW. Глобальные исключения действуют отдельно.',
            'zapret.hostlist.youtubedomains':
                'Источник <code>&lt;HOSTLIST:youtube&gt;</code>, один домен в строке. ' +
                '<code>example.com</code> учитывает нативное поведение поддоменов; ' +
                '<code>^example.com</code> — только точный домен; <code>!example.com</code> — локальное ' +
                'исключение HOSTLIST; <code>!^example.com</code> — локальное исключение точного домена.<br/>' +
                'При вставке HTTP(S)-ссылки остаётся имя хоста. Маску нельзя сочетать с <code>!</code> ' +
                'или <code>^</code>; ошибки модификаторов указывают строку. Локальное <code>!</code> ' +
                '<b>не равно</b> глобальному исключению домена.',
            'zapret.hostlist.telegramips':
                'Общий со страницей Voice <code>&lt;IPSET:telegram&gt;</code>. ' +
                'Один IPv4/IPv6-адрес или CIDR в строке, без имён хостов и охвата всего семейства.',
            'zapret.hostlist.userdomains':
                'Источник <code>&lt;HOSTLIST:user&gt;</code>, один домен в строке. ' +
                '<code>example.com</code> учитывает поддомены; <code>^example.com</code> — только точный домен; ' +
                '<code>!example.com</code> — локальное исключение; <code>!^example.com</code> — только ' +
                'точный домен.<br/>' +
                'HTTP(S)-ссылка приводится к имени хоста. Маски несовместимы с <code>!</code>/<code>^</code>; ' +
                'конфликтующие правила отклоняются с указанием строки. Локальное <code>!</code> ' +
                'не действует на другие профили и глобальные исключения.',
            'zapret.hostlist.excludedomains':
                'Глобально исключить домены из обхода DPI, по одному в строке. ' +
                'Это отдельная политика, не локальный <code>!example.com</code> в HOSTLIST.<br/>' +
                'Модификаторы <code>!</code> и <code>^</code> здесь запрещены. ' +
                'Проверка Python сообщает строку некорректного домена.'
        };
        const strategiesInfoRU =
            'Запустите <b>blockcheck2</b> на странице ' +
            '<a href="/ui/zapret/diagnostics">Диагностика</a> или по SSH:<br/>' +
            '<code>cd /usr/local/etc/zapret2 &amp;&amp; env IFACE_WAN=your_wan_if /bin/sh blockcheck2.sh</code><br/><br/>' +
            'Изучите результат <b>SUMMARY</b> и добавьте профиль в поле ' +
            '<b>Стратегия обработки трафика</b>. HTTP, HTTPS/TLS, TCP и UDP могут ' +
            'сосуществовать. Независимые профили разделяются <code>--new</code>. ' +
            'Не заменяйте существующую многопрофильную стратегию без проверки объединения.<br/>' +
            'Если Лаборатория подтвердила отдельный профиль, добавьте его через <code>--new</code>, ' +
            'проверив приоритет более ранних профилей. Если нужен лишь дополнительный Lua-обработчик ' +
            'для того же набора целей и L7, переносите действие внутрь нужного профиля после его ' +
            '<code>--payload</code>/<code>--in-range</code>/<code>--out-range</code>, без нового <code>--new</code>.';

        const strategiesInfoEN =
            'Run <b>blockcheck2</b> from the ' +
            '<a href="/ui/zapret/diagnostics">Diagnostics</a> page or via SSH:<br/>' +
            '<code>cd /usr/local/etc/zapret2 &amp;&amp; env IFACE_WAN=your_wan_if /bin/sh blockcheck2.sh</code><br/><br/>' +
            'Review the working strategy from the <b>SUMMARY</b> output and add the profile ' +
            'to the unified <b>Traffic Strategy</b> field. HTTP, HTTPS/TLS, TCP and UDP ' +
            'profiles may coexist; separate independent profiles with <code>--new</code>. ' +
            'Do not overwrite an existing multi-profile strategy without checking how to merge.<br/>' +
            'If the Lab verified an independent profile, insert it with <code>--new</code> after checking ' +
            'whether an earlier profile would match the same flow. For an additional Lua handler ' +
            'with the same targets and L7, append the action inside the existing profile after the ' +
            'appropriate <code>--payload</code>/<code>--in-range</code>/<code>--out-range</code> filters; ' +
            'do not create a new <code>--new</code> profile just for another action.';

        function localizeStrategiesForm() {
            const form = $('#frm_GeneralSettings');
            // form_input_tr renders <span id=...> for info; XML <text>
            // is documentation, NOT a rendered DOM anchor.
            const info = form.find('#zapretStrategiesInfoSource');
            if (info.length) info.html(isRussian ? strategiesInfoRU : strategiesInfoEN);
            if (!isRussian) return;
            // Native section title lives in the <thead> of its field's
            // table. Preserve the existing collapse icon and behavior.
            [
                ['zapret.general.enabled', 'Общие настройки'],
                ['zapret.strategy.trafficargs', 'Стратегия обхода DPI'],
                ['zapret.hostlist.mode', 'Цели']
            ].forEach(function(entry) {
                const field = document.getElementById(entry[0]);
                if (!field) return;
                $(field).closest('table').children('thead').find('th b').first().text(entry[1]);
            });
            form.find('#control_label_zapretStrategiesInfoSource > b').text('Как найти стратегию');
            Object.keys(strategiesLabelsRU).forEach(function(id) {
                const input = document.getElementById(id) ||
                              document.getElementById(id.replace(/\./g, '_'));
                if (!input) return;
                const row = $(input).closest('tr');
                // Stock OPNsense form_input_tr uses div.control-label > b,
                // not an HTML <label> element. Never replace help icons.
                const nativeLabel = document.getElementById('control_label_' + id);
                if (nativeLabel) $(nativeLabel).children('b').first().text(strategiesLabelsRU[id]);
                $(input).attr('aria-label', strategiesLabelsRU[id]);
                const help = strategiesHelpRU[id];
                // Source for both native popup and F5 Full Help.
                row.find('[data-for="help_for_' + id + '"] small').html(help);
                const visible = document.getElementById('help_block_' + id);
                if (visible && $(visible).text().trim()) $(visible).html(help);
            });
        }

        // Preserve the existing Exclude IPSet inline-only F5 help layout.
        function localizeExcludeIPSet() {
            const field = document.getElementById('zapret.hostlist.excludeipset') ||
                          document.getElementById('zapret_hostlist_excludeipset');
            if (!field) return;
            const row = $(field).closest('tr');
            // Same layout as Exclude Domains: retain the explanation under
            // the textarea, but never duplicate it in OPNsense's third
            // (right-hand) help column, even after F5/full-help toggle.
            // Scoped to one field and both RU/EN; no other native help moves.
            row.addClass('zapret-exclude-ipset-inline-help-only');
            if (!isRussian) return;
            row.find('div.control-label > b').first().text('Исключить IPSet');
            $(field).attr('aria-label', 'Исключить IPSet');
            const help = 'Глобальное исключение IP-адресов назначения из обхода DPI после подключения нативной политики. ' +
                'По одному IPv4/IPv6-адресу или CIDR-сети в строке. Пересекающиеся и соседние сети объединяются. ' +
                'Недопустимы имена доменов, индексы зон IPv6, 0.0.0.0/0, ::/0 и эквивалентный полный охват сети. ' +
                'Пустое поле сохраняет прежнее поведение. Домены указываются отдельно в «Исключить домены».';
            row.find('div[data-for^="help_for_"] small').html(help);
            const visible = row.find('.help-block').first();
            if (visible.length) visible.html(help);
        }

        // Native OptionField values remain all/list/auto regardless of locale.
        const autoRestartLabelsRU = {
            off: 'Выключено', hourly: 'Раз в час', daily: 'Раз в день',
            weekly: 'Раз в неделю', monthly: 'Раз в месяц'
        };
        function localizeAutoRestartOptions() {
            if (!isRussian) return;
            const field = document.getElementById('zapret.general.autorestart');
            if (!field) return;
            Array.from(field.options || []).forEach(function(option) {
                if (Object.prototype.hasOwnProperty.call(autoRestartLabelsRU, option.value)) {
                    option.textContent = autoRestartLabelsRU[option.value];
                }
            });
        }
        const targetModeLabelsRU = {
            all: 'Весь трафик на указанных портах',
            list: 'Только указанные домены',
            auto: 'Автоопределение заблокированных доменов'
        };
        function localizeTargetModeOptions() {
            if (!isRussian) return;
            const select = document.getElementById('zapret.hostlist.mode');
            if (!select) return;
            Array.prototype.forEach.call(select.options, function(option) {
                if (Object.prototype.hasOwnProperty.call(targetModeLabelsRU, option.value)) {
                    option.textContent = targetModeLabelsRU[option.value];
                }
            });
        }

        function reloadSettings() {
            return mapDataToFormUI(data_get_map).done(function() {
                const currentField = document.getElementById('zapret.hostlist.telegramips');
                telegramBaseline.val(currentField ? currentField.value : '');
                // This is the SAVED native Model baseline, not a user's draft.
                fiveManualBaseline = nativeManualBaseline();
                formatTokenizersUI();
                localizeStrategiesForm();
                localizeExcludeIPSet();
                localizeTargetModeOptions();
                localizeAutoRestartOptions();
                $('.selectpicker').selectpicker('refresh');
            });
        }


        // TZ6v2: base_form owns the Advanced-only Auto Restart row/width/help.
        // Keep the native select in its original row, not beside Enabled.

        // The native manual fields and found sources share the bottom Apply.
        // Found drafts are sent separately from the Config model fields.
        // Source-to-native-model bindings for this page only. Registered
        // identities and owner rules are checked against the PHP catalogue.
        const manualHostlistFields = [
            {key: 'youtube_manual', field: 'youtubedomains', baseline: 'youtube'},
            {key: 'user_manual', field: 'userdomains', baseline: 'user'}
        ];
        const foundHostlistFields = [
            {key: 'youtube_found', source: 'youtube', id: 'zapretYoutubeFound', manual: 'youtubedomains',
             label: isRussian ? 'Найденные домены YouTube' : 'YouTube Found Domains',
             disclosure: true},
            {key: 'user_found', source: 'user', id: 'zapretUserFound', manual: 'userdomains',
             label: isRussian ? 'Найденные домены пользователя' : 'User Found Domains',
             disclosure: true},
            {key: 'shared_found', source: 'auto', id: 'zapretSharedFound', manual: 'userdomains',
             label: isRussian ? 'Общий список найденных доменов' : 'Shared Found Domains',
             disclosure: false}
        ];
        let fiveHostlistBase = null;
        let fiveHostlistBusy = false;
        let fiveHostlistReady = false;
        let fiveHostlistExclusions = '';
        let fiveManualBaseline = null;
        function nativeManualBaseline() {
            const youtube = document.getElementById('zapret.hostlist.youtubedomains');
            const user = document.getElementById('zapret.hostlist.userdomains');
            return youtube && user ? {youtube: youtube.value, user: user.value} : null;
        }

        // Prove the saved native form text is the same original Config bytes
        // seen under the root/P2 locks, without echoing megabytes via configd.
        function verifySavedManualRevisions(data) {
            if (!fiveManualBaseline || typeof TextEncoder !== 'function' ||
                !window.crypto || !window.crypto.subtle) return Promise.resolve(false);
            const encoder = new TextEncoder();
            return Promise.all(['youtube', 'user'].map(function(name) {
                const row = data.editors[name + '_manual'];
                const original = fiveManualBaseline[name];
                if (!row || typeof original !== 'string' ||
                    Object.prototype.hasOwnProperty.call(row, 'content') ||
                    !Number.isInteger(row.length_bytes) ||
                    !/^[a-f0-9]{64}$/.test(row.revision || '') ||
                    !['empty', 'populated'].includes(row.status)) return Promise.resolve(false);
                const utf8 = encoder.encode(original);
                if (utf8.byteLength !== row.length_bytes ||
                    (original === '' ? 'empty' : 'populated') !== row.status) {
                    return Promise.resolve(false);
                }
                const bytes = encoder.encode('present\0' + original);
                return window.crypto.subtle.digest('SHA-256', bytes).then(function(raw) {
                    const digest = Array.from(new Uint8Array(raw)).map(function(n) {
                        return n.toString(16).padStart(2, '0');
                    }).join('');
                    return digest === row.revision;
                });
            })).then(function(results) { return results.every(Boolean); });
        }
        function foundHostlistDirty() {
            if (!fiveHostlistBase || !fiveHostlistBase.editors) return false;
            return foundHostlistFields.some(function(spec) {
                const original = fiveHostlistBase.editors[spec.key];
                return original && $('#' + spec.id).val() !== original.content;
            });
        }
        function fiveHostlistStatus(text, bad) {
            $('#zapretFiveHostlistStatus').text(text || '')
                .toggleClass('text-danger', !!bad);
        }
        function fiveHostlistHelpText(spec) {
            if (spec.key === 'shared_found') {
                return isRussian
                    ? 'Общий список автоматически обнаруженных доменов: один обычный '
                      + 'регистрируемый домен на строку; ! и ^ запрещены. '
                      + 'Используется только профилями с явным <HOSTLIST:auto>. '
                      + 'Сохранение выполняется единственной нижней кнопкой '
                      + '«Применить» со штатным перезапуском. Фоновое обнаружение '
                      + 'не перезапускает службу.'
                    : 'Shared discovered domains: one plain registrable domain '
                      + 'per line; ! and ^ are forbidden. Only profiles with '
                      + 'explicit <HOSTLIST:auto> use this list. Changes use '
                      + 'the single bottom Apply with ordinary native restart; '
                      + 'unattended discovery never restarts the service.';
            }
            return isRussian
                ? 'Автоматически найденные домены ' +
                  (spec.key === 'youtube_found' ? 'YouTube' : 'пользовательских профилей') +
                  '. Один обычный регистрируемый домен в строке; ! и ^ запрещены. '
                  + 'Постоянный запрет повторного добавления указывайте в основном '
                  + 'ручном списке с !example.com или !^example.com. '
                  + 'Изменения сохраняет только нижняя кнопка «Применить».'
                : 'Automatically discovered domains for the matching known HOSTLIST. '
                  + 'One plain registrable domain per line; ! and ^ are forbidden. '
                  + 'To prevent rediscovery, add !example.com or !^example.com '
                  + 'to the corresponding manual list. The single bottom Apply saves edits.';
        }
        function mountFoundHostlists() {
            const manualRows = {
                youtubedomains: $(document.getElementById('zapret.hostlist.youtubedomains')).closest('tr'),
                userdomains: $(document.getElementById('zapret.hostlist.userdomains')).closest('tr')
            };
            if (!manualRows.youtubedomains.length || !manualRows.userdomains.length) return;
            foundHostlistFields.forEach(function(spec) {
                const infoId = 'help_for_' + spec.id;
                const label = $('<td/>').append(
                    $('<div/>', {'class': 'control-label'}).append(
                        $('<a/>', {href: '#', id: infoId, 'aria-label': isRussian
                            ? 'Показать справку' : 'Show help'}).append(
                            $('<i/>', {'class': 'fa fa-info-circle fa-fw'})
                        ),
                        $('<label/>', {for: spec.id}).text(spec.label)
                    )
                );
                const input = $('<td/>').append(
                    $('<textarea/>', {id: spec.id, rows: 6,
                        'class': 'form-control', spellcheck: 'false',
                        autocomplete: 'off', disabled: true
                    }).css({'width': '100%', 'max-width': '346px', 'box-sizing': 'border-box'}),
                    $('<span/>', {id: spec.id + 'State', role: 'status',
                        'aria-live': 'polite'}).addClass('text-muted'),
                    $('<div/>', {'class': 'hidden zapret-found-help',
                        'data-for': infoId}).append(
                        $('<small/>').text(fiveHostlistHelpText(spec))
                    )
                );
                const editorRow = $('<tr/>', {id: spec.id + 'Row'})
                    .append(label, input, $('<td/>'));
                if (spec.disclosure) {
                    const toggle = $('<button/>', {type: 'button',
                        id: spec.id + 'Toggle', 'class': 'btn btn-default',
                        'aria-controls': spec.id + 'Row',
                        'aria-expanded': 'false'}).text(
                        isRussian ? 'Найденные домены' : 'Found Domains'
                    );
                    const toggleRow = $('<tr/>', {id: spec.id + 'ToggleRow'})
                        .append($('<td/>'), $('<td/>').append(toggle), $('<td/>'));
                    manualRows[spec.manual].after(toggleRow, editorRow);
                    editorRow.hide();
                    toggle.on('click', function(event) {
                        event.preventDefault();
                        const shown = editorRow.is(':visible');
                        editorRow.toggle(!shown);
                        toggle.attr('aria-expanded', String(!shown));
                    });
                } else {
                    // Shared remains separate from both known-list collapsibles.
                    $('#zapretUserFoundRow').after(editorRow);
                }
                $('#' + infoId).on('click', function(event) {
                    event.preventDefault();
                    editorRow.find('[data-for="' + infoId + '"]')
                        .toggleClass('hidden show');
                });
            });
            const presetHelp =
                $('#show_all_help_frm_GeneralSettings').hasClass('fa-toggle-on');
            $('.zapret-found-help').toggleClass('hidden', !presetHelp)
                .toggleClass('show', presetHelp);
            const stateRow = $('<tr/>', {id: 'zapretFiveHostlistStatusRow'})
                .append($('<td/>'), $('<td/>').append(
                    $('<span/>', {id: 'zapretFiveHostlistStatus',
                        role: 'status', 'aria-live': 'polite'})
                ), $('<td/>'));
            $('#zapretSharedFoundRow').after(stateRow);
            $('#show_all_help_frm_GeneralSettings').on('click.zapretFoundHelp', function() {
                window.setTimeout(function() {
                    const helpVisible =
                        $('#show_all_help_frm_GeneralSettings').hasClass('fa-toggle-on');
                    $('.zapret-found-help').toggleClass('hidden', !helpVisible)
                        .toggleClass('show', helpVisible);
                }, 0);
            });
        }
        function loadFiveHostlists() {
            const finished = $.Deferred();
            if (fiveHostlistBusy || !$('#zapretSharedFoundRow').length) {
                finished.resolve();
                return finished.promise();
            }
            fiveHostlistBusy = true;
            fiveHostlistReady = false;
            fiveHostlistStatus(isRussian ? 'Чтение пяти списков…' : 'Reading five sources…', false);
            $.ajax({
                type: 'POST', url: '/api/zapret/settings/hostlistEditorsRead',
                dataType: 'json', timeout: 30000
            }).done(function(data) {
                const exact = ['youtube_manual', 'youtube_found', 'user_manual',
                    'user_found', 'shared_found'];
                const valid = data && data.result === 'ok' &&
                    data.kind === 'tz6v3-five-hostlist-snapshot' &&
                    data.schema_version === 3 && data.commit_authorized === false &&
                    data.editors && typeof data.editors === 'object' &&
                    !Array.isArray(data.editors) &&
                    Object.keys(data.editors).join('|') === exact.join('|') &&
                    /^[a-f0-9]{64}$/.test(data.config_revision || '');
                if (!valid) {
                    fiveHostlistStatus(isRussian
                        ? 'Не удалось подтвердить согласованный снимок пяти списков.'
                        : 'Coherent five-source snapshot unavailable.', true);
                    finished.resolve();
                    return;
                }

                // This asynchronous SHA check finishes BEFORE the caller's
                // reloadSettings().then(loadFiveHostlists).done() review gate.
                verifySavedManualRevisions(data).then(function(manualValid) {
                    if (!manualValid) {
                        fiveHostlistStatus(isRussian
                            ? 'Конфигурация изменилась во время чтения. Перезагрузите страницу.'
                            : 'Configuration changed while reading; reload the page.', true);
                        finished.resolve();
                        return;
                    }
                    for (const spec of foundHostlistFields) {
                        const entry = data.editors[spec.key];
                        const possible = spec.key === 'shared_found'
                            ? ['missing', 'empty', 'populated']
                            : ['uninitialized', 'empty', 'populated'];
                        if (!entry || typeof entry.content !== 'string' ||
                            possible.indexOf(entry.status) < 0 ||
                            !(entry.revision === null && entry.status === 'uninitialized' ||
                              /^[a-f0-9]{64}$/.test(entry.revision || ''))) {
                            fiveHostlistStatus(isRussian
                                ? 'Недостоверное состояние автоматического списка.'
                                : 'Untrusted discovered source state.', true);
                            finished.resolve();
                            return;
                        }
                    }
                    // Do not erase any in-progress found draft after an
                    // asynchronous read. Manual drafts also remain untouched.
                    if (foundHostlistDirty()) {
                        fiveHostlistStatus(isRussian
                            ? 'Есть несохранённые изменения; они сохранены в редакторах.'
                            : 'Unsaved edits retained; no background overwrite.', false);
                        finished.resolve();
                        return;
                    }
                    fiveHostlistBase = data;
                    fiveHostlistExclusions = $(document.getElementById(
                        'zapret.hostlist.excludedomains')).val();
                    fiveHostlistReady = true;
                    const knownInitialized =
                        data.editors.youtube_found.status !== 'uninitialized' &&
                        data.editors.user_found.status !== 'uninitialized';
                    foundHostlistFields.forEach(function(spec) {
                        const item = data.editors[spec.key];
                        $('#' + spec.id).val(item.content)
                            .prop('disabled', !knownInitialized);
                        $('#' + spec.id + 'State').text(!knownInitialized
                            ? (isRussian ? 'Не инициализирован' : 'Not initialized')
                            : '');
                    });
                    fiveHostlistStatus('', false);
                    finished.resolve();
                }).catch(function() {
                    fiveHostlistStatus(isRussian
                        ? 'Невозможно проверить исходную версию списков.'
                        : 'Cannot verify the saved source revision.', true);
                    finished.resolve();
                });
            }).fail(function() {
                fiveHostlistStatus(isRussian
                    ? 'Ошибка чтения пяти списков. Изменения не сохранены.'
                    : 'Five-source read failed. No changes were saved.', true);
                finished.resolve();
            });
            finished.always(function() { fiveHostlistBusy = false; });
            return finished.promise();
        }
        function strategiesFormData() {
            const form = getFormData('frm_GeneralSettings');
            foundHostlistFields.forEach(function(spec) {
                delete form[spec.id];
            });
            return form;
        }

        // One bounded manifest for ALL registered Strategies sources.
        // Saved manual bytes stay in the native form baseline; changed bytes
        // still travel as ordinary FormData values and root-checked FD9 delta.
        // Found bytes continue through the existing found-intent JSON upload.
        function strategiesListManifest() {
            if (!fiveHostlistReady || !fiveHostlistBase || !fiveManualBaseline ||
                !fiveHostlistBase.editors ||
                !/^[a-f0-9]{64}$/.test(fiveHostlistBase.config_revision || '') ||
                fiveHostlistBase.editors.youtube_found.status === 'uninitialized' ||
                fiveHostlistBase.editors.user_found.status === 'uninitialized') return null;
            const sources = {};
            Object.keys(fiveHostlistBase.editors).forEach(function(key) {
                const row = fiveHostlistBase.editors[key];
                const manual = manualHostlistFields.find(spec => spec.key === key);
                const found = foundHostlistFields.find(spec => spec.key === key);
                if (manual) {
                    const element = document.getElementById('zapret.hostlist.' + manual.field);
                    sources[key] = {
                        owner: row.owner, status: row.status,
                        revision: row.revision, length_bytes: row.length_bytes,
                        changed: !!element && element.value !== fiveManualBaseline[manual.baseline]
                    };
                } else if (found) {
                    sources[key] = {
                        owner: row.owner, status: row.status, revision: row.revision,
                        changed: $('#' + found.id).val() !== row.content
                    };
                }
            });
            if (Object.keys(sources).length !== Object.keys(fiveHostlistBase.editors).length) {
                return null;
            }
            return {
                schema_version: 1,
                kind: 'tz6v3-strategies-list-manifest',
                config_revision: fiveHostlistBase.config_revision,
                sources: sources
            };
        }

        function fiveHostlistIntent() {
            if (!fiveHostlistReady || !fiveHostlistBase) return null;
            const editors = fiveHostlistBase.editors;
            if (editors.youtube_found.status === 'uninitialized' ||
                editors.user_found.status === 'uninitialized') return null;
            const exclusion = $(document.getElementById('zapret.hostlist.excludedomains')).val();
            const manualEdited = ['youtube', 'user'].some(function(name) {
                const manual = document.getElementById('zapret.hostlist.' + name + 'domains');
                return !fiveManualBaseline ||
                    manual.value !== fiveManualBaseline[name];
            });
            if (!foundHostlistDirty() && !manualEdited && exclusion === fiveHostlistExclusions) {
                return null;
            }
            const sources = {};
            foundHostlistFields.forEach(function(spec) {
                const item = editors[spec.key];
                sources[spec.source] = {
                    base: {status: item.status, revision: item.revision, content: item.content},
                    draft: $('#' + spec.id).val()
                };
            });
            return {
                schema_version: 1,
                kind: 'tz6v2-found-form-intent',
                config_revision: fiveHostlistBase.config_revision,
                sources: sources
            };
        }

        function strategiesMultipart(intent) {
            const manifest = strategiesListManifest();
            let form = strategiesFormData();
            if (manifest && form.zapret && form.zapret.hostlist) {
                // The saved native Model has been SHA-verified on read.
                // Unchanged multi-megabyte manual lists are NOT posted again.
                manualHostlistFields.forEach(function(spec) {
                    if (!manifest.sources[spec.key].changed) {
                        delete form.zapret.hostlist[spec.field];
                    }
                });
            }
            const multipart = new FormData();
            const listUploads = [];
            if (form.zapret && form.zapret.hostlist) {
                ['youtubedomains', 'userdomains', 'excludedomains', 'telegramips', 'excludeipset'].forEach(function(field) {
                    const value = form.zapret.hostlist[field];
                    if (typeof value !== 'string') return;
                    const blob = new Blob([value], {type: 'text/plain'});
                    if (blob.size < 4096) return;
                    const partSize = 1048576;
                    const parts = Math.ceil(blob.size / partSize);
                    for (let index = 0; index < parts; ++index) {
                        const part = 'list_' + field + (parts === 1 ? '' : '_' + index);
                        multipart.append(part, blob.slice(index * partSize, (index + 1) * partSize), part + '.txt');
                    }
                    listUploads.push(parts === 1 ? field : {field: field, parts: parts});
                    delete form.zapret.hostlist[field];
                });
            }
            if (listUploads.length) multipart.append('list_upload_manifest', JSON.stringify(listUploads));
            new URLSearchParams($.param(form)).forEach(function(value, key) {
                multipart.append(key, value);
            });
            if (manifest) {
                multipart.append('strategies_lists_manifest', JSON.stringify(manifest));
            }
            if (intent) {
                multipart.append('found_intent_expected', '1');
                multipart.append('found_intent', new Blob([JSON.stringify(intent)],
                    {type: 'application/json'}), 'found-intent.json');
            }
            return multipart;
        }

        // Localize ONLY known validation outputs from the Python-backed
        // domain/IPSET bridges and the native model. Never expose arbitrary
        // backend text or submitted user values in a translated field error.
        function localizeStrategiesFieldErrors(errors) {
            if (!isRussian || !errors || typeof errors !== 'object' ||
                Array.isArray(errors)) return errors || {};
            const fixed = {
                'Please enter a valid port number.': 'Укажите корректный номер порта.',
                'Please enter comma-separated port numbers.': 'Укажите номера портов через запятую.',
                'Please enter IPv4/IPv6 addresses or CIDR networks; full-family coverage is forbidden.':
                    'Укажите IPv4/IPv6-адреса или сети CIDR. Охват всего семейства запрещён.',
                'Enter IPv4/IPv6 address or CIDR per line; /0 and full-family unions are forbidden.':
                    'Укажите по одному IPv4/IPv6-адресу или CIDR в строке. /0 и охват всего семейства запрещены.',
                'Select a WAN interface': 'Укажите WAN-интерфейс.',
                'Selected WAN interface is not assigned or unavailable':
                    'Выбранный WAN-интерфейс не назначен или недоступен.',
                'Invalid bounded domain field': 'Некорректный или слишком большой список доменов.',
                'Native IPSET preflight refused invalid addresses or networks':
                    'IPSET содержит некорректные адреса или сети.',
                'Native IPSET preflight unavailable':
                    'Невозможно проверить IPSET: проверка недоступна.'
            };
            const domain = {
                'Missing domain': 'Отсутствует домен',
                'Repeated ! or ^ modifier': 'Повторён модификатор ! или ^',
                'Modifiers are not permitted in Exclude Domains':
                    'Модификаторы запрещены в глобальном списке исключений доменов',
                'Modifiers cannot be combined with wildcard domains':
                    'Нельзя сочетать модификаторы и домены с маской',
                'IP addresses and networks are not allowed in domain lists':
                    'IP-адреса и сети не допускаются в списках доменов',
                'Invalid domain': 'Некорректный домен',
                'Conflicting rules for the same domain':
                    'Противоречащие правила для одного домена'
            };
            const result = {};
            Object.keys(errors).forEach(function(key) {
                const message = errors[key];
                if (typeof message !== 'string') { result[key] = message; return; }
                if (Object.prototype.hasOwnProperty.call(fixed, message)) {
                    result[key] = fixed[message];
                    return;
                }
                const match = /^(.+) \(line ([1-9][0-9]{0,6})\)$/.exec(message);
                if (match && Object.prototype.hasOwnProperty.call(domain, match[1])) {
                    result[key] = domain[match[1]] + ' (строка ' + match[2] + ')';
                    return;
                }
                const ipset = /^Invalid IPSET [A-Za-z ()]{1,80}(?: at line ([1-9][0-9]{0,6}))?$/.exec(message);
                if (ipset) {
                    result[key] = 'Некорректный IPSET' +
                        (ipset[1] ? ' (строка ' + ipset[1] + ')' : '') + '.';
                    return;
                }
                result[key] = 'Ошибка проверки поля. Исправьте значение или проверьте журнал Zapret2.';
            });
            return result;
        }

        // Keep known pre-dispatch errors localized like the rest of the UI.
        // Other PHP exception strings are not suitable as UI translations.
        function localizeStrategiesApplyError(message, reason) {
            if (reason === 'strategies-found-upload-refused') {
                return isRussian ? 'Не удалось принять правки найденных доменов. Текст остался в редакторах.'
                    : 'The found-list upload was rejected. The editors still contain your drafts.';
            }
            if (reason === 'found-restored') {
                return isRussian ? 'Сохранение прервалось. Исходные настройки восстановлены.'
                    : 'Apply failed and the original settings were restored.';
            }
            if (reason === 'found-recovered') {
                return isRussian ? 'Предыдущая операция восстановлена. После обновления страницы проверьте списки.'
                    : 'The previous Apply was recovered. Reload the page to check the lists.';
            }
            // Exact post-FD9 marker only; unknown errors remain generic.
            if (reason === 'ipfw-attach-failed') {
                return isRussian
                    ? 'IPFW отклонил правило Zapret2. Предыдущее состояние восстановлено. Проверьте службу и IPFW перед новой попыткой.'
                    : 'IPFW rejected a Zapret2 rule. Previous runtime was restored. Inspect the service and IPFW before retrying.';
            }
            // Server gettext and browser language can differ.
            if (reason === 'runtime-not-installed') {
                return isRussian
                    ? 'Требуется установка службы zapret2'
                    : 'The zapret2 service must be installed';
            }
            // Only fixed, allowlisted native preflight stages supplied by the
            // PHP contract may be displayed. No raw exception/config text.
            if (typeof reason === 'string' && reason.indexOf('native-preflight-') === 0) {
                const stage = reason.slice('native-preflight-'.length);
                const allowed = /^(root-gate|bootstrap|model|decode|candidate|wan-required|candidate-plan|candidate-validation|candidate-xml|candidate-size|workspace|render|runtime-build|seal|bundle-verify|config-preflight|runtime-preflight|wan-candidate|wan-lifecycle|wan-runtime-owner|wan-kernel|wan-model|found-intent|found-batch|found-source-drift|owned-baseline)$/;
                if (allowed.test(stage)) {
                    return isRussian
                        ? 'Нативная проверка не пройдена (этап: ' + stage + '). Изменения не применены.'
                        : 'Native Strategies preflight rejected before Apply (' + stage + ')';
                }
            }
            if (typeof reason === 'string' && reason.indexOf('strategies-preflight-') === 0) {
                const stage = reason.slice('strategies-preflight-'.length);
                const allowed = /^(lifecycle-guard|model|runtime-status|normalization|candidate-validation|candidate-xml|envelope|dispatch-guard)$/;
                if (allowed.test(stage)) {
                    return isRussian
                        ? 'Предварительная проверка настроек не пройдена (этап: ' + stage + '). Изменения не применены.'
                        : 'Strategies preflight failed before native Apply (' + stage + ')';
                }
            }
            if (!isRussian) return message;
            const translations = {
                'Zapret2 engine is not installed. Install an engine version first.':
                    'Движок Zapret2 не установлен. Сначала установите его версию.',
                'Zapret2 could not generate its configuration. Check the service log.':
                    'Не удалось сформировать конфигурацию Zapret2. Проверьте журнал службы.',
                'Zapret2 Start failed: no live engine PID was verified during readiness checks. Configuration preserved; service stopped.':
                    'Запуск Zapret2 не удался: при проверке готовности не подтверждён PID работающего процесса движка. Конфигурация сохранена; служба остановлена.',
                'Zapret2 Start failed: engine stability was not verified. Configuration preserved; service stopped.':
                    'Запуск Zapret2 не удался: стабильность движка не подтверждена. Конфигурация сохранена; служба остановлена.',
                'Zapret2 Start failed: IPFW rejected the rule. Configuration preserved; service stopped.':
                    'Запуск Zapret2 не удался: IPFW отклонил правило. Конфигурация сохранена; служба остановлена.',
                'Select a WAN interface': 'Укажите WAN интерфейс',
                'Saved WAN preflight is unavailable':
                    'Предварительная проверка сохранённого WAN недоступна.',
                'The zapret2 service must be installed': 'Требуется установка службы zapret2',
                'Selected WAN interface is not assigned or unavailable':
                    'Указанный WAN интерфейс не назначен или недоступен',
                'Candidate changes fields outside the owning form':
                    'Кандидат изменяет поля, не принадлежащие форме «Стратегии».',
                'Candidate changes a foreign field':
                    'Кандидат изменяет постороннее поле конфигурации.',
                'Shared change map omits candidate field':
                    'В списке изменений отсутствует поле кандидата.',
                'Shared change map includes unchanged field':
                    'В списке изменений указано неизменённое поле.',
                'Strategies candidate field validation refused':
                    'Проверка изменённого поля стратегии не пройдена.',
                'Missing or invalid Strategies baseline; reload this page':
                    'Исходное состояние стратегии не подтверждено. Обновите страницу.',
                'Shared Apply request is too large; shorten the destination lists':
                    'Размер изменённых данных превышает допустимый лимит передачи. Настройки не применены.'
            };
            return translations[message] ||
                'Предварительная проверка настроек не пройдена. Изменения не применены.';
        }
        // Display-only receipt from five fixed SettingsController TARGET_FIELDS.
        // Unexpected lines must never echo untrusted text or change Apply state.
        function localizeStrategiesNormalizationSummary(lines) {
            const labels = {
                'YouTube Domains': 'Домены YouTube',
                'Telegram IPs': 'IPSET Telegram',
                'User Domains': 'Пользовательские домены',
                'Exclude Domains': 'Исключить домены',
                'Exclude IPSet': 'Исключить IPSet'
            };
            const fallback = isRussian
                ? 'Подробности нормализации недоступны. Проверьте сохранённые настройки.'
                : 'Normalization details unavailable. Verify saved settings.';
            if (!Array.isArray(lines)) return [fallback];
            return lines.map(function(line) {
                if (typeof line !== 'string') return fallback;
                const match = /^(YouTube Domains|Telegram IPs|User Domains|Exclude Domains|Exclude IPSet): normalized ([0-9]{1,9}), removed duplicates ([0-9]{1,9})$/.exec(line);
                if (!match || !Object.prototype.hasOwnProperty.call(labels, match[1])) {
                    return fallback;
                }
                return isRussian ? labels[match[1]] + ': нормализовано ' + match[2] +
                    ', удалено повторов ' + match[3] : line;
            });
        }

        function localizeApplyFailure(receipt, page, russian) {
            if (!receipt || receipt.result !== 'failed' || receipt.applied !== false ||
                receipt.requires_review !== true) return null;
            const d = receipt.lifecycle_result;
            const codes = {
                ENGINE_START_NO_LIVE_PID: ['D16', 'При запуске не подтверждён PID работающего движка.', 'No live engine PID was verified during startup.'],
                ENGINE_START_STABILITY_UNVERIFIED: ['D16', 'Стабильность движка не подтверждена.', 'Engine stability was not verified.'],
                IPFW_ATTACH_FAILED: ['D17', 'IPFW отклонил правило Zapret2.', 'IPFW rejected a Zapret2 rule.']
            };
            if (!d || typeof d !== 'object' || Array.isArray(d) || Object.keys(d).length !== 12 ||
                !Object.prototype.hasOwnProperty.call(codes, d.code)) return null;
            const row = codes[d.code];
            const engine = ['hostlists load failed. this is fatal.', 'ipset load failed. this is fatal.',
                'out of memory', 'bind (DIVERT4): Address already in use',
                'socket (DIVERT4): Permission denied', 'socket (DIVERT4): Operation not permitted'];
            const ipfw = ['Invalid argument', 'Operation not permitted', 'Permission denied', 'No buffer space available',
                'Cannot allocate memory', 'File exists', 'No such process'].map(s => 'ipfw: getsockopt(IP_FW_XADD): ' + s);
            const restored = page === 'strategies' && d.verification === 'verified';
            const state = restored ? 'STOPPED' : 'UNKNOWN';
            if (d.schema !== 1 || d.action !== (page === 'voice' ? 'voice-apply' : 'apply') ||
                d.stage !== row[0] || d.exit_status !== 70 || d.runtime_before !== state ||
                d.runtime_after !== state || d.active_generation !== null || d.verification !== (restored ? 'verified' : 'uncertain') ||
                typeof d.operation_id !== 'string' || d.operation_id.length !== 32 || !/^[a-f0-9]{32}$/.test(d.operation_id) ||
                typeof d.log_ref !== 'string' || d.log_ref.length !== 127 ||
                !d.log_ref.startsWith('original-shared-apply-journal:' + d.operation_id + ':') ||
                !/^[a-f0-9]{64}$/.test(d.log_ref.split(':')[2] || '') ||
                (d.stderr_excerpt !== null && !(row[0] === 'D16' ? engine : ipfw).includes(d.stderr_excerpt))) return null;
            return row[russian ? 1 : 2] + ' ' + (restored ? (russian ?
                'Применение не выполнено. Конфигурация сохранена; служба остановлена. Проверьте причину перед повторной попыткой. Диагностика: ' :
                'Apply failed. Configuration preserved; service stopped. Inspect the cause before retrying. Diagnostic: ') : (russian ? 'Применение не подтверждено. Проверьте состояние службы перед повторной попыткой. Диагностика: ' :
                'Apply not confirmed. Inspect service state before retrying. Diagnostic: ')) + d.stage + ' / ' + d.code +
                (russian ? '; код возврата команды: 70; операция: ' : '; command rc: 70; operation: ') + d.operation_id +
                (d.stderr_excerpt === null ? '' : '; stderr: ' + d.stderr_excerpt) +
                (russian ? '; ссылка на запись: ' : '; log reference: ') + d.log_ref;
        }

        function showRuntimeError(title, message) {
            BootstrapDialog.show({
                type: BootstrapDialog.TYPE_DANGER,
                title: title,
                message: $('<div/>').text(message),
                buttons: [{
                    label: '{{ lang._("Close") }}',
                    action: function(dialog) { dialog.close(); }
                }]
            });
        }

        function setRuntimeBusy(busy) {
            // Controls must stay locked for both operations, but each Apply
            // button owns only its own spinner.
            const controlsBusy = !!busy || releaseApplyPending || releaseNeedsReview ||
                strategiesApplyPending || strategiesApplyNeedsReview || previewPending ||
                extraBusy || extraInstallPending || extraNeedsReview || extraRemovePending;
            const releaseAvailable = $('#zapretReleaseSelect option').filter(function() {
                return /^v[0-9]+(?:\.[0-9]+)+$/.test(this.value);
            }).length > 0;
            const serviceControllable = currentRuntimeInstalled &&
                (currentServiceState === 'started' || currentServiceState === 'stopped');

            $('#zapretServiceControl').prop('disabled', controlsBusy || !serviceControllable);
            $('#zapretReleaseSelect').prop('disabled', controlsBusy || !releaseAvailable);
            $('#zapretReleaseApply').prop('disabled', controlsBusy || !releaseAvailable);
            // Lower Strategies Apply is a separate action/spinner, but must
            // never compete with an Additional Resources lifecycle transaction.
            $('#reconfigureAct').prop('disabled', controlsBusy);
            $('#zapretPreviewAct').prop('disabled', controlsBusy);
            $('#zapretPreviewProgress').toggleClass('fa fa-spinner fa-pulse', previewPending);
            $('#zapretReleaseApplyText').text(releaseApplyPending ? runtimeText.applying : runtimeText.apply);
            $('#zapretReleaseApplyProgress').toggleClass('fa fa-spinner fa-pulse', releaseApplyPending);
            const extrasAllowed = currentRuntimeInstalled && currentServiceState === 'started' &&
                extraStateKnown && !controlsBusy;
            $('#zapretExtraInstall').prop('disabled', !extrasAllowed);
            $('#zapretExtraInstall').attr('title', currentServiceState === 'stopped'
                ? extrasText.firstStart : (extraNeedsReview ? extrasText.review : extrasText.install));
            // Native backend busy is shared by Install and Remove. Both buttons
            // stay locked, but a Remove worker owns only the Remove spinner.
            $('#zapretExtraProgress').toggleClass('fa fa-spinner fa-pulse',
                extraInstallPending || (extraBusy && !extraRemovePending));
            $('#zapretExtraRemove').prop('disabled', !extrasAllowed || extraRemovePending);
            $('#zapretExtraRemoveProgress').toggleClass('fa fa-spinner fa-pulse', extraRemovePending);
        }

        function reconcileStrategiesApplyControls() {
            $('#reconfigureAct').prop('disabled',
                strategiesApplyPending || strategiesApplyNeedsReview);
            $('#reconfigureActProgress').toggleClass('fa fa-spinner fa-pulse',
                strategiesApplyPending);
            setRuntimeBusy(runtimeWasBusy);
        }

        // Only the existing fixed PHP pre-dispatch release-list refusal
        // has a known cause here. A lost/unknown HTTP response may have
        // occurred after dispatch; preserve the review lock in both cases.
        function releaseInstallFailureMessage(xhr) {
            const response = xhr && xhr.responseJSON;
            if (xhr && xhr.status === 500 && response &&
                typeof response.errorTitle === 'string' && response.errorTitle.length > 0 &&
                response.errorMessage === 'No stable bol-van/zapret2 releases could be obtained.') {
                return isRussian
                    ? 'Не удалось получить список стабильных версий Zapret2. Обновите страницу и проверьте состояние службы перед повтором.'
                    : 'Could not obtain the list of stable Zapret2 releases. Reload and check the service state before retrying.';
            }
            return runtimeText.applyReview;
        }

        // The runtime worker can finish between polls, or its status endpoint
        // can transiently fail while native FD9 is held. Correlate the desired
        // release with a real busy observation OR a changed committed version.
        // An unchanged-version replay with no busy evidence remains uncertain.
        function releaseTerminalOutcome(data, target, previous, service, observedBusy, operationId) {
            if (!data || data.busy) return 'pending';
            if (typeof operationId === 'string' && /^[0-9a-f]{32}$/.test(operationId) &&
                data.lastsetupoperation === operationId && data.status === 'ok' &&
                data.installed === false && data.busy === false && data.service === 'error' &&
                data.version === '' && data.setup === 'failed' &&
                data.lastsetupfailure === 'release-list-unavailable') {
                return 'release-list-failed';
            }
            const progressed = observedBusy || (previous !== target && data.version === target);
            if (!progressed) return 'pending';
            // A failed initial setup can correctly leave installed=0.
            if (data.setup === 'failed') return 'failed';
            const expectedService = service === 'error' ? 'stopped' : service;
            if (data.installed && data.setup === 'ready' &&
                data.version === target && data.service === expectedService) {
                return 'success';
            }
            return 'pending';
        }

        function stopRuntimePolling() {
            if (runtimePoll !== null) {
                window.clearInterval(runtimePoll);
                runtimePoll = null;
            }
        }

        function ensureRuntimePolling(busy) {
            if ((releaseApplyPending || busy) && runtimePoll === null) {
                runtimePoll = window.setInterval(refreshRuntime, 2000);
            } else if (!releaseApplyPending && !busy) {
                stopRuntimePolling();
            }
        }

        function finishReleaseOperation(needsReview, failureMessage) {
            releaseApplyPending = false;
            releaseNeedsReview = releaseNeedsReview || !!needsReview;
            releaseExpectedVersion = '';
            releaseOperationId = '';
            releaseOriginalVersion = '';
            releaseOriginalService = '';
            releaseObservedBusy = false;
            releaseApplyStartedAt = 0;
            if (failureMessage) {
                showRuntimeError(runtimeText.setupError, failureMessage);
            }
        }

        // Exactly the five visible LC-09 categories. API uncertainty,
        // inconsistent setup receipts and malformed native states fail closed.
        function classifyRuntimeStatus(data) {
            if (!data || data.status !== 'ok' ||
                typeof data.installed !== 'boolean' ||
                typeof data.busy !== 'boolean' ||
                typeof data.version !== 'string' ||
                ['started', 'stopped', 'error'].indexOf(data.service) === -1 ||
                ['ready', 'installing', 'failed', 'unknown'].indexOf(data.setup) === -1) {
                return 'error';
            }
            if (data.busy) return data.setup === 'installing' ? 'installing' : 'error';
            if (data.setup === 'installing') return 'error';
            if (!data.installed) {
                return data.setup === 'unknown' && data.service === 'error' &&
                    data.version === '' ? 'not-installed' : 'error';
            }
            if (!/^v[0-9]+(?:\.[0-9]+)+$/.test(data.version)) return 'error';
            return data.service === 'started' || data.service === 'stopped'
                ? data.service : 'error';
        }

        // Explicitly historical unless the outcome has matched the operation ID.
        function lastSetupFailureDetail(data) {
            if (data && data.status === 'ok' && data.installed === false &&
                data.busy === false && data.setup === 'failed' &&
                data.service === 'error' && data.version === '' &&
                data.lastsetupfailure === 'release-list-unavailable') {
                return isRussian
                    ? 'Последняя зафиксированная причина первой установки: не удалось получить список стабильных версий Zapret2.'
                    : 'Last recorded first-install failure: could not obtain the list of stable Zapret2 releases.';
            }
            return '';
        }

        function renderRuntime(data) {
            const category = classifyRuntimeStatus(data);
            const installed = !!(data && data.installed === true);
            const service = data && ['started', 'stopped', 'error'].indexOf(data.service) !== -1
                ? data.service
                : 'error';
            const busy = !!(data && data.busy);
            const badge = $('#zapretServiceStatus');
            const serviceButton = $('#zapretServiceControl');
            const wasBusy = runtimeWasBusy;
            let failureReported = false;

            if (releaseApplyPending && (busy || (data && data.setup === 'installing'))) {
                releaseObservedBusy = true;
            }
            if (releaseApplyPending) {
                const outcome = releaseTerminalOutcome(data, releaseExpectedVersion,
                    releaseOriginalVersion, releaseOriginalService, releaseObservedBusy,
                    releaseOperationId);
                if (outcome === 'success') {
                    finishReleaseOperation(false, '');
                    helpInventoryLoaded = false;
                    requestResourceHelpInventory(true);
                } else if (outcome === 'failed' || outcome === 'release-list-failed') {
                    failureReported = true;
                    const detail = outcome === 'release-list-failed'
                        ? (isRussian ? 'Не удалось получить список стабильных версий Zapret2.'
                            : 'Could not obtain the list of stable Zapret2 releases.')
                        : lastSetupFailureDetail(data);
                    finishReleaseOperation(false, runtimeText.operationFailed + (detail ? ' ' + detail : ''));
                }
            }

            // Unknown native receipt must also lock the release Install
            // control; the backend independently repeats this refusal.
            if (data && data.reason === 'status-unavailable') {
                releaseNeedsReview = true;
            }
            currentRuntimeInstalled = installed;
            if (!busy) {
                currentServiceState = category === 'started' || category === 'stopped'
                    ? category : 'error';
            }
            badge.removeClass('label-success label-default label-danger label-info');
            badge.attr('title', data && data.reason === 'status-unavailable'
                ? runtimeText.statusUnavailable : lastSetupFailureDetail(data));

            if (category === 'installing') {
                // Native setup holds FD9; do not mistake transient stopped or
                // error service status for terminal installation failure.
                badge.addClass('label-info').text(runtimeText.installing);
                $('#zapretRuntimeVersion').text(data.version || '—');
                serviceButton.hide().prop('disabled', true);
            } else if (category === 'not-installed') {
                badge.addClass('label-default').text(runtimeText.notInstalled);
                $('#zapretRuntimeVersion').text('—');
                serviceButton.hide().prop('disabled', true);
            } else if (category === 'started') {
                badge.addClass('label-success').text(runtimeText.started);
                $('#zapretRuntimeVersion').text(data.version || '—');
                serviceButton.show().text(runtimeText.stop).prop('disabled', busy);
            } else if (category === 'stopped') {
                badge.addClass('label-default').text(runtimeText.stopped);
                $('#zapretRuntimeVersion').text(data.version || '—');
                serviceButton.show().text(runtimeText.start).prop('disabled', busy);
            } else {
                badge.addClass('label-danger').text(runtimeText.error);
                $('#zapretRuntimeVersion').text(data && data.version || '—');
                serviceButton.hide().prop('disabled', true);
            }

            if (wasBusy && !busy && data && data.setup === 'failed' && !failureReported &&
                !releaseApplyPending) {
                const detail = lastSetupFailureDetail(data);
                showRuntimeError(runtimeText.setupError, runtimeText.operationFailed + (detail ? ' ' + detail : ''));
            }
            runtimeWasBusy = busy;
            setRuntimeBusy(busy);
            ensureRuntimePolling(busy);
        }

        function renderRuntimeRequestFailure() {
            if (releaseApplyPending || runtimeWasBusy) {
                // Transient API failures are not evidence that native setup
                // failed. Preserve the last valid view and continue polling.
                ensureRuntimePolling(runtimeWasBusy);
                setRuntimeBusy(runtimeWasBusy);
                return;
            }
            // No verified state means a new install is NOT safe to dispatch.
            releaseNeedsReview = true;
            currentRuntimeInstalled = false;
            currentServiceState = 'error';
            $('#zapretServiceStatus')
                .removeClass('label-success label-default label-danger label-info')
                .addClass('label-danger')
                .text(runtimeText.error)
                .attr('title', runtimeText.statusUnavailable);
            $('#zapretRuntimeVersion').text('—');
            $('#zapretServiceControl').hide().prop('disabled', true);
            setRuntimeBusy(false);
        }

        function refreshRuntime() {
            if (releaseApplyPending && releaseApplyStartedAt &&
                Date.now() - releaseApplyStartedAt >= releaseApplyDeadlineMs) {
                finishReleaseOperation(true, runtimeText.applyReview);
                ensureRuntimePolling(runtimeWasBusy);
                setRuntimeBusy(runtimeWasBusy);
            }
            // Never stack multiple 30s status requests while setup.lock/FD9
            // is held: one request in flight is sufficient.
            if (runtimeStatusInFlight) return;
            runtimeStatusInFlight = true;
            return $.ajax({
                type: 'POST',
                url: '/api/zapret/service/runtime',
                dataType: 'json',
                timeout: 30000
            }).done(renderRuntime).fail(renderRuntimeRequestFailure).always(function() {
                runtimeStatusInFlight = false;
            });
        }

        function refreshReleases(selectedVersion) {
            const select = $('#zapretReleaseSelect');
            select.prop('disabled', true).empty().append(
                $('<option/>').attr('value', '').text(runtimeText.loading)
            );

            return $.ajax({
                type: 'POST',
                url: '/api/zapret/service/releases',
                dataType: 'json',
                timeout: 60000
            }).done(function(data) {
                select.empty();
                if (!data || data.status !== 'ok' || !Array.isArray(data.releases)) {
                    select.append($('<option/>').attr('value', '').text(runtimeText.unavailable));
                    setRuntimeBusy(runtimeWasBusy);
                    return;
                }

                data.releases.forEach(function(release) {
                    select.append($('<option/>').attr('value', release).text(release));
                });
                if (selectedVersion && select.find('option[value="' + selectedVersion + '"]').length) {
                    select.val(selectedVersion);
                }
                setRuntimeBusy(runtimeWasBusy);
            }).fail(function() {
                select.empty().append($('<option/>').attr('value', '').text(runtimeText.unavailable));
                setRuntimeBusy(runtimeWasBusy);
            });
        }

        function isResourceAdvancedEnabled() {
            return $('#show_advanced_frm_GeneralSettings').hasClass('fa-toggle-on');
        }

        function updateResourceAdvancedVisibility() {
            $('#zapretExtraRemoveRow').toggle(isResourceAdvancedEnabled());
        }

        // This is the native OPNsense Advanced toggle, independent of Help.
        const resourceAdvancedIcon = document.getElementById('show_advanced_frm_GeneralSettings');
        if (resourceAdvancedIcon && window.MutationObserver) {
            const observer = new MutationObserver(updateResourceAdvancedVisibility);
            observer.observe(resourceAdvancedIcon, {attributes: true, attributeFilter: ['class']});
        }
        updateResourceAdvancedVisibility();

        function isResourceHelpEnabled() {
            // Native OPNsense 26.7 Form Help has two authoritative signals:
            // the actual toggle class and the per-tab Full Help preset plus
            // the visible native help source. initFormHelpUI() can reapply a
            // stored preset with toggleClass() on the icon, leaving the icon
            // visually OFF while its real help sources remain shown.
            if ($('#show_all_help_frm_GeneralSettings').hasClass('fa-toggle-on')) {
                return true;
            }
            let preset = false;
            try {
                preset = !!window.sessionStorage &&
                    window.sessionStorage.getItem('all_help_preset') === '1';
            } catch (error) {
                // Storage can be disabled; never infer Full Help from failure.
                return false;
            }
            const nativeHelp = $('[id="row_zapret.strategy.trafficargs"] ' +
                'div[data-for="help_for_zapret.strategy.trafficargs"]');
            return preset && nativeHelp.length === 1 &&
                nativeHelp.hasClass('show') && !nativeHelp.hasClass('hidden');
        }

        function renderResourceHelpInventory(data) {
            const panel = $('#zapretExtraResourceHelp');
            panel.empty();
            if (!data || data.status !== 'ok' ||
                typeof data.installed !== 'boolean' ||
                !Array.isArray(data.lua) || !Array.isArray(data.bin)) {
                // A missing/corrupt cache is UNKNOWN, never evidence of absence.
                panel.append($('<p/>').text(extrasText.listUnavailable));
                return;
            }
            helpInventoryLastInstalled = data.installed;
            if (!data.installed) {
                // The optional bundle is absent, but the verified cache can
                // still contain native Zapret2 Lua/BIN. Display both facts.
                panel.append($('<p/>').text(extrasText.installHelp));
            }
            const legend = $('<div/>', {'class': 'zapret-resource-legend'});
            $('<span/>', {'class': 'text-success'}).text(extrasText.native).appendTo(legend);
            $('<span/>', {'class': 'text-info'}).text(extrasText.other).appendTo(legend);
            panel.append(legend);
            const columns = $('<div/>', {'class': 'zapret-resource-columns'});
            [['lua', extrasText.lua], ['bin', extrasText.bin]].forEach(function(pair) {
                const name = pair[0];
                const items = Array.isArray(data[name]) ? data[name] : [];
                const column = $('<div/>', {'class': 'zapret-resource-column'});
                $('<strong/>').text(pair[1] + ' (' + items.length + ')').appendTo(column);
                const list = $('<ul/>', {'class': 'list-unstyled zapret-resource-list'});
                items.forEach(function(item) {
                    if (!item || typeof item.name !== 'string' ||
                        !/^[A-Za-z0-9_.+\-]+\.(lua|bin)$/.test(item.name)) return;
                    $('<li/>').addClass(item.origin === 'upstream' ? 'text-success' : 'text-info')
                        .text(item.name).appendTo(list);
                });
                if (!list.children().length) {
                    $('<li/>', {'class': 'text-muted'}).text(extrasText.none).appendTo(list);
                }
                column.append(list);
                columns.append(column);
            });
            panel.append(columns);
        }

        function requestResourceHelpInventory(force) {
            if (!isResourceHelpEnabled()) return;
            if (helpInventoryRequest) {
                helpInventoryPendingRefresh = helpInventoryPendingRefresh || !!force;
                return;
            }
            if (helpInventoryLoaded && !force) return;
            helpInventoryRequest = true;
            $.ajax({
                type: 'POST',
                url: '/api/zapret/service/resourcesInventory',
                dataType: 'json',
                timeout: 10000
            }).done(function(data) {
                helpInventoryLoaded = !!data && data.status === 'ok';
                if (isResourceHelpEnabled()) renderResourceHelpInventory(data);
            }).fail(function() {
                if (isResourceHelpEnabled()) renderResourceHelpInventory(null);
            }).always(function() {
                helpInventoryRequest = false;
                if (helpInventoryPendingRefresh) {
                    helpInventoryPendingRefresh = false;
                    requestResourceHelpInventory(true);
                }
            });
        }

        function updateResourceHelpVisibility() {
            const enabled = isResourceHelpEnabled();
            const panel = $('#zapretExtraResourceHelp');
            panel.toggle(enabled);
            // The Strategies info field is a separate native info row, NOT
            // a native help-block. Its label and body obey the visible Help
            // switch exactly; no persisted preset may override OFF.
            const info = $('#zapretStrategiesInfoSource');
            if (info.length) {
                info.closest('tr').toggle(
                    $('#show_all_help_frm_GeneralSettings').hasClass('fa-toggle-on')
                ).addClass('zapret-context-help-row');
                info.addClass('zapret-context-help');
            }
            // Every new help opening reads the cheap CACHE again, not Git.
            if (enabled && !resourceHelpWasVisible) {
                panel.text(extrasText.loading);
                requestResourceHelpInventory(true);
            }
            resourceHelpWasVisible = enabled;
        }

        // Observe the same icon controlled by OPNsense's full-help switch,
        // including keyboard shortcuts; do not introduce a second help toggle.
        const resourceHelpIcon = document.getElementById('show_all_help_frm_GeneralSettings');
        if (resourceHelpIcon && window.MutationObserver) {
            const observer = new MutationObserver(updateResourceHelpVisibility);
            observer.observe(resourceHelpIcon, {attributes: true, attributeFilter: ['class']});
        }
        // The stock OPNsense initFormHelpUI() restores a stored Help preset
        // by toggling the icon class and then setting 'show' on real help
        // sources. At the icon mutation, the help source may still be hidden.
        // Observe that second native transition as well. No new toggle,
        // synthetic event or polling: a true OFF stays OFF.
        const resourceHelpNativeSource = document.querySelector(
            '[id="row_zapret.strategy.trafficargs"] ' +
            'div[data-for="help_for_zapret.strategy.trafficargs"]'
        );
        if (resourceHelpNativeSource && window.MutationObserver) {
            const sourceObserver = new MutationObserver(updateResourceHelpVisibility);
            sourceObserver.observe(resourceHelpNativeSource,
                {attributes: true, attributeFilter: ['class']});
        }
        updateResourceHelpVisibility();

        function extrasLabel(data) {
            const phase = data && data.phase || 'unknown';
            const installed = data && data.installed;
            const detail = data && typeof data.detail === 'string' ? data.detail : '';

            // Active transactions and unsafe recovery must never be
            // represented as a completed installation or absence.
            switch (phase) {
                case 'downloading': return extrasText.downloading;
                case 'verifying': return extrasText.verifying;
                case 'installing': return extrasText.installing;
                case 'recovering': return extrasText.recovering;
                case 'removing': return extrasText.removing;
                case 'restore_failed': return extrasText.restoreFailed + ' · ' + extrasText.log;
                case 'recovery_required': return extrasText.review + ' · ' + extrasText.log;
                case 'failed':
                    // R1 deliberate Remove failure AFTER verified native rollback.
                    // Other installation failures retain their real error label.
                    if (installed === true && /^REMOVE_FAILED_RESTORED:/.test(detail)) {
                        return extrasText.restored;
                    }
                    return extrasText.failed + ' · ' + extrasText.log;
            }

            // The same validated inventory cache drives full Help and this
            // summary. An unknown cache is NOT "not installed".
            if (installed !== true && installed !== false) return extrasText.unavailable;
            if (phase === 'not_installed' && installed) {
                return extrasText.review + ' · ' + extrasText.log;
            }
            if (!installed) return extrasText.notInstalled;
            if (phase === 'restored') return extrasText.restored;
            if (phase === 'ready') {
                const revision = /^[a-f0-9]{40}$/.test(data.revision || '') ?
                    ' · ' + data.revision.slice(0, 12) : '';
                return extrasText.ready + ': Lua ' + (data.lua || 0) +
                    ', BIN ' + (data.bin || 0) + revision;
            }
            if (phase === 'no_recovery_needed') return extrasText.ready;
            // Unknown/foreign receipt: do not advertise Ready by inference.
            return extrasText.unavailable;
        }

        function stopExtrasPolling() {
            if (extraPoll !== null) {
                window.clearInterval(extraPoll);
                extraPoll = null;
            }
            extraPollAttempts = 0;
        }

        // A fast operation may finish without a polled busy=1 transition.
        // Match the persisted terminal receipt to this exact user click.
        function extraOperationTerminal(data, operation) {
            return !!operation && !!data && data.operation === operation &&
                !data.busy && ['ready', 'failed', 'restore_failed',
                    'recovery_required'].indexOf(data.phase) !== -1;
        }

        // Never interpret a different job's receipt as successful Remove.
        function extraRemoveTerminal(data, operation) {
            return /^[a-f0-9]{32}$/.test(operation || '') && !!data &&
                data.operation === operation && data.busy === false &&
                ['not_installed', 'ready', 'failed', 'restore_failed',
                    'recovery_required'].indexOf(data.phase) !== -1;
        }

        // Read-only dry_run_only plans intentionally have ready=false: only
        // the authenticated POST + server-side current plan can authorize mutation.
        function validExtraRemovePlan(data) {
            return !!data && data.status === 'ok' && data.ready === false &&
                Number.isInteger(data.lua) && data.lua >= 0 &&
                Number.isInteger(data.bin) && data.bin >= 0 &&
                Number.isInteger(data.total) && data.total === data.lua + data.bin &&
                /^[a-f0-9]{64}$/.test(data.inventory_sha256 || '');
        }

        function renderExtras(data) {
            if (!data || data.status !== 'ok') {
                extraStateKnown = false;
                extraNeedsReview = true;
                extraBusy = false;
                $('#zapretExtraState').text(extrasText.unavailable);
                stopExtrasPolling();
                setRuntimeBusy(runtimeWasBusy);
                return;
            }

            extraStateKnown = true;
            extraBusy = !!data.busy;
            // F5 during a confirmed native Remove: reattach only to the
            // persisted correlated worker, never issue a second mutation.
            if (!extraRemovePending && !extraInstallPending && data.phase === 'removing' &&
                data.busy === true && /^[a-f0-9]{32}$/.test(data.operation || '')) {
                extraRemovePending = true;
                extraRemoveOperation = data.operation;
            }
            if ((data.phase === 'removing' && !data.busy && !extraRemovePending) ||
                (data.phase === 'not_installed' && data.installed === true)) {
                // Inconsistent or interrupted receipt: disable mutating controls
                // until explicit review instead of treating an idle PID as success.
                extraNeedsReview = true;
            }
            if (typeof data.installed === 'boolean') {
                if (helpInventoryLoaded && helpInventoryLastInstalled !== data.installed) {
                    // A cache-backed install/removal boundary changed while
                    // Help is open. Re-read the same cache, never scan Git.
                    helpInventoryLoaded = false;
                    requestResourceHelpInventory(true);
                }
                helpInventoryLastInstalled = data.installed;
            }
            if (['restore_failed', 'recovery_required'].indexOf(data.phase) >= 0) {
                extraNeedsReview = true;
            }
            $('#zapretExtraState').text(extrasLabel(data));
            if (extraInstallPending && extraOperationTerminal(data, extraExpectedOperation)) {
                helpInventoryLoaded = false;
                requestResourceHelpInventory(true);
                extraInstallPending = false;
                extraExpectedOperation = '';
                if (data.phase !== 'ready') {
                    extraNeedsReview = true;
                }
                refreshRuntime();
            }
            if (extraRemovePending && extraRemoveTerminal(data, extraRemoveOperation)) {
                const success = data.phase === 'not_installed' &&
                    data.installed === false && data.lua === 0 && data.bin === 0;
                extraRemovePending = false;
                extraRemoveOperation = '';
                if (success) {
                    helpInventoryLoaded = false;
                    requestResourceHelpInventory(true);
                    $('#zapretExtraState').text(extrasText.removeCompleted);
                } else {
                    extraNeedsReview = true;
                    // REMOVE_FAILED_RESTORED is emitted only AFTER the
                    // original native owner and resource inodes were restored.
                    const restored = data.phase === 'failed' && data.installed === true &&
                        typeof data.detail === 'string' &&
                        /^REMOVE_FAILED_RESTORED:/.test(data.detail);
                    $('#zapretExtraState').text(restored ? extrasText.removeRestored :
                        (data.phase === 'restore_failed' ? extrasText.restoreFailed :
                            extrasText.removeFailed) + ' · ' + extrasText.log);
                }
                refreshRuntime();
            }
            if (extraNeedsReview && !extraRemovePending &&
                ['ready', 'not_installed'].indexOf(data.phase) >= 0) {
                $('#zapretExtraState').text(extrasText.review + ' · ' + extrasText.log);
            }
            if (extraInstallPending || extraRemovePending || extraBusy) {
                if (extraPoll === null) {
                    extraPollAttempts = 0;
                    extraPoll = window.setInterval(refreshExtrasStatus, 2000);
                }
            } else {
                stopExtrasPolling();
            }
            setRuntimeBusy(runtimeWasBusy);
        }

        function refreshExtrasStatus() {
            if (++extraPollAttempts > 300) {
                extraNeedsReview = true;
                extraInstallPending = false;
                extraRemovePending = false;
                extraRemoveOperation = '';
                extraBusy = false;
                stopExtrasPolling();
                $('#zapretExtraState').text(extrasText.review + ' · ' + extrasText.log);
                setRuntimeBusy(runtimeWasBusy);
                return;
            }
            $.ajax({
                type: 'POST',
                url: '/api/zapret/service/resourcesStatus',
                dataType: 'json',
                timeout: 15000
            }).done(renderExtras).fail(function() {
                extraStateKnown = false;
                if (extraRemovePending && extraRemoveOperation) {
                    // A temporary status transport failure must not lead to
                    // a second destructive request or an invented success.
                    $('#zapretExtraState').text(extrasText.removeUncertain);
                    setRuntimeBusy(runtimeWasBusy);
                    return;
                }
                extraNeedsReview = true;
                extraBusy = false;
                stopExtrasPolling();
                $('#zapretExtraState').text(extrasText.unavailable);
                setRuntimeBusy(runtimeWasBusy);
            });
        }

        $('#zapretServiceTitle').text(runtimeText.title);
        $('#zapretRepositoryReleasesLabel').text(runtimeText.repositoryReleases);

        $('#zapretServiceControl').off('click').on('click', function(event) {
            event.preventDefault();
            if (strategiesApplyPending || strategiesApplyNeedsReview || runtimeWasBusy ||
                extraBusy || extraInstallPending || extraNeedsReview ||
                (currentServiceState !== 'started' && currentServiceState !== 'stopped')) {
                return;
            }

            const button = $(this);
            const action = currentServiceState === 'started' ? 'stop' : 'start';
            button.prop('disabled', true);
            $.ajax({
                type: 'POST',
                url: '/api/zapret/service/' + action,
                dataType: 'json',
                timeout: 600000
            }).done(function() {
                const receipt = arguments[0];
                // S11-C: the same original FD9 supplies a pre-action status
                // observation and independently verified terminal status.
                // This is not an authenticated PID/generation transition:
                // for unproven before states retain UNKNOWN/terminal-only.
                const terminal = receipt && receipt.lifecycle_result;
                const stopped = action === 'stop';
                const beforeStateValid = terminal && (
                    (terminal.runtime_before === 'UNKNOWN' &&
                     terminal.stage === 'terminal-only') ||
                    ((terminal.runtime_before === 'STOPPED' ||
                      terminal.runtime_before === 'RUNNING') &&
                     terminal.stage === 'before-after-state'));
                const typedTerminal = terminal && typeof terminal === 'object' &&
                    !Array.isArray(terminal) && Object.keys(terminal).length === 12 &&
                    terminal.schema === 1 && terminal.action === action &&
                    terminal.operation_id === null &&
                    terminal.code === (stopped ? 'TERMINAL_STOPPED_CONFIRMED'
                        : 'TERMINAL_RUNNING_CONFIRMED') &&
                    beforeStateValid === true &&
                    terminal.exit_status === 0 &&
                    terminal.runtime_after === (stopped ? 'STOPPED' : 'RUNNING') &&
                    terminal.active_generation === null &&
                    terminal.verification === 'verified' &&
                    terminal.stderr_excerpt === null && terminal.log_ref === null;
                if ((!receipt || receipt.status !== 'ok' ||
                    receipt.action !== action ||
                    receipt.state !== (action === 'stop' ? 'stopped' : 'started') ||
                    receipt.verified !== true || typedTerminal !== true)) {
                    // A 200 without a native terminal receipt is uncertainty,
                    // not success. Never echo untrusted response contents.
                    showRuntimeError(runtimeText.serviceError, action === 'stop'
                        ? (isRussian
                            ? 'Остановка Zapret2 не подтверждена. Проверьте состояние службы и журнал.'
                            : 'Zapret2 Stop was not confirmed. Check the service status and log.')
                        : (isRussian
                            ? 'Запуск Zapret2 не подтверждён. Проверьте состояние службы и журнал.'
                            : 'Zapret2 Start was not confirmed. Check the service status and log.'));
                    refreshRuntime();
                    return;
                }
                refreshRuntime();
                updateServiceControlUI('zapret');
            }).fail(function(xhr) {
                const response = xhr && xhr.responseJSON;
                // OPNsense native UserException uses errorMessage/errorTitle
                // (not the legacy "message" key). Accept ONLY three known,
                // pre-dispatch WAN failures for Start; never echo unexpected
                // raw PHP/configd errors or reuse Start text for Stop.
                const nativeStartErrors = {
                    'Select a WAN interface': 'Select a WAN interface',
                    'Selected WAN interface is not assigned or unavailable':
                        'Selected WAN interface is not assigned or unavailable',
                    'Saved WAN preflight is unavailable':
                        'Saved WAN preflight is unavailable',
                    // This is a fixed PHP mapping of an original FD9 refusal.
                    'Zapret2 Start refused: engine is not installed.':
                        'Zapret2 engine is not installed. Install an engine version first.',
                    'Zapret2 Start refused: configuration template generation failed.':
                        'Zapret2 could not generate its configuration. Check the service log.',
                    'Zapret2 Start failed: no live engine PID was verified during readiness checks. Configuration preserved; service stopped.': 'Zapret2 Start failed: no live engine PID was verified during readiness checks. Configuration preserved; service stopped.',
                    // Historical fixed receipt; never repeat the unsupported exit claim.
                    'Zapret2 Start failed: engine process exited before readiness. Configuration preserved; service stopped.': 'Zapret2 Start failed: no live engine PID was verified during readiness checks. Configuration preserved; service stopped.',
                    'Zapret2 Start failed: engine stability was not verified. Configuration preserved; service stopped.': 'Zapret2 Start failed: engine stability was not verified. Configuration preserved; service stopped.',
                    'Zapret2 Start failed: IPFW rejected the rule. Configuration preserved; service stopped.': 'Zapret2 Start failed: IPFW rejected the rule. Configuration preserved; service stopped.',
                    'Укажите WAN интерфейс': 'Select a WAN interface',
                    'Укажите WAN-интерфейс.': 'Select a WAN interface'
                };
                const nativeError = response && response.errorMessage;
                // The diagnostic suffix is a bounded canonical receipt from the
                // same failing request, never a later Status error or raw stderr.
                let diagnosticMessage = '';
                if (action === 'start' && typeof nativeError === 'string' && nativeError.length <= 1024) {
                    const parts = nativeError.split('\nZapret2 diagnostic: ');
                    if (parts.length === 2 && Object.prototype.hasOwnProperty.call(nativeStartErrors, parts[0])) {
                        const causes = {
                            'Zapret2 Start failed: no live engine PID was verified during readiness checks. Configuration preserved; service stopped.': ['D16', 'ENGINE_START_NO_LIVE_PID'],
                            'Zapret2 Start failed: engine stability was not verified. Configuration preserved; service stopped.': ['D16', 'ENGINE_START_STABILITY_UNVERIFIED'],
                            'Zapret2 Start failed: IPFW rejected the rule. Configuration preserved; service stopped.': ['D17', 'IPFW_ATTACH_FAILED']
                        };
                        const expected = causes[parts[0]];
                        try {
                            const d = JSON.parse(parts[1]);
                            const engine = ['hostlists load failed. this is fatal.', 'ipset load failed. this is fatal.',
                                'out of memory', 'bind (DIVERT4): Address already in use',
                                'socket (DIVERT4): Permission denied', 'socket (DIVERT4): Operation not permitted'];
                            const ipfw = ['Invalid argument', 'Operation not permitted', 'Permission denied',
                                'No buffer space available', 'Cannot allocate memory', 'File exists', 'No such process']
                                .map(s => 'ipfw: getsockopt(IP_FW_XADD): ' + s);
                            if (expected && d && typeof d.operation_id === 'string' && d.operation_id.length === 32 && /^[a-f0-9]{32}$/.test(d.operation_id) &&
                                typeof d.log_ref === 'string' && d.log_ref.startsWith('original-shared-apply-journal:' + d.operation_id + ':') &&
                                d.log_ref.split(':').length === 3 && d.log_ref.split(':')[2].length === 64 &&
                                /^[a-f0-9]{64}$/.test(d.log_ref.split(':')[2]) &&
                                (d.stderr_excerpt === null || (expected[0] === 'D16' ? engine : ipfw).includes(d.stderr_excerpt)) &&
                                parts[1] === JSON.stringify({schema:1, action:'start', operation_id:d.operation_id,
                                    code:expected[1], stage:expected[0], exit_status:70, runtime_before:'STOPPED',
                                    runtime_after:'STOPPED', active_generation:null, verification:'verified',
                                    stderr_excerpt:d.stderr_excerpt, log_ref:d.log_ref})) {
                                diagnosticMessage = localizeStrategiesApplyError(parts[0]) + ' ' +
                                    (isRussian ? 'Диагностика: ' : 'Diagnostic: ') + expected[0] + ' / ' + expected[1] +
                                    (isRussian ? '; код возврата команды: 70' : '; command rc: 70') +
                                    (isRussian ? '; операция: ' : '; operation: ') + d.operation_id +
                                    (d.stderr_excerpt === null ? '' : '; stderr: ' + d.stderr_excerpt) +
                                    (isRussian ? '; ссылка на запись: ' : '; log reference: ') + d.log_ref;
                            }
                        } catch (e) { /* Unqualified diagnostic remains unconfirmed. */ }
                    }
                }
                if (diagnosticMessage) {
                    showRuntimeError(runtimeText.serviceError, diagnosticMessage);
                    refreshRuntime();
                    return;
                }
                const knownStartError = action === 'start' &&
                    typeof nativeError === 'string' &&
                    Object.prototype.hasOwnProperty.call(nativeStartErrors, nativeError)
                    ? nativeStartErrors[nativeError] : '';
                // S05l: display only allowlisted native errorMessage keys
                // for Start; legacy response.message may carry untrusted
                // configd/PHP content and must never reach the dialog.
                // Stop retains its independent fixed FD9/error fallback.
                const message = action === 'stop' ? '' : knownStartError;
                // S05c2a: accept only a fixed, safe PHP mapping of a genuine
                // FD9 lockf timeout. Never show raw configd/errorMessage.
                const fd9BusyStop = action === 'stop' &&
                    nativeError === 'Zapret2 Stop refused: original lifecycle lock is busy.';
                const fd9BusyStart = action === 'start' &&
                    nativeError === 'Zapret2 Start refused: original lifecycle lock is busy.';
                // An unclassified transport/physical error is uncertainty,
                // NOT proof of a WAN failure or of a completed Stop. Use the
                // same action-specific RU/EN unconfirmed text as HTTP 200
                // with no verified terminal receipt; never echo raw stderr.
                const fallback = action === 'stop'
                    ? (isRussian
                        ? 'Остановка Zapret2 не подтверждена. Проверьте состояние службы и журнал.'
                        : 'Zapret2 Stop was not confirmed. Check the service status and log.')
                    : (isRussian
                        ? 'Запуск Zapret2 не подтверждён. Проверьте состояние службы и журнал.'
                        : 'Zapret2 Start was not confirmed. Check the service status and log.');
                showRuntimeError(runtimeText.serviceError,
                    fd9BusyStop
                        ? (isRussian
                            ? 'Остановка Zapret2 отклонена: другая операция удерживает блокировку службы.'
                            : 'Zapret2 Stop refused: original lifecycle lock is busy.')
                        : (fd9BusyStart
                            ? (isRussian
                                ? 'Запуск Zapret2 отклонён: другая операция удерживает блокировку службы.'
                                : 'Zapret2 Start refused: original lifecycle lock is busy.')
                            : (typeof message === 'string' && message
                                ? localizeStrategiesApplyError(message) : fallback)));
                refreshRuntime();
            });
        });

        $('#zapretReleaseApply').off('click').on('click', function(event) {
            event.preventDefault();
            const version = $('#zapretReleaseSelect').val();
            if (!version || runtimeWasBusy || releaseApplyPending ||
                strategiesApplyPending || strategiesApplyNeedsReview ||
                extraBusy || extraInstallPending || extraNeedsReview) {
                return;
            }

            // First install has service=error until the selected engine exists;
            // guard already-installed invalid owners, not a blank first setup.
            if ((currentRuntimeInstalled &&
                currentServiceState !== 'started' && currentServiceState !== 'stopped') ||
                releaseNeedsReview) return;
            releaseApplyPending = true;
            releaseExpectedVersion = version;
            releaseOperationId = '';
            releaseOriginalVersion = $('#zapretRuntimeVersion').text();
            releaseOriginalService = currentServiceState;
            releaseObservedBusy = false;
            releaseApplyStartedAt = Date.now();
            setRuntimeBusy(true);
            $.ajax({
                type: 'POST',
                url: '/api/zapret/service/install',
                data: {'version': version},
                dataType: 'json',
                timeout: 30000
            }).done(function(data) {
                if (data && data.status === 'ok' && data.version === version &&
                    typeof data.operationid === 'string' && /^[0-9a-f]{32}$/.test(data.operationid)) {
                    releaseOperationId = data.operationid;
                }
                // Start polling independently of whether the first status
                // response actually catches busy=1.
                ensureRuntimePolling(false);
                refreshRuntime();
                refreshReleases(data && data.version ? data.version : version);
            }).fail(function(xhr) {
                // Even a known pre-dispatch refusal does not prove the
                // absence of another transaction. Keep the review lock.
                finishReleaseOperation(true, releaseInstallFailureMessage(xhr));
                ensureRuntimePolling(false);
                setRuntimeBusy(runtimeWasBusy);
                refreshRuntime();
            });
        });

        $('#zapretExtraInstallText').text(extrasText.install);
        $('#zapretExtraRemoveText').text(extrasText.remove);
        // Match the existing Install button's rendered dimensions; no new
        // bespoke CSS button size or alternative OPNsense styling.
        $('#zapretExtraRemove').css({
            width: $('#zapretExtraInstall').outerWidth() + 'px',
            height: $('#zapretExtraInstall').outerHeight() + 'px'
        });
        updateResourceAdvancedVisibility();
        $('#zapretExtraRemove').off('click').on('click', function(event) {
            event.preventDefault();
            if (!isResourceAdvancedEnabled() || !extraStateKnown ||
                extraBusy || extraInstallPending || extraRemovePending || extraNeedsReview ||
                runtimeWasBusy || releaseApplyPending || strategiesApplyPending ||
                strategiesApplyNeedsReview || currentServiceState !== 'started') return;
            extraRemovePending = true;
            extraRemoveOperation = '';
            setRuntimeBusy(runtimeWasBusy);
            $.ajax({
                type: 'POST',
                url: '/api/zapret/service/resourcesRemovePlan',
                dataType: 'json',
                timeout: 130000
            }).done(function(plan) {
                if (!validExtraRemovePlan(plan)) {
                    extraRemovePending = false;
                    showRuntimeError(extrasText.removePlanTitle, extrasText.removePlanError);
                    return;
                }
                if (plan.total === 0) {
                    extraRemovePending = false;
                    BootstrapDialog.show({
                        type: BootstrapDialog.TYPE_INFO,
                        title: extrasText.removePlanTitle,
                        message: $('<div/>').text(extrasText.removeNoop),
                        buttons: [{
                            label: '{{ lang._("Close") }}',
                            action: function(dialog) { dialog.close(); }
                        }]
                    });
                    return;
                }
                const phrase = 'REMOVE ' + plan.total;
                const message = $('<div/>');
                $('<p/>').text(extrasText.removePlanInfo +
                    'Lua: ' + plan.lua + ', BIN: ' + plan.bin + '.').appendTo(message);
                $('<p/>').text(extrasText.removeWarning + phrase).appendTo(message);
                const confirmation = $('<input/>', {
                    type: 'text', 'class': 'form-control',
                    autocomplete: 'off', spellcheck: 'false',
                    'aria-label': phrase
                }).appendTo(message);
                let submitted = false;
                BootstrapDialog.show({
                    type: BootstrapDialog.TYPE_WARNING,
                    title: extrasText.removePlanTitle,
                    message: message,
                    closable: true,
                    onshown: function(dialog) {
                        const approve = dialog.getButton('zapretConfirmRemove');
                        approve.prop('disabled', true);
                        confirmation.on('input', function() {
                            approve.prop('disabled', confirmation.val() !== phrase);
                        }).trigger('focus');
                    },
                    onhide: function() {
                        if (!submitted) {
                            extraRemovePending = false;
                            setRuntimeBusy(runtimeWasBusy);
                        }
                    },
                    buttons: [{
                        label: extrasText.removeCancel,
                        action: function(dialog) { dialog.close(); }
                    }, {
                        id: 'zapretConfirmRemove',
                        label: extrasText.removeConfirm,
                        cssClass: 'btn-danger',
                        action: function(dialog) {
                            if (submitted || confirmation.val() !== phrase ||
                                !isResourceAdvancedEnabled() || extraNeedsReview) return;
                            submitted = true;
                            dialog.close();
                            // Exactly one authenticated POST. Any lost reply
                            // is ambiguous; never auto-resubmit the mutation.
                            $.ajax({
                                type: 'POST',
                                url: '/api/zapret/service/resourcesRemove',
                                data: {
                                    inventory_sha256: plan.inventory_sha256,
                                    confirmation: phrase
                                },
                                dataType: 'json',
                                timeout: 35000
                            }).done(function(receipt) {
                                if (receipt && ['ok', 'uncertain'].indexOf(receipt.status) >= 0 &&
                                    /^[a-f0-9]{32}$/.test(receipt.operation || '') &&
                                    (receipt.status !== 'ok' || receipt.started === true)) {
                                    extraRemoveOperation = receipt.operation;
                                    $('#zapretExtraState').text(extrasText.removing);
                                    refreshExtrasStatus();
                                    return;
                                }
                                extraRemovePending = false;
                                if (receipt && receipt.status === 'rejected' &&
                                    receipt.started === false) {
                                    showRuntimeError(extrasText.removePlanTitle, extrasText.removeRejected);
                                } else if (receipt && receipt.status === 'unavailable' &&
                                    receipt.started === false) {
                                    showRuntimeError(extrasText.removePlanTitle, extrasText.removePlanError);
                                } else {
                                    extraNeedsReview = true;
                                    $('#zapretExtraState').text(extrasText.removeUncertain);
                                }
                                refreshExtrasStatus();
                            }).fail(function() {
                                // No operation ID: we cannot prove it did not start.
                                extraRemovePending = false;
                                extraNeedsReview = true;
                                $('#zapretExtraState').text(extrasText.removeUncertain);
                                refreshRuntime();
                                setRuntimeBusy(runtimeWasBusy);
                            });
                        }
                    }]
                });
            }).fail(function() {
                extraRemovePending = false;
                showRuntimeError(extrasText.removePlanTitle, extrasText.removePlanError);
            }).always(function() {
                setRuntimeBusy(runtimeWasBusy);
            });
        });
        $('#zapretExtraState').text(extrasText.notInstalled);
        $('#zapretExtraInstall').off('click').on('click', function(event) {
            event.preventDefault();
            if (!extraStateKnown || extraBusy || extraInstallPending || extraNeedsReview ||
                runtimeWasBusy || releaseApplyPending || strategiesApplyPending ||
                strategiesApplyNeedsReview || currentServiceState !== 'started') {
                return;
            }
            extraInstallPending = true;
            extraExpectedOperation = '';
            setRuntimeBusy(true);
            $.ajax({
                type: 'POST',
                url: '/api/zapret/service/resourcesInstall',
                dataType: 'json',
                timeout: 30000
            }).done(function(data) {
                if (!data || data.status !== 'ok' || !data.started ||
                    !/^[a-f0-9]{32}$/.test(data.operation || '')) {
                    extraNeedsReview = true;
                    extraInstallPending = false;
                    $('#zapretExtraState').text(extrasText.failed);
                } else {
                    extraExpectedOperation = data.operation;
                }
                refreshExtrasStatus();
            }).fail(function() {
                extraInstallPending = false;
                extraExpectedOperation = '';
                extraNeedsReview = true;
                $('#zapretExtraState').text(extrasText.failed + ' · ' + extrasText.log);
                refreshRuntime();
            });
        });

        mountFoundHostlists();
        reloadSettings().done(loadFiveHostlists);
        refreshRuntime();
        refreshReleases();
        refreshExtrasStatus();

        $('#zapretReleaseApplyText').text(runtimeText.apply);
        $('#zapretPreviewAct span').text(isRussian ? 'Проверить и показать' : 'Validate and Preview');
        // P5c: use UNSAVED form data; never submit an Apply transaction.
        $('#zapretPreviewAct').off('click').on('click', function(event) {
            event.preventDefault();
            if (foundHostlistDirty()) {
                showRuntimeError(runtimeText.applyError, isRussian
                    ? 'Чтобы проверить стратегию с правками найденных доменов, сначала примените списки.'
                    : 'Apply found-list edits before previewing the strategies that use them.');
                return;
            }
            if (previewPending || strategiesApplyPending || strategiesApplyNeedsReview ||
                runtimeWasBusy || releaseApplyPending || releaseNeedsReview ||
                extraBusy || extraInstallPending || extraRemovePending || extraNeedsReview) return;
            previewPending = true;
            setRuntimeBusy(true);
            const ru = isRussian;
            const heading = ru ? 'Проверить и показать' : 'Validate and Preview';
            const failure = ru
                ? 'Не удалось проверить несохранённые настройки. Ничего не применено.'
                : 'Unable to validate unsaved settings. Nothing was applied.';
            $.ajax({
                type: 'POST',
                url: '/api/zapret/settings/preview',
                data: strategiesMultipart(null),
                processData: false,
                contentType: false,
                dataType: 'json',
                timeout: 170000
            }).done(function(data) {
                handleFormValidation('frm_GeneralSettings',
                    localizeStrategiesFieldErrors((data && data.validations) || {}));
                if (!data || data.result !== 'preview') {
                    showRuntimeError(heading, failure);
                    return;
                }
                const shape = data.structure || {};
                const native = data.native_validation || {};
                const profiles = Array.isArray(shape.profiles) ? shape.profiles : [];
                const lines = [
                    (ru ? 'Проверка: ' : 'Validation: ') + String(data.status || 'unavailable'),
                    (ru ? 'Нативная проверка: ' : 'Native dry-run: ') +
                        String(native.engine_native_dry_run || 'not_run'),
                    (ru ? 'Проверка сопоставления: ' : 'Mapped validator: ') +
                        String(native.mapped_validation || 'not_run'),
                    (ru ? 'Профили (структурная оценка): ' : 'Profiles (structural estimate): ') +
                        String(profiles.length)
                ];
                profiles.slice(0, 32).forEach(function(p) {
                    const ports = p.requested_ports || {};
                    lines.push('');
                    lines.push((ru ? 'Профиль ' : 'Profile ') + String(p.number || '?'));
                    lines.push('TCP: ' + (Array.isArray(ports.tcp) ? ports.tcp.join(', ') : '—') +
                        ' / UDP: ' + (Array.isArray(ports.udp) ? ports.udp.join(', ') : '—'));
                    lines.push('L7: ' + (Array.isArray(p.requested_l7) ? p.requested_l7.join(', ') : '—'));
                    lines.push((ru ? 'Режим выбора целей: ' : 'Target Mode: ') +
                        String(p.requested_default_mode || '—'));
                    lines.push((ru ? 'Селекторы: ' : 'Selectors: ') +
                        (Array.isArray(p.explicit_selectors) ? p.explicit_selectors.join(', ') : '—'));
                    (Array.isArray(p.lua_actions) ? p.lua_actions : []).slice(0, 16).forEach(function(a) {
                        lines.push('  ' + String(a.ordinal || '?') +
                            ': payload=' + String(a.payload || '—') +
                            ' → Lua=' + String(a.lua || '—'));
                    });
                    if (Array.isArray(p.warnings) && p.warnings.length) {
                        lines.push((ru ? 'Предупреждения: ' : 'Warnings: ') + p.warnings.join(', '));
                    }
                });
                if (profiles.length > 32) {
                    lines.push(ru ? 'Показаны первые 32 профиля.' : 'Only the first 32 profiles are displayed.');
                }
                if (Array.isArray(shape.warnings) && shape.warnings.length) {
                    lines.push((ru ? 'Предупреждения: ' : 'Warnings: ') + shape.warnings.join(', '));
                }
                lines.push('');
                lines.push(ru
                    ? 'Предпросмотр ничего не применяет. Даже успешный dry-run не доказывает обход DPI.'
                    : 'Preview applies nothing. A successful dry-run does not prove DPI bypass.');
                BootstrapDialog.show({
                    type: BootstrapDialog.TYPE_INFO,
                    title: heading,
                    message: $('<pre/>').text(lines.join('\n').slice(0, 20000))
                        .css({'white-space': 'pre-wrap', 'overflow-wrap': 'anywhere', 'max-height': '65vh'}),
                    buttons: [{
                        label: '{{ lang._("Close") }}',
                        action: function(dialog) { dialog.close(); }
                    }]
                });
            }).fail(function() {
                showRuntimeError(heading, failure);
            }).always(function() {
                previewPending = false;
                setRuntimeBusy(runtimeWasBusy);
            });
        });

        // One original-FD9 Apply, same result handling as Voice. A network
        // timeout is not proof that native Config/runtime/IPFW were untouched.
        $("#reconfigureAct").off('click').on('click', function(event) {
            event.preventDefault();
            if (strategiesApplyPending || strategiesApplyNeedsReview || previewPending ||
                extraBusy || extraInstallPending || extraNeedsReview || runtimeWasBusy ||
                releaseApplyPending) return;
            const intent = fiveHostlistIntent();
            if (!intent && foundHostlistDirty()) {
                showRuntimeError(runtimeText.applyError, isRussian
                    ? 'Не удалось подтвердить исходные списки. Сохраните текст правок перед обновлением страницы.'
                    : 'The source lists could not be verified. Copy your edits before reloading.');
                return;
            }
            const form = strategiesMultipart(intent);
            strategiesApplyPending = true;
            reconcileStrategiesApplyControls();

            function finishApply() {
                strategiesApplyPending = false;
                reconcileStrategiesApplyControls();
                updateServiceControlUI('zapret');
                refreshRuntime();
            }
            function needsReview(message) {
                strategiesApplyNeedsReview = true;
                if (message) {
                    showRuntimeError(runtimeText.applyError, message);
                } else {
                    showRuntimeError(runtimeText.applyError, runtimeText.strategiesReview);
                }
            }

            $.ajax({
                type: 'POST',
                url: '/api/zapret/settings/apply',
                data: form,
                processData: false,
                contentType: false,
                dataType: 'json',
                // Native configdpRun may run for 600s. A short default
                // timeout must not invite another Apply during that worker.
                timeout: 630000
            }).done(function(data) {
                handleFormValidation('frm_GeneralSettings',
                    localizeStrategiesFieldErrors((data && data.validations) || {}));
                if (data && data.result === 'saved' && data.status === 'ok') {
                    fiveHostlistBase = null;
                    fiveHostlistReady = false;
                    reloadSettings().then(loadFiveHostlists).done(function() {
                        if (!fiveHostlistReady) needsReview();
                        if (fiveHostlistReady && data.apply_decision === 'NO_CHANGE') {
                            BootstrapDialog.show({
                                type: BootstrapDialog.TYPE_INFO,
                                title: isRussian ? 'Изменений нет' : 'No changes',
                                message: isRussian
                                    ? 'Настройки не изменились. Служба не перезапускалась.'
                                    : 'Settings are unchanged. The service was not restarted.',
                                buttons: [{
                                    label: '{{ lang._("Close") }}',
                                    action: function(dialog) { dialog.close(); }
                                }]
                            });
                        } else if (fiveHostlistReady && data.apply_decision === 'SAVE_ONLY') {
                            BootstrapDialog.show({
                                type: BootstrapDialog.TYPE_INFO,
                                title: isRussian ? 'Настройки сохранены' : 'Settings saved',
                                message: isRussian
                                    ? 'Настройки сохранены. Служба не перезапускалась.'
                                    : 'Settings saved. The service was not restarted.',
                                buttons: [{
                                    label: '{{ lang._("Close") }}',
                                    action: function(dialog) { dialog.close(); }
                                }]
                            });
                        } else if (fiveHostlistReady && data.apply_decision === 'RELOAD') {
                            BootstrapDialog.show({
                                type: BootstrapDialog.TYPE_INFO,
                                title: isRussian ? 'Список обновлён' : 'List updated',
                                message: isRussian
                                    ? 'Список сохранён без перезапуска службы. Движок перечитает его при обработке трафика.'
                                    : 'The list was saved without restarting the service. The engine will reread it when processing traffic.',
                                buttons: [{
                                    label: '{{ lang._("Close") }}',
                                    action: function(dialog) { dialog.close(); }
                                }]
                            });
                        } else if (data.normalized && Array.isArray(data.normalization)) {
                            BootstrapDialog.show({
                                type: BootstrapDialog.TYPE_INFO,
                                title: isRussian ? 'Настройки нормализованы' : '{{ lang._("Settings normalized") }}',
                                message: $('<div/>').text(localizeStrategiesNormalizationSummary(data.normalization).join('\n'))
                                    .css('white-space', 'pre-line'),
                                buttons: [{
                                    label: '{{ lang._("Close") }}',
                                    action: function(dialog) { dialog.close(); }
                                }]
                            });
                        }
                    }).fail(function() {
                        // Applied, but our original Telegram baseline could
                        // not be refreshed. Do not retry from a stale form.
                        needsReview();
                    }).always(finishApply);
                } else {
                    if (!data || data.result !== 'failed' ||
                        data.requires_review === true) {
                        needsReview(localizeApplyFailure(data, 'strategies', isRussian) ||
                            (data && data.requires_review === true && !Object.prototype.hasOwnProperty.call(data, 'lifecycle_result') &&
                                data.reason === 'ipfw-attach-failed'
                                ? localizeStrategiesApplyError(data.message, data.reason) : null));
                    } else if (data.found_error) {
                        const invalid = foundHostlistFields.find(function(spec) {
                            return spec.source === data.found_error.source;
                        });
                        const line = data.found_error.line;
                        if (invalid && Number.isInteger(line) && line > 0) {
                            const field = $('#' + invalid.id);
                            if (!field.is(':visible')) $('#' + invalid.id + 'Toggle').trigger('click');
                            const message = isRussian
                                ? invalid.label + ', строка ' + line + '. Укажите домен без ! и ^.'
                                : invalid.label + ', line ' + line + '. Enter a valid domain without ! or ^.';
                            fiveHostlistStatus(message, true);
                            field.trigger('focus');
                        }
                    } else if (typeof data.message === 'string' && data.message) {
                        // Only explicitly rejected, pre-dispatch errors are
                        // editable without a new Config snapshot.
                        showRuntimeError(runtimeText.applyError,
                            localizeStrategiesApplyError(data.message, data.reason));
                    }
                    finishApply();
                }
            }).fail(function() {
                needsReview();
                finishApply();
            });
        });

        updateServiceControlUI('zapret');
    });
</script>

<style>
    /* One native Voice-style scale for switchable explanatory text.
       Do not change the input values, headers or technical code tokens. */
    #frm_GeneralSettings .help-block,
    #frm_GeneralSettings div[data-for^="help_for_"] small,
    #frm_GeneralSettings .zapret-context-help {
        font-family: inherit;
        font-size: 13px;
        line-height: 1.5;
        font-weight: 400;
    }
    /* The native help toggle must not create a duplicate third-column help
       for Exclude IPSet. The inline .help-block under its textarea remains
       visible, matching Exclude Domains in RU and EN. */
    #frm_GeneralSettings tr.zapret-exclude-ipset-inline-help-only > td:nth-child(3) > .help-block {
        display: none !important;
    }
    #zapretExtraResourceHelp { padding: 12px 4px 4px; }
    .zapret-resource-legend { display: flex; flex-wrap: wrap; gap: 6px 24px; margin-bottom: 12px; }
    .zapret-resource-columns { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 24px; }
    .zapret-resource-column { min-width: 0; }
    .zapret-resource-list { max-height: 360px; overflow-y: auto; margin-top: 8px; }
    .zapret-resource-list li { overflow-wrap: anywhere; line-height: 1.6; }
    @media (max-width: 700px) {
        .zapret-resource-columns { grid-template-columns: minmax(0, 1fr); }
    }
    #zapretServiceLine {
        display: grid;
        grid-template-columns: max-content max-content 14ch 12ch 4ch max-content minmax(130px, 150px) max-content;
        align-items: center;
        column-gap: 8px;
        min-height: 34px;
        min-width: max-content;
        white-space: nowrap;
    }

    #zapretRuntimeVersion {
        display: inline-block;
        width: 14ch;
    }

    #zapretServiceControlSlot {
        display: inline-block;
        width: 12ch;
    }

    #zapretServiceControl {
        min-width: 12ch;
    }

    #zapretServiceLine .zapret-service-spacer {
        display: inline-block;
        width: 4ch;
    }

    #zapretReleaseSelect {
        width: 150px;
        min-width: 130px;
    }
</style>

<div class="content-box __mb">
    {{ partial("layout_partials/base_form",['fields':generalForm,'id':'frm_GeneralSettings']) }}

    <div class="table-responsive">
        <table class="table table-striped table-condensed" style="table-layout: fixed; width: 100%; margin-bottom: 0;">
            <colgroup>
                <col style="width: 25%;" />
                <col style="width: 40%;" />
                <col style="width: 35%;" />
            </colgroup>
            <thead id="zapretServiceHeader" style="cursor: pointer;">
                <tr>
                    <th colspan="3">
                        <div style="padding-bottom: 5px; padding-top: 5px; font-size: 16px;">
                            <i id="zapretServiceCollapseIcon" class="fa fa-angle-down" aria-hidden="true"></i>
                            &nbsp;
                            <b id="zapretServiceTitle">Zapret2 Service</b>
                        </div>
                    </th>
                </tr>
            </thead>
            <tbody id="zapretServiceBody" class="collapsible">
                <tr>
                    <td colspan="3">
                        <div id="zapretServiceLine">
                            <b>{{ lang._("Status") }}:</b>
                            <span id="zapretServiceStatus" class="label label-danger">{{ lang._("Error") }}</span>
                            <strong id="zapretRuntimeVersion">—</strong>
                            <span id="zapretServiceControlSlot">
                                <button class="btn btn-default" id="zapretServiceControl" type="button" disabled style="display: none;">
                                    {{ lang._("Start") }}
                                </button>
                            </span>
                            <span class="zapret-service-spacer" aria-hidden="true"></span>
                            <label id="zapretRepositoryReleasesLabel" for="zapretReleaseSelect" style="margin-bottom: 0;">
                                Repository Releases
                            </label>
                            <select class="form-control" id="zapretReleaseSelect" disabled>
                                <option value="">Loading…</option>
                            </select>
                            <button class="btn btn-primary" id="zapretReleaseApply" type="button" disabled>
                                <span id="zapretReleaseApplyText">Install Version</span>
                                <i id="zapretReleaseApplyProgress"></i>
                            </button>
                        </div>
                    </td>
                </tr>
                <tr>
                    <td colspan="3">
                        <div id="zapretExtraResourcesLine" style="display:flex; align-items:center; gap:10px; flex-wrap:wrap;">
                            <button class="btn btn-default" id="zapretExtraInstall" type="button" disabled>
                                <span id="zapretExtraInstallText">Install Additional Resources</span>
                                <i id="zapretExtraProgress"></i>
                            </button>
                            <span id="zapretExtraState" role="status" aria-live="polite"></span>
                        </div>
                        <div id="zapretExtraRemoveRow" style="display:none; margin-top:8px;">
                            <button class="btn btn-default text-info" id="zapretExtraRemove" type="button" disabled>
                                <span id="zapretExtraRemoveText">Remove Additional Resources</span>
                                <i id="zapretExtraRemoveProgress"></i>
                            </button>
                        </div>
                        <div id="zapretExtraResourceHelp" style="display:none;" aria-live="polite"></div>
                    </td>
                </tr>
            </tbody>
        </table>
    </div>
</div>
<section class="grid-bottom-reserve __mt">
    <div class="alert content-box" style="display: flex; align-items: center; margin-bottom: 0;">
        <button
            class="btn btn-primary __mr"
            id="reconfigureAct"
            type="button">
            {{ lang._("Apply") }} <i id="reconfigureActProgress"></i>
        </button>
        <button class="btn btn-default __mr" id="zapretPreviewAct" type="button">
            <span>Validate and Preview</span> <i id="zapretPreviewProgress"></i>
        </button>
    </div>
</section>

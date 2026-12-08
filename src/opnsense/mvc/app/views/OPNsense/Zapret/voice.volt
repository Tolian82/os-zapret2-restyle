{# The original Voice GUI uses the common Strategies/Voice Apply for both ON and OFF. #}
<script>
$(document).ready(function () {
    "use strict";
    var isRussian = ((document.documentElement.lang || '').toLowerCase().indexOf('ru') === 0);
    var ru = isRussian;
    var text = ru ? {
                infoTitle: 'Как работают голосовые профили',
        infoText: 'WAN для голоса автоматически берётся со страницы «Стратегии» и здесь не настраивается. UDP/STUN-профили пяти сервисов используют общий движок Zapret2 и штатную операцию Apply вместе со «Стратегиями». «Применить» сохраняет настройки и переключает runtime/IPFW с проверяемым возвратом при ошибке. «Сохранить черновик» доступно только для выключенных профилей и не перезапускает службу. Голосовые профили применяются только через общий Apply; отдельной Voice-службы нет. Non-STUN остаётся в «Стратегиях».',
        parameters: 'Параметры передачи голоса', destinations: 'IP-адреса назначения',
        service: 'Служба Zapret2', apply: 'Применить', validate: 'Проверить', saveDraft: 'Сохранить черновик', applied: 'Настройки сохранены и применены к общему движку Zapret2', noChange: 'Настройки не изменились. Служба не перезапускалась.', saveOnly: 'Настройки сохранены. Служба остаётся остановленной.', applyFailed: 'Применение не подтверждено — проверьте ошибки и состояние службы', applyReview: 'Результат применения неизвестен. Проверьте состояние общей службы перед повторной попыткой; обновите страницу.', ipfwAttachFailed: 'IPFW отклонил правило Zapret2. Предыдущее состояние восстановлено. Проверьте службу и IPFW перед новой попыткой.', draftSaved: 'Черновик сохранён, без применения к службе', draftFailed: 'Черновик не сохранён', draftReview: 'Результат сохранения черновика неизвестен. Перезагрузите страницу и проверьте настройки перед повторной попыткой.', checkOk: 'Синтаксис проверен (без применения)', previewDraft: 'Проверить сохранённый черновик', previewOk: 'Черновики проверены под блокировкой службы; изменения не применены', previewFailed: 'Черновики должны быть сначала сохранены выключенными; проверьте настройки', checkFailed: 'Исправьте отмеченные поля', checkError: 'Проверка недоступна',
        notice: 'Кнопка «Применить» использует единый native Apply для включённых и выключенных профилей, с проверкой Config, runtime и IPFW. «Сохранить черновик» сохраняет только выключенные профили без переключения службы. При незавершённом общем применении проверьте состояние Zapret2, Config и IPFW; не запускайте повторное применение вслепую.',
        status: 'Статус', running: 'Запущена', stopped: 'Остановлена', error: 'Ошибка',
        loading: 'Загрузка…', incomplete: 'Неизвестно', runningUnverified: 'Запущена · Voice не подтверждён', stoppedUnverified: 'Остановлена · Voice не подтверждён',
        ipfwStatus: 'IPFW — передача голоса', ipfwReady: 'Общий движок и правила подтверждены', ipfwStopped: 'Общая служба остановлена, IPFW очищен',
        ipfwEmpty: 'Новая Voice-конфигурация не активирована', ipfwInterrupted: 'Незавершённое применение',
        ipfwBlocked: 'Требуется проверка правил', ipfwUnknown: 'Статус недоступен',

        sharedApplyPrepared: 'Общее применение подготовлено, но не завершено — проверьте состояние службы',
        sharedApplyActivating: 'Общее применение прервано при переключении runtime/IPFW — нужна проверка',
        sharedApplyActivated: 'Runtime/IPFW переключены; сохранение Config не подтверждено',
        sharedApplyConfigSaved: 'Config сохранён; завершение общего применения не подтверждено',
        sharedApplyRestoreFailed: 'Не удалось восстановить согласованное состояние общей службы — нужна проверка',
        sharedApplyRequiresReview: 'Общее применение требует проверки Config, службы и IPFW',
        commonConfigMismatch: 'Сохранённый Config не совпадает с активным профилем — требуется проверка',
        commonProfileUnverified: 'Профиль не подтверждён — проверьте Config и runtime',
        managedLearningPairRequired: 'Не подтверждена согласованность сохранённых настроек и службы после изменения списка — требуется проверка',
        commonRuntimePartial: 'Общий движок запущен частично: dvtws2 и монитор не согласованы — проверьте службу',
        commonRuntimeReleaseUnverified: 'Активный выпуск движка не соответствует проверенным файлам — требуется проверка',
        commonStoppedKernelObjects: 'Служба остановлена, но в ядре остались объекты IPFW — проверьте владельца правил',
        savedVoiceOn: 'Сохранено: ВКЛ', savedVoiceOff: 'Сохранено: ВЫКЛ',
        voiceActive: 'STUN-профиль, dvtws2 и IPFW подтверждены; звонок не проверен',
        voiceStopped: 'Служба остановлена; профиль сохранён',
        voiceDisabled: 'Дополнительный Voice-перехват выключен',
        voiceUnverified: 'Активность профиля не подтверждена',
        voiceEffectiveWan: 'WAN', voiceUdpPorts: 'UDP', voiceIpsetCount: 'IPSET записей',
        voiceProfileId: 'Применённый профиль', voiceRule: 'Правило IPFW',
        voicePackets: 'Пакеты', voiceBytes: 'Байты',
        enableHelp: 'Включённый STUN-профиль применяется общей кнопкой «Применить». Для «Сохранить черновик» все голосовые профили должны быть выключены. Параметры и IPSET сохраняются при выключении.',
        argsHelp: 'Один нативный UDP/STUN-профиль dvtws2. Обязательны <code>--filter-udp=*</code> ' +
            '(либо числовые порты/диапазоны), <code>--filter-l7=stun</code> и <code>--payload=stun</code>. ' +
            'Необязательны допустимый <code>--out-range</code> и только проверяемое Voice-действие ' +
            '<code>--lua-desync=fake:blob=0x01020304</code>; другие Lua-действия эта форма не принимает. ' +
            'Имя профиля, L3-фильтр и общий IPSET задаёт плагин. Не вводите <code>--new</code>, ' +
            'TCP-опции, флаги процесса или shell-команды. Проверка синтаксиса не гарантирует успешный звонок.',
        ipHelp: 'Общий со «Стратегиями» IPSET. Один IPv4/IPv6-адрес или CIDR в строке. /0 и полный охват семейства запрещены. Пустой список нельзя применять при включённой службе; нет автоматической замены на любой адрес.'
    } : {
                infoTitle: 'About Voice Profiles',
        infoText: 'Voice always inherits the WAN selected on the Strategies page; change it there. Five UDP/STUN profiles share the existing Zapret2 engine and the native Strategies/Voice Apply transaction. Apply saves settings and switches runtime/IPFW with verified rollback on failure. Save inactive draft only stores disabled profiles without restarting the service. Voice profiles activate only through shared Apply, not a separate Voice service. Non-STUN remains in Strategies.',
        parameters: 'Voice Transmission Parameters', destinations: 'Destination IP Addresses',
        service: 'Zapret2 Service', apply: 'Apply', validate: 'Validate', saveDraft: 'Save inactive draft', applied: 'Settings saved and applied to the shared Zapret2 engine', noChange: 'Settings are unchanged. The service was not restarted.', saveOnly: 'Settings saved. The service remains stopped.', applyFailed: 'Apply not confirmed — review validation and current service state', applyReview: 'Apply result is uncertain. Inspect the shared service state before retrying; reload this page.', ipfwAttachFailed: 'IPFW rejected a Zapret2 rule. Previous runtime was restored. Inspect the service and IPFW before retrying.', draftSaved: 'Draft saved to Config; runtime unchanged', draftFailed: 'Draft was not saved', draftReview: 'Draft save result is unknown. Reload the page and inspect saved settings before retrying.', checkOk: 'Syntax checked (not applied)', previewDraft: 'Preview saved Voice drafts', previewOk: 'Saved drafts checked under service lock; no changes applied', previewFailed: 'Save disabled Voice drafts before preview; check the settings', checkFailed: 'Correct highlighted fields', checkError: 'Validation unavailable',
        notice: 'Apply uses the single native transaction for enabled and disabled Voice profiles, checking Config, runtime and IPFW. Save inactive draft only persists disabled profiles without restarting the service. If shared Apply was interrupted, inspect Zapret2, Config and IPFW before retrying.',
        status: 'Status', running: 'Started', stopped: 'Stopped', error: 'Error',
        loading: 'Loading…', incomplete: 'Unknown', runningUnverified: 'Started · Voice not verified', stoppedUnverified: 'Stopped · Voice not verified',
        ipfwStatus: 'Voice IPFW', ipfwReady: 'Shared engine and IPFW verified', ipfwStopped: 'Shared service stopped; IPFW cleared',
        ipfwEmpty: 'New Voice configuration not activated', ipfwInterrupted: 'Interrupted apply',
        ipfwBlocked: 'Firewall review required', ipfwUnknown: 'Status unavailable',

        sharedApplyPrepared: 'Shared Apply prepared but not completed — inspect service state',
        sharedApplyActivating: 'Shared Apply interrupted while switching runtime/IPFW — review required',
        sharedApplyActivated: 'Runtime/IPFW activated; Config save not confirmed',
        sharedApplyConfigSaved: 'Config saved; shared Apply completion not confirmed',
        sharedApplyRestoreFailed: 'Shared service restoration failed — inspection required',
        sharedApplyRequiresReview: 'Shared Apply needs Config, service and IPFW review',
        commonConfigMismatch: 'Saved Config differs from active profile — review required',
        commonProfileUnverified: 'Profile not verified — inspect Config and runtime',
        managedLearningPairRequired: 'Consistency between saved settings and runtime after a list edit is not verified — inspection required',
        commonRuntimePartial: 'Shared engine is only partially running: dvtws2 and monitor disagree — inspect the service',
        commonRuntimeReleaseUnverified: 'Active engine release files are not verified — inspection required',
        commonStoppedKernelObjects: 'Service is stopped but IPFW kernel objects remain — inspect rule ownership',
        savedVoiceOn: 'Saved: ON', savedVoiceOff: 'Saved: OFF',
        voiceActive: 'STUN profile, dvtws2 and IPFW verified; call untested',
        voiceStopped: 'Service stopped; profile saved',
        voiceDisabled: 'Additional Voice interception disabled',
        voiceUnverified: 'Profile activation not verified',
        voiceEffectiveWan: 'WAN', voiceUdpPorts: 'UDP', voiceIpsetCount: 'IPSET entries',
        voiceProfileId: 'Applied profile', voiceRule: 'IPFW rule',
        voicePackets: 'Packets', voiceBytes: 'Bytes',
        enableHelp: 'Enabled STUN profiles use the shared Apply button. Save inactive draft requires all Voice profiles to be OFF. Disabled services retain their parameters and destinations.',
        argsHelp: 'One native dvtws2 UDP/STUN profile. Required: <code>--filter-udp=*</code> ' +
            '(or numeric ports/ranges), <code>--filter-l7=stun</code> and <code>--payload=stun</code>. ' +
            'An accepted <code>--out-range</code> is optional; the only optional Lua action accepted by ' +
            'the Voice form is <code>--lua-desync=fake:blob=0x01020304</code>. Other Lua actions are rejected. ' +
            'The plugin supplies the profile name, native L3 filter and shared IPSET. Do not enter ' +
            '<code>--new</code>, TCP options, process flags or shell commands. Syntax validation does not prove a working call.',
        ipHelp: 'Shared IPSET, available in Strategies. One IPv4/IPv6 address or CIDR per line. /0 and full-family unions are forbidden. Empty sets must not be enabled or implicitly match any destination.'
    };
    // Validation messages arrive as a fixed, trusted server-side English
    // allowlist. Translate their meaning without replacing native form/help DOM
    // or touching the user's configuration. Unknown error text stays intact.
    function localizeVoiceErrors(errors) {
        if (!ru || !errors || typeof errors !== 'object') return errors || {};
        var fixed = {
            'IPv4/CIDR list is too large': 'Список IPv4/CIDR слишком большой',
            'Too many destination addresses': 'Слишком много адресов назначения',
            'UDP ports must be numeric intervals or *': 'Порты UDP должны быть числами, диапазонами или *',
            'Invalid UDP port selector': 'Некорректный выбор UDP-портов',
            'UDP port is outside 1–65535': 'UDP-порт вне диапазона 1–65535',
            'Only the native fake Lua action is currently supported': 'Пока поддерживается только нативное Lua-действие fake',
            'Fake blob must be whole bytes of 0xHEX': 'Поддельные данные должны состоять из целых байтов 0xHEX',
            'Fake repeats must be 1–10': 'Количество повторов fake — от 1 до 10',
            'Fake TTL must be 1–255': 'TTL fake — от 1 до 255',
            'UDP fake fragment offset must be a multiple of 8': 'Смещение UDP-фрагмента fake должно быть кратно 8',
            'Invalid fake option flag': 'Некорректный флаг параметра fake',
            'Unverified native fake option': 'Неподтверждённый нативный параметр fake',
            'Missing fake blob or invalid fragmentation combination': 'Нет данных fake или недопустимое сочетание фрагментации',
            'STUN parameters are too long': 'Параметры STUN слишком длинные',
            'Only single-token native ASCII arguments are permitted': 'Допускаются только одиночные нативные аргументы ASCII',
            'Only native STUN filtering is allowed': 'Допускается только нативная фильтрация STUN',
            'Unsupported UDP out-range selector': 'Неподдерживаемое значение UDP out-range',
            'Unexpected Voice form fields': 'В запросе есть посторонние поля',
            'Voice settings and IPSET fields are required': 'Требуются настройки голоса и поля IPSET',
            'Invalid Voice WAN selection': 'Некорректный выбор голосового WAN',
            'Please enter IPv4/IPv6 addresses or CIDR networks; full-family coverage is forbidden.':
                'Укажите IPv4/IPv6-адреса или сети CIDR. Охват всего семейства запрещён.',
            'Enter IPv4/IPv6 address or CIDR per line; /0 and full-family unions are forbidden.':
                'Укажите по одному IPv4/IPv6-адресу или CIDR в строке. /0 и охват всего семейства запрещены.',
            'Native IPSET preflight refused invalid addresses or networks':
                'IPSET содержит некорректные адреса или сети.',
            'Native IPSET preflight unavailable': 'Невозможно проверить IPSET: проверка недоступна.',
            'IPFW rejected a Zapret2 rule; previous runtime was restored. Inspect IPFW and service state before retrying.': 'IPFW отклонил правило Zapret2. Предыдущее состояние восстановлено. Проверьте службу и IPFW перед новой попыткой.',
            'Invalid native overlap evidence': 'Невозможно проверить пересечения IPSET.',
            'Service checkbox and parameters are required': 'Требуются переключатель службы и параметры',
            'IPSET must be a text list': 'IPSET должен быть текстовым списком',
            'Enabled Voice service requires destination IPs': 'Для включённой службы нужны IP-адреса назначения',
            'Voice validation failed': 'Проверка параметров голоса завершилась ошибкой',
            'Voice draft could not be saved': 'Не удалось сохранить черновик передачи голоса',
            'Zapret lifecycle is busy; retry after diagnostics finish': 'Служба занята лабораторией — дождитесь завершения диагностики',
            'Zapret lifecycle became busy before applying': 'Служба занята — применение отменено до сохранения',
            'Settings saved, but Zapret reconfigure failed; inspect current runtime before retrying': 'Настройки сохранены, но перезапуск Zapret2 завершился ошибкой; проверьте фактическое состояние службы',
            'Save inactive draft requires all Voice services OFF; use Apply to change active profiles': 'Черновик можно сохранить только при всех выключенных профилях Voice. Для изменения активных профилей используйте «Применить»',
            'Select a WAN interface': 'Укажите WAN интерфейс',
            'Selected WAN interface is not assigned or unavailable': 'Указанный WAN интерфейс не назначен или недоступен',
            'Strategies WAN must be configured before Voice': 'Сначала настройте WAN на странице «Стратегии».',
            'Independent Voice WAN cannot be isolated by the shared engine yet; select the Strategies WAN': 'Отдельный WAN для голоса пока нельзя изолировать в общем движке. Выберите WAN из страницы «Стратегии».',
            'Missing Voice form': 'Не получена форма передачи голоса',
            'Voice configuration baseline is missing. Reload the Voice page.': 'Нет исходной версии настроек. Обновите страницу передачи голоса.',
            'Voice or shared Strategies settings changed in another tab. Reload the Voice page.': 'Параметры передачи голоса или общие настройки стратегий были изменены в другой вкладке. Обновите страницу.',
            'POST request required': 'Требуется запрос POST',
            'Enable Zapret2 before preparing saved Voice drafts': 'Включите Zapret2 перед проверкой сохранённых голосовых профилей',
            'Existing native Voice ON cannot be prepared from inactive drafts': 'Активированный профиль нельзя проверить как выключенный черновик',
            'Invalid saved Voice selection': 'Некорректный выбор голосового профиля',
            'Select at least one Voice service to preview': 'Выберите хотя бы один голосовой профиль для проверки',
            'Save inactive Voice parameters and IPSET changes before native preview': 'Сначала сохраните параметры голоса и IPSET с выключенными профилями',
            'Saved native Voice preview unavailable': 'Предпросмотр сохранённых голосовых профилей недоступен',
            'Saved Voice drafts or Config generation changed; reload and retry': 'Черновики или конфигурация изменились; обновите страницу и повторите проверку',
            'Shared model candidate is not normalized': 'Не удалось обработать сохранённые настройки. Обновите страницу.',
            'Ambiguous shared model option': 'Неоднозначный выбор в сохранённых настройках',
            'Invalid shared model option': 'Некорректное значение сохранённых настроек',
            'Voice validation failed': 'Не удалось проверить настройки голоса до применения',
            'Voice configuration baseline is missing; reload this page': 'Нет исходной версии настроек. Обновите страницу',
            'Voice preflight rejected before native Apply (guard)': 'Проверка готовности службы недоступна. Применение не запускалось',
            'Voice preflight rejected before native Apply (model)': 'Не удалось подготовить сохранённые настройки. Применение не запускалось',
            'Voice preflight rejected before native Apply (candidate-xml)': 'Не удалось построить предварительную конфигурацию. Применение не запускалось',
            'Voice preflight rejected before native Apply (envelope)': 'Не удалось подготовить безопасный запрос. Применение не запускалось',
            'Voice validation preflight rejected (model)': 'Не удалось проверить структуру настроек без применения. Действия не выполнялись',
            'Voice validation preflight rejected (candidate-xml)': 'Не удалось построить предварительную конфигурацию XML. Действия не выполнялись'
        };
        var dynamic = [
            [/^Native Voice preflight rejected before runtime \((root-gate|bootstrap|model|decode|candidate|candidate-plan|candidate-validation|candidate-xml|candidate-size|workspace|render|runtime-build|seal|bundle-verify|config-preflight|runtime-preflight)\)$/, 'Подготовка Voice остановлена до переключения службы (стадия: $1). Настройки не применены'],
            [/^Invalid IPv4\/CIDR at line ([0-9]+)$/, 'Некорректный IPv4/CIDR в строке $1'],
            [/^Invalid IPSET [A-Za-z ()]{1,80} at line ([1-9][0-9]{0,6})$/, 'Некорректный IPSET (строка $1)'],
            [/^Invalid IPSET [A-Za-z ()]{1,80}$/, 'Некорректный IPSET.'],
            [/^CIDR contains host bits at line ([0-9]+)$/, 'В CIDR заданы биты хоста в строке $1'],
            [/^Duplicate fake option: ([A-Za-z0-9_]+)$/, 'Повторяется параметр fake: $1'],
            [/^Repeated (--[a-z0-9-]+) at line ([0-9]+)$/, 'Повторяется $1 в строке $2'],
            [/^Forbidden or unverified dvtws2 parameter at line ([0-9]+)$/, 'Запрещённый или неподтверждённый параметр dvtws2 в строке $1'],
            [/^Required native STUN option missing: (--[a-z0-9-]+)$/, 'Отсутствует обязательный параметр STUN: $1'],
            [/^UDP ports and destinations overlap with (telegram|discord|x|sip|custom)$/, 'UDP-порты и адреса пересекаются с профилем $1']
        ];
        var result = {};
        Object.keys(errors).forEach(function (key) {
            var message = errors[key];
            if (typeof message !== 'string') { result[key] = message; return; }
            if (Object.prototype.hasOwnProperty.call(fixed, message)) {
                result[key] = fixed[message];
                return;
            }
            // Unknown internal errors are not safe Russian user-facing help.
            result[key] = 'Ошибка проверки настроек. Обновите страницу или проверьте журнал Zapret2.';
            for (var i = 0; i < dynamic.length; i++) {
                if (dynamic[i][0].test(message)) {
                    result[key] = message.replace(dynamic[i][0], dynamic[i][1]);
                    break;
                }
            }
        });
        return result;
    }

    // Global errors must stay visible without a WAN form control.
    function formFailure(reason, errors) {
        var translated = localizeVoiceErrors(errors || {});
        var first = Object.keys(translated).map(function (key) { return translated[key]; })
            .filter(function (value) { return typeof value === 'string' && value.length > 0; })[0];
        return first ? reason + ': ' + first : reason;
    }
    var names = {telegram:'Telegram', discord:'Discord', x:'X (Twitter)', sip:'SIP (VoIP)', custom:'Custom'};
    // The native form XML documents a distinct managed <IPSET:name>
    // selector for every service. Render this exact selector in both locales
    // after native form help is translated; never interpolate user input.
    function sharedVoiceIPSETHelp(fieldId) {
        var match = /^zapret\.hostlist\.(telegram|discord|x|sip|custom)ips$/.exec(fieldId);
        if (!match) return null;
        return text.ipHelp + (ru
            ? ' В Traffic Strategy используйте '
            : ' Use this target in Traffic Strategy as ') +
            '<code>&lt;IPSET:' + match[1] + '&gt;</code>.';
    }
    function localizeForm() {
        var form = $('#frm_VoiceSettings');
        // OPNsense 26.7 renders section titles in <thead><b> and field
        // captions in div.control-label > b. Identify each section via an
        // existing model field, not via its original English caption.
        function setSectionTitle(fieldId, translated) {
            var field = document.getElementById(fieldId);
            if (!field) return;
            $(field).closest('table').children('thead').find('th b').first().text(translated);
        }
        setSectionTitle('zapret.voice.telegram.enabled', text.parameters);
        setSectionTitle('zapret.hostlist.telegramips', text.destinations);
        // Native form_input_tr renders the info field as <span id=...>.
        // The XML <text> is not emitted into the HTML by that template.
        form.find('#control_label_zapretVoiceInfoSource > b').text(text.infoTitle);
        var info = form.find('#zapretVoiceInfoSource');
        if (info.length) info.text(text.infoText);
        // The native info row is not a built-in help-block. Hide its
        // whole caption+description when the actual Voice Help icon is OFF.
        function updateVoiceInfoHelpVisibility() {
            if (!info.length) return;
            info.addClass('zapret-context-help').closest('tr')
                .addClass('zapret-context-help-row')
                .toggle($('#show_all_help_frm_VoiceSettings').hasClass('fa-toggle-on'));
        }
        var helpIcon = document.getElementById('show_all_help_frm_VoiceSettings');
        if (helpIcon && window.MutationObserver &&
            !form.data('zapretVoiceHelpObserverBound')) {
            new MutationObserver(updateVoiceInfoHelpVisibility).observe(
                helpIcon, {attributes: true, attributeFilter: ['class']}
            );
            form.data('zapretVoiceHelpObserverBound', true);
        }
        updateVoiceInfoHelpVisibility();
        // Field IDs and native caption <b> are stable. Retain the help icon,
        // input control and its value while translating its caption and aria-label.
        function setFieldLabel(id, translated) {
            var input = document.getElementById(id) ||
                document.getElementById(id.replace(/\./g, '_'));
            if (!input) return;
            var label = $(input).closest('tr').find('div.control-label > b').first();
            if (!label.length) return;
            label.text(translated);
            // aria-label comes from the original native XML caption.
            $(input).attr('aria-label', translated);
        }
        if (ru) {
            Object.keys(names).forEach(function (key) {
                var display = key === 'custom' ? 'Пользовательский' : names[key];
                setFieldLabel('zapret.voice.' + key + '.enabled', display);
                setFieldLabel('zapret.voice.' + key + '.args', display + ' — параметры');
                setFieldLabel('zapret.hostlist.' + key + 'ips', 'IPSET ' + display);
            });
        }
        form.find('tr').each(function () {
            var row = $(this);
            var field = row.find('input,textarea,select').first();
            var id = (field.attr('id') || '').replace(/_/g, '.');
            var localizedHelp = null;
            if (/^zapret\.voice\.[^.]+\.enabled$/.test(id)) localizedHelp = text.enableHelp;
            else if (/^zapret\.voice\.[^.]+\.args$/.test(id)) localizedHelp = text.argsHelp;
            else localizedHelp = sharedVoiceIPSETHelp(id);
            if (localizedHelp === null) return;
            // OPNsense form_input_tr (26.7) reads help from its native hidden
            // div[data-for="help_for_<field>"] small, NOT .help-block.
            // Update the actual source used by icons and the full-help switch.
            row.find('div[data-for^="help_for_"] small').html(localizedHelp);
            var visible = row.find('.help-block').first();
            if (visible.length && visible.text().trim()) {
                visible.html(localizedHelp);
            }
        });
    }
    $('#voiceServiceTitle').text(text.service);
    $('#voiceStatusLabel').text(text.status + ':');
    // This value comes from the same locked config.xml snapshot as the form
    // itself. Keep Validate disabled until that paired read succeeds.
    var voiceSnapshot = $('<input/>', {
        type: 'hidden', id: 'zapret.sync.snapshot'
    });
    $('#frm_VoiceSettings').append(voiceSnapshot);
    var voiceListBaseline = null;
    $('#voiceValidate').text(text.validate).prop('disabled', true);
    $('#voicePreviewDraft').text(text.previewDraft).prop('disabled', true);
    $('#voiceSaveDraft').text(text.saveDraft).prop('disabled', true);
    $('#voiceApply').text(text.apply).prop('disabled', true);
    // One HTTP transport for the four Voice form actions. The existing
    // complete form validator and Config snapshot remain authoritative.
    function voiceMultipart(action) {
        var form = getFormData('frm_VoiceSettings');
        if (form.zapret) delete form.zapret.sync;
        var multipart = new FormData();
        const listUploads = [], unchangedLists = [], sentLists = {};
        if (form.zapret && form.zapret.hostlist) {
            ['telegramips', 'discordips', 'xips', 'sipips', 'customips'].forEach(function(field) {
                const value = form.zapret.hostlist[field];
                if (typeof value !== 'string') return;
                sentLists[field] = value;
                if (voiceListBaseline && voiceListBaseline.snapshot === voiceSnapshot.val() &&
                    voiceListBaseline.lists[field] === value) {
                    unchangedLists.push(field);
                    delete form.zapret.hostlist[field];
                    return;
                }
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
        const manifest = {
            schema_version: 1,
            kind: 'tz6v5-voice-form-manifest',
            action: action,
            snapshot: voiceSnapshot.val() || ''
        };
        if (unchangedLists.length) manifest.unchanged_lists = unchangedLists;
        multipart.append('voice_form_manifest', JSON.stringify(manifest));
        // Local-only submitted values; never append them as another part.
        multipart.sentLists = sentLists;
        return multipart;
    }
    $('#voiceValidate').on('click', function () {
        var button = $(this);
        if (button.prop('disabled')) return;
        button.prop('disabled', true);
        $('#voiceValidationStatus').text(text.loading);
        $.ajax({
            type: 'POST',
            url: '/api/zapret/voice/validate',
            data: voiceMultipart('validate'),
            processData: false,
            contentType: false,
            dataType: 'json',
            timeout: 30000
        }).done(function (reply) {
            handleFormValidation('frm_VoiceSettings', localizeVoiceErrors((reply && reply.validations) || {}));
            if (reply && reply.result === 'validated') {
                $('#voiceValidationStatus').text(text.checkOk);
            } else {
                $('#voiceValidationStatus').text(formFailure(text.checkFailed, reply && reply.validations));
            }
        }).fail(function () {
            $('#voiceValidationStatus').text(text.checkError);
        }).always(function () {
            button.prop('disabled', false);
        });
    });
    // This is an actual read-only native preflight behind the existing
    // Zapret lifecycle FD9 and original Config flock. It NEVER invokes the
    // stateful PREPARED producer or changes Config, dvtws2 or IPFW.
    $('#voicePreviewDraft').on('click', function () {
        var button = $(this);
        if (button.prop('disabled')) return;
        button.prop('disabled', true);
        $('#voiceValidationStatus').text(text.loading);
        $.ajax({
            type: 'POST',
            url: '/api/zapret/voice/previewDraft',
            data: voiceMultipart('previewDraft'),
            processData: false,
            contentType: false,
            dataType: 'json',
            timeout: 45000
        }).done(function (reply) {
            handleFormValidation('frm_VoiceSettings', localizeVoiceErrors(
                (reply && reply.validations) || {}
            ));
            if (reply && reply.result === 'previewed' &&
                reply.saved === false && reply.prepared === false &&
                reply.applied === false && Number.isInteger(reply.selected_profiles) &&
                reply.selected_profiles >= 1 && reply.selected_profiles <= 5 &&
                typeof reply.candidate_xml_sha256 === 'string' &&
                /^[a-f0-9]{64}$/.test(reply.candidate_xml_sha256)) {
                $('#voiceValidationStatus').text(text.previewOk);
            } else {
                $('#voiceValidationStatus').text(formFailure(text.previewFailed, reply && reply.validations));
            }
        }).fail(function () {
            $('#voiceValidationStatus').text(text.previewFailed);
        }).always(function () {
            button.prop('disabled', !/^[a-f0-9]{64}$/.test(voiceSnapshot.val() || ''));
        });
    });
    $('#voiceSaveDraft').on('click', function () {
        var button = $(this);
        if (button.prop('disabled') || voiceMutationPending ||
            voiceApplyNeedsReview) return;
        // Both Config writers must be exclusive, even after uncertain Apply.
        voiceMutationPending = true;
        reconcileVoiceServiceStatus();
        $('#voiceValidationStatus').text(text.loading);
        const submitted = voiceMultipart('saveDraft');
        $.ajax({
            type: 'POST',
            url: '/api/zapret/voice/saveDraft',
            data: submitted,
            processData: false,
            contentType: false,
            dataType: 'json',
            timeout: 30000
        }).done(function (reply) {
            handleFormValidation('frm_VoiceSettings', localizeVoiceErrors((reply && reply.validations) || {}));
            if (reply && reply.result === 'saved' && reply.applied === false &&
                typeof reply.snapshot === 'string' && /^[a-f0-9]{64}$/.test(reply.snapshot)) {
                // Keep the same browser tab editable after a successful write.
                // On a conflict, do not advance the token or erase user edits.
                voiceSnapshot.val(reply.snapshot);
                voiceListBaseline = {snapshot: reply.snapshot, lists: submitted.sentLists};
                $('#voiceValidationStatus').text(text.draftSaved);
            } else if (reply && reply.result === 'failed' &&
                reply.requires_review !== true && reply.validations &&
                typeof reply.validations === 'object' &&
                !Array.isArray(reply.validations) &&
                Object.keys(reply.validations).length > 0) {
                // Explicit pre-write validation rejection is safe to edit.
                $('#voiceValidationStatus').text(formFailure(text.draftFailed, reply && reply.validations));
            } else {
                // A malformed/ambiguous response may follow a Config write.
                voiceApplyNeedsReview = true;
                $('#voiceValidationStatus').text(text.draftReview);
            }
        }).fail(function () {
            // A browser timeout does not prove that Config::save failed.
            voiceApplyNeedsReview = true;
            $('#voiceValidationStatus').text(text.draftReview);
        }).always(function () {
            voiceMutationPending = false;
            reconcileVoiceServiceStatus();
        });
    });
    // A timeout or an explicit requires_review can mean the root worker is
    // still mutating or retained crash evidence. Do not offer blind retries.
    var voiceApplyNeedsReview = false;
    var voiceMutationPending = false;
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
        if (d.schema !== 1 || d.action !== (page === 'voice' ? 'voice-apply' : 'apply') ||
            d.stage !== row[0] || d.exit_status !== 70 || d.runtime_before !== 'UNKNOWN' ||
            d.runtime_after !== 'UNKNOWN' || d.active_generation !== null || d.verification !== 'uncertain' ||
            typeof d.operation_id !== 'string' || d.operation_id.length !== 32 || !/^[a-f0-9]{32}$/.test(d.operation_id) ||
            typeof d.log_ref !== 'string' || d.log_ref.length !== 127 ||
            !d.log_ref.startsWith('original-shared-apply-journal:' + d.operation_id + ':') ||
            !/^[a-f0-9]{64}$/.test(d.log_ref.split(':')[2] || '') ||
            (d.stderr_excerpt !== null && !(row[0] === 'D16' ? engine : ipfw).includes(d.stderr_excerpt))) return null;
        return row[russian ? 1 : 2] + ' ' + (russian ? 'Применение не подтверждено. Проверьте состояние службы перед повторной попыткой. Диагностика: ' :
            'Apply not confirmed. Inspect service state before retrying. Diagnostic: ') + d.stage + ' / ' + d.code +
            (russian ? '; код возврата команды: 70; операция: ' : '; command rc: 70; operation: ') + d.operation_id +
            (d.stderr_excerpt === null ? '' : '; stderr: ' + d.stderr_excerpt) +
            (russian ? '; ссылка на запись: ' : '; log reference: ') + d.log_ref;
    }

    $('#voiceApply').on('click', function () {
        var button = $(this);
        if (button.prop('disabled') || voiceMutationPending ||
            voiceApplyNeedsReview) return;
        voiceMutationPending = true;
        voiceInspectionState = null;
        reconcileVoiceServiceStatus();
        $('#voiceValidationStatus').text(text.loading);
        const submitted = voiceMultipart('apply');
        $.ajax({
            type: 'POST',
            url: '/api/zapret/voice/apply',
            data: submitted,
            processData: false,
            contentType: false,
            dataType: 'json',
            // configdpRun permits 600s; a shorter browser deadline must
            // never invite a second Apply while the original still runs.
            timeout: 630000
        }).done(function (reply) {
            handleFormValidation('frm_VoiceSettings', localizeVoiceErrors((reply && reply.validations) || {}));
            if (reply && reply.saved === true && typeof reply.snapshot === 'string' &&
                /^[a-f0-9]{64}$/.test(reply.snapshot)) {
                // The failed backend apply may already have saved Config.
                // Refresh the concurrency token without pretending Apply succeeded.
                voiceSnapshot.val(reply.snapshot);
            }
            if (reply && reply.result === 'saved' && reply.applied === true &&
                typeof reply.snapshot === 'string' && /^[a-f0-9]{64}$/.test(reply.snapshot)) {
                voiceSnapshot.val(reply.snapshot);
                voiceListBaseline = {snapshot: reply.snapshot, lists: submitted.sentLists};
                $('#voiceValidationStatus').text(reply.apply_decision === 'NO_CHANGE'
                    ? text.noChange : reply.apply_decision === 'SAVE_ONLY' ? text.saveOnly : text.applied);
            } else if (reply && reply.requires_review === true) {
                voiceApplyNeedsReview = true;
                $('#voiceValidationStatus').text(localizeApplyFailure(reply, 'voice', isRussian) ||
                    (!Object.prototype.hasOwnProperty.call(reply, 'lifecycle_result') &&
                        reply.reason === 'ipfw-attach-failed' ? text.ipfwAttachFailed : text.applyReview));
            } else {
                $('#voiceValidationStatus').text(formFailure(text.applyFailed, reply && reply.validations));
            }
        }).fail(function () {
            voiceApplyNeedsReview = true;
            $('#voiceValidationStatus').text(text.applyReview);
        }).always(function () {
            // The root worker may have saved Config or committed IPFW even
            // when the browser reports an error. Do not unlock mutation
            // controls until BOTH independent live observations have settled.
            refreshVoiceHealthSettled().always(function () {
                voiceMutationPending = false;
                // An applied-id is durable, but the GUI may claim success
                // only after fresh generic + native status agree as well.
                var resultText = $('#voiceValidationStatus').text();
                if (!voiceApplyNeedsReview &&
                    [text.applied, text.noChange, text.saveOnly].indexOf(resultText) !== -1 &&
                    (!voiceRuntimeAligned() ||
                     (resultText === text.saveOnly && runtimeState !== 'stopped') ||
                     (resultText === text.noChange && runtimeState !== 'started'))) {
                    voiceApplyNeedsReview = true;
                    $('#voiceValidationStatus').text(text.applyReview);
                }
                reconcileVoiceServiceStatus();
            });
        });
    });
    $('#voiceImplementationNotice').text(text.notice);
    $('#voiceIPFWLabel').text(text.ipfwStatus + ':');
    localizeForm();
    mapDataToFormUI({'frm_VoiceSettings':'/api/zapret/voice/load'}).done(function (loaded) {
        var record = loaded && loaded['frm_VoiceSettings'];
        if (record && typeof record.snapshot === 'string' &&
            /^[a-f0-9]{64}$/.test(record.snapshot)) {
            voiceSnapshot.val(record.snapshot);
            const loadedForm = getFormData('frm_VoiceSettings');
            voiceListBaseline = {snapshot: record.snapshot,
                lists: Object.assign({}, (loadedForm.zapret || {}).hostlist || {})};
            $('#voiceValidate').prop('disabled', false);
            $('#voicePreviewDraft').prop('disabled', false);
            reconcileVoiceMutationControls();
        } else {
            $('#voiceValidationStatus').text(text.checkError);
        }
        formatTokenizersUI();
        $('.selectpicker').selectpicker('refresh');
        localizeForm();
        refreshVoiceIPFW();
    });
    var runtimeState = 'error', runtimeInstalled = false;
    var voiceInspectionState = null;
    var voiceRuntimeEpoch = 0, voiceInspectionEpoch = 0;
    function voiceRuntimeAligned() {
        // setup_status is a general service indicator, not proof of native
        // Voice engine/IPFW. Both witnesses must describe one same state.
        return runtimeInstalled && (
            (runtimeState === 'started' && voiceInspectionState === 'ready') ||
            (runtimeState === 'stopped' && voiceInspectionState === 'stopped')
        );
    }
    function reconcileVoiceMutationControls() {
        // No Config write while another write/service operation is pending,
        // or when shared Apply has returned an indeterminate result.
        var fresh = /^[a-f0-9]{64}$/.test(voiceSnapshot.val() || '');
        $('#voiceSaveDraft,#voiceApply').prop('disabled',
            !fresh || voiceMutationPending || voiceApplyNeedsReview);
    }
    function reconcileVoiceServiceStatus() {
        var aligned = voiceRuntimeAligned() && !voiceMutationPending &&
            !voiceApplyNeedsReview;
        var serviceRunning = runtimeInstalled && runtimeState === 'started';
        var serviceStopped = runtimeInstalled && runtimeState === 'stopped';
        var started = aligned && serviceRunning;
        var stopped = aligned && serviceStopped;
        // Keep separate facts separate: setup_status is the GENERAL Zapret2
        // service; voice_inspect attests the optional native Voice/IPFW owner.
        // An uninitialized Voice owner MUST NOT overwrite a known 'started'
        // general service with 'Unknown', or make it appear Voice is active.
        $('#voiceServiceState')
            .removeClass('label-success label-warning label-default label-danger')
            .addClass(started ? 'label-success' : serviceRunning ? 'label-warning' :
                      serviceStopped ? 'label-default' : 'label-danger')
            .text(started ? text.running : stopped ? text.stopped :
                  serviceRunning ? text.runningUnverified :
                  serviceStopped ? text.stoppedUnverified :
                  runtimeState === 'error' ? text.error : text.incomplete);
        reconcileVoiceMutationControls();
    }
    function refreshRuntime() {
        var epoch = ++voiceRuntimeEpoch;
        // Invalidate the old "started" display while the new request runs.
        runtimeState = 'error';
        reconcileVoiceServiceStatus();
        return $.ajax({type:'POST', url:'/api/zapret/service/runtime', dataType:'json', timeout:30000})
            .done(function (reply) {
                if (epoch !== voiceRuntimeEpoch) return;
                runtimeInstalled = !!(reply && reply.installed);
                runtimeState = runtimeInstalled ? reply.service : 'error';
                $('#voiceRuntimeVersion').text((reply && reply.version) || '—');
                reconcileVoiceServiceStatus();
            }).fail(function () {
                if (epoch !== voiceRuntimeEpoch) return;
                runtimeInstalled = false;
                runtimeState = 'error';
                $('#voiceRuntimeVersion').text('—');
                reconcileVoiceServiceStatus();
            });
    }
    // Keep attested runtime information always below the checkbox in its
    // INPUT cell (never in OPNsense's third-column help-block). Toggling
    // native help must not move this read-only observation. All five form
    // inputs, help toggles and original IDs remain untouched.
    function showVoiceProfileObservations(reply) {
        ['telegram', 'discord', 'x', 'sip', 'custom'].forEach(function (name) {
            var id = 'zapret.voice.' + name + '.enabled';
            var input = document.getElementById(id) || document.getElementById(id.replace(/\./g, '_'));
            if (!input) return;
            var cell = $(input).closest('td');
            if (!cell.length) return;
            cell.closest('tr').addClass('voice-profile-checkbox-row');
            var observed = cell.children('.voice-profile-observation');
            if (!observed.length) {
                observed = $('<span class="voice-profile-observation"></span>').insertAfter(input);
            }
            var profile = reply && reply.profiles && reply.profiles[name];
            if (!profile || typeof profile.saved_enabled !== 'boolean' ||
                !['active', 'stopped', 'disabled'].includes(profile.runtime)) {
                observed.text(' · ' + text.voiceUnverified);
                return;
            }
            var saved = profile.saved_enabled ? text.savedVoiceOn : text.savedVoiceOff;
            var state = profile.runtime === 'active' ? text.voiceActive :
                        profile.runtime === 'stopped' ? text.voiceStopped :
                        text.voiceDisabled;
            var details = '';
            if (profile.saved_enabled && (profile.runtime === 'active' || profile.runtime === 'stopped') &&
                profile.profile_id === 'voice-' + name &&
                /^[a-f0-9]{12}$/.test(profile.profile_revision || '') &&
                typeof profile.wan === 'string' &&
                /^[A-Za-z][A-Za-z0-9_.:-]{0,63}$/.test(profile.wan) &&
                typeof profile.udp_ports === 'string' &&
                /^[0-9,-]{1,1024}$/.test(profile.udp_ports) &&
                Number.isInteger(profile.ipset_entries) &&
                profile.ipset_entries >= 1 && profile.ipset_entries <= 4096) {
                // These are confirmed release/IPFW scopes, not traffic
                // measurements. Use text(), never inject native data as HTML.
                details = ' · ' + text.voiceEffectiveWan + ': ' + profile.wan +
                    ' · ' + text.voiceUdpPorts + ': ' + profile.udp_ports +
                    ' · ' + text.voiceIpsetCount + ': ' + profile.ipset_entries +
                    ' · ' + text.voiceProfileId + ': ' +
                    profile.profile_id + '@' + profile.profile_revision;
                // The rule belongs to the already-attested native common
                // manifest; packet counters are observational, not proof of
                // bidirectional media or a successful call.
                if (profile.runtime === 'active' &&
                    Number.isInteger(profile.rule) &&
                    profile.rule >= 1 && profile.rule <= 65534) {
                    details += ' · ' + text.voiceRule + ': ' + profile.rule;
                    if (Number.isSafeInteger(profile.rule_packets) &&
                        profile.rule_packets >= 0) {
                        details += ' · ' + text.voicePackets + ': ' + profile.rule_packets;
                    }
                    if (Number.isSafeInteger(profile.rule_bytes) &&
                        profile.rule_bytes >= 0) {
                        details += ' · ' + text.voiceBytes + ': ' + profile.rule_bytes;
                    }
                }
            }
            observed.text(' · ' + saved + ' — ' + state + details);
        });
    }
    // A terminal native status is actionable only with the five exact
    // saved/installed profiles, not merely an object with five keys. Keep
    // malformed or contradictory observations from turning IPFW green or
    // authorizing a second Start/Stop while Config/runtime may disagree.
    function voiceProfilesVerified(reply) {
        var names = ['telegram', 'discord', 'x', 'sip', 'custom'];
        var profiles = reply && reply.profiles;
        if (!reply || !['ready', 'stopped'].includes(reply.state) ||
            !profiles || typeof profiles !== 'object' ||
            Array.isArray(profiles) || Object.keys(profiles).length !== names.length) {
            return false;
        }
        var requiredRuntime = reply.state === 'ready' ? 'active' : 'stopped';
        return names.every(function (name) {
            if (!Object.prototype.hasOwnProperty.call(profiles, name)) return false;
            var profile = profiles[name];
            if (!profile || typeof profile !== 'object' || Array.isArray(profile) ||
                typeof profile.saved_enabled !== 'boolean' ||
                profile.media_verified !== false || profile.call_verified !== false) {
                return false;
            }
            if (!profile.saved_enabled) return profile.runtime === 'disabled';
            return profile.runtime === requiredRuntime &&
                profile.profile_id === 'voice-' + name &&
                /^[a-f0-9]{12}$/.test(profile.profile_revision || '') &&
                typeof profile.wan === 'string' &&
                /^[A-Za-z][A-Za-z0-9_.:-]{0,63}$/.test(profile.wan) &&
                typeof profile.udp_ports === 'string' &&
                /^[0-9,-]{1,1024}$/.test(profile.udp_ports) &&
                Number.isInteger(profile.ipset_entries) &&
                profile.ipset_entries >= 1 && profile.ipset_entries <= 4096 &&
                (reply.state === 'stopped' ||
                    (Number.isInteger(profile.rule) &&
                     profile.rule >= 1 && profile.rule <= 65534));
        });
    }
    // Only the known native inspect conditions are translated. These details
    // are read-only explanations, never authority to unlock Start/Stop/Apply.
    // An unknown or forged condition is deliberately not shown as raw text.
    function localizeVoiceInspectionDetail(state, condition, unverified) {
        if (unverified || state === 'unverified-profiles') {
            return text.commonProfileUnverified;
        }
        if (state === 'foreign-or-modified-rules') {
            return condition === 'common-stopped-with-kernel-objects'
                ? text.commonStoppedKernelObjects : '';
        }
        if (state === 'inspection-error' && condition === 'managed-learning-owner-pair-required') {
            return text.managedLearningPairRequired;
        }
        if (state !== 'interrupted') {
            return '';
        }
        var details = {
            'shared-apply-prepared': text.sharedApplyPrepared,
            'shared-apply-activating': text.sharedApplyActivating,
            'shared-apply-activated': text.sharedApplyActivated,
            'shared-apply-config-saved': text.sharedApplyConfigSaved,
            'shared-apply-restore-failed': text.sharedApplyRestoreFailed,
            'shared-apply-requires-review': text.sharedApplyRequiresReview,
            'common-config-mismatch': text.commonConfigMismatch,
            'common-profile-unverified': text.commonProfileUnverified,
            'common-runtime-partial': text.commonRuntimePartial,
            'common-runtime-unverified-release': text.commonRuntimeReleaseUnverified
        };
        return typeof condition === 'string' &&
            Object.prototype.hasOwnProperty.call(details, condition)
                ? details[condition] : '';
    }
    function refreshVoiceIPFW() {
        var epoch = ++voiceInspectionEpoch;
        voiceInspectionState = null;
        reconcileVoiceServiceStatus();
        return $.ajax({type:'POST',url:'/api/zapret/voice/inspect',dataType:'json',timeout:30000})
            .done(function (reply) {
                if (epoch !== voiceInspectionEpoch) return;
                var reportedState = reply && reply.state;
                var unverified = ['ready', 'stopped'].includes(reportedState) &&
                    !voiceProfilesVerified(reply);
                var state = unverified ? 'unverified-profiles' : reportedState;
                var label = state === 'ready' ? text.ipfwReady :
                            state === 'stopped' ? text.ipfwStopped :
                            state === 'uninitialized' ? text.ipfwEmpty :
                            state === 'interrupted' ? text.ipfwInterrupted :
                            state === 'inspection-error' ? text.ipfwUnknown :
                            text.ipfwBlocked;
                $('#voiceIPFWDetail').text(localizeVoiceInspectionDetail(
                    state, reply && reply.condition, unverified
                ));
                showVoiceProfileObservations(unverified ? null : reply);
                // A ready/stopped code without all five matching attested
                // profiles (stale or partial common owner) is not actionable.
                voiceInspectionState = ['ready', 'stopped'].includes(state) ? state : null;
                reconcileVoiceServiceStatus();
                $('#voiceIPFWState')
                    .removeClass('label-success label-default label-danger')
                    .addClass(state === 'ready' ? 'label-success' :
                              (state === 'uninitialized' || state === 'stopped')
                                  ? 'label-default' : 'label-danger')
                    .text(label);
            }).fail(function () {
                if (epoch !== voiceInspectionEpoch) return;
                voiceInspectionState = null;
                showVoiceProfileObservations(null);
                reconcileVoiceServiceStatus();
                $('#voiceIPFWState').removeClass('label-success label-default')
                    .addClass('label-danger').text(text.ipfwUnknown);
                $('#voiceIPFWDetail').text('');
            });
    }
    function refreshVoiceHealthSettled() {
        // jQuery.when rejects early if one query fails. Normalize failure
        // into a completed observation so neither mutation control unlocks
        // until BOTH independent requests have actually settled.
        var settle = function (request) {
            return request.then(function () { return true; },
                                function () { return false; });
        };
        return $.when(settle(refreshRuntime()), settle(refreshVoiceIPFW()));
    }
    $('#voiceServiceHeader').on('click', function () {
        $('#voiceServiceBody').toggle();
        $('#voiceServiceCollapseIcon').toggleClass('fa-angle-down fa-angle-right');
    });
    refreshRuntime();
    refreshVoiceIPFW();
    updateServiceControlUI('zapret');
});
</script>

<style>
    /* Keep all switchable plugin guidance at the native Voice parameter
       help size, independently of page and the standard large info label. */
    #frm_VoiceSettings .help-block,
    #frm_VoiceSettings div[data-for^="help_for_"] small,
    #frm_VoiceSettings .zapret-context-help {
        font-family: inherit;
        font-size: 13px;
        line-height: 1.5;
        font-weight: 400;
    }
    /* Native form_input_tr puts the checkbox and its optional help in
       column two. Always place the read-only observation BELOW the checkbox
       in that same cell, whether help is hidden or shown. OPNsense's native
       showhelp/full-help handlers only toggle the following help div;
       switching help must never move the observation. */
    #frm_VoiceSettings tr.voice-profile-checkbox-row > td:nth-child(2) > .voice-profile-observation {
        display: block;
        margin: 10px 0 8px;
        max-width: 100%;
        white-space: normal;
        overflow-wrap: anywhere;
    }
    #voiceServiceLine {
        display: grid;
        grid-template-columns: max-content max-content 14ch;
        column-gap: 8px;
        align-items: center;
        min-width: max-content;
        min-height: 34px;
        white-space: nowrap;
    }
    #voiceRuntimeVersion { display: inline-block; width: 14ch; }
    #frm_VoiceSettings textarea {max-width:100%; box-sizing:border-box;}
    /* A row of four actions can fill the viewport at desktop zoom.
       Keep the actual validation result visible on its own wrapping line
       rather than flowing it off-screen after buttons and long help text. */
    #voiceValidationStatus, #voiceImplementationNotice {
        display: block;
        max-width: 100%;
        white-space: normal;
        overflow-wrap: break-word;
        margin-top: 8px;
    }
    #voiceValidationStatus:empty { display: none; }
    @media (max-width: 767px) {
        #frm_VoiceSettings input, #frm_VoiceSettings select {max-width:100%;}
    }
</style>
<div class="content-box __mb">
    {{ partial("layout_partials/base_form",['fields':voiceForm,'id':'frm_VoiceSettings']) }}
    <div class="table-responsive">
        <table class="table table-striped table-condensed" style="table-layout: fixed; width: 100%; margin-bottom: 0;">
            <colgroup><col style="width:25%;"><col style="width:40%;"><col style="width:35%;"></colgroup>
            <thead id="voiceServiceHeader" style="cursor:pointer;"><tr><th colspan="3">
                <div style="padding: 5px 0; font-size:16px;">
                    <i id="voiceServiceCollapseIcon" class="fa fa-angle-down" aria-hidden="true"></i>
                    &nbsp;<b id="voiceServiceTitle">Zapret2 Service</b>
                </div>
            </th></tr></thead>
            <tbody id="voiceServiceBody" class="collapsible"><tr><td colspan="3">
                <div id="voiceServiceLine">
                    <b id="voiceStatusLabel">Status:</b>
                    <span id="voiceServiceState" class="label label-danger">—</span>
                    <strong id="voiceRuntimeVersion">—</strong>
                </div>
            </td></tr>
            <tr><td colspan="3">
                <b id="voiceIPFWLabel">Voice IPFW:</b>
                <span id="voiceIPFWState" class="label label-default">—</span>
                <span id="voiceIPFWDetail" aria-live="polite"></span>
            </td></tr>
</tbody>
        </table>
    </div></div>
<section class="grid-bottom-reserve __mt">
    <div class="alert content-box" style="margin-bottom: 0;">
        <button class="btn btn-default __mr" id="voiceValidate" type="button" disabled>Validate</button>
        <button class="btn btn-default __mr" id="voicePreviewDraft" type="button" disabled>Preview saved Voice drafts</button>
        <button class="btn btn-default __mr" id="voiceSaveDraft" type="button" disabled>Save inactive draft</button>
        <button class="btn btn-primary __mr" id="voiceApply" type="button" disabled>Apply</button>
        <div id="voiceValidationStatus" role="status" aria-live="polite" aria-atomic="true"></div>
        <div id="voiceImplementationNotice"></div>
    </div>
</section>

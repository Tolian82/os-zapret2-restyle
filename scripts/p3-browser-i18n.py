#!/usr/bin/env python3
"""P3 RU/EN Chromium smoke on a disposable, installed OPNsense 26.7.

Tests the actual server-selected root user profile locale, native Strategies
and Voice forms, popup + F5 Full Help source, unsaved editing, reload and one
read-only Voice invalid-IPSET validation and five-source form loading.
The owner appliance A12-A16 acceptance remains a separate gate.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys

RESULT_DIR = Path("dist")
ORIGIN = "https://127.0.0.1:18443"
SERVICES = ("telegram", "discord", "x", "sip", "custom")
FIELDS_GENERAL = (
    "zapret.general.waninterface",
    "zapret.general.autorestart",
    "zapret.general.divertport",
    "zapret.strategy.trafficargs",
    "zapret.strategy.extraargs",
    "zapret.hostlist.mode",
    "zapret.hostlist.youtubedomains",
    "zapret.hostlist.telegramips",
    "zapret.hostlist.userdomains",
    "zapret.hostlist.excludedomains",
    "zapret.hostlist.excludeipset",
)
FIELDS_VOICE = tuple(
    "zapret.voice." + n + ".args" for n in SERVICES
) + tuple("zapret.hostlist." + n + "ips" for n in SERVICES)


class Refusal(Exception):
    pass


def need(ok: bool, reason: str) -> None:
    if not ok:
        raise Refusal(reason)


def control(page, field: str):
    loc = page.locator('[id="' + field + '"]')
    need(loc.count() == 1, "NATIVE_FIELD_ID_MISSING_OR_DUPLICATED_" + field)
    return loc


def caption(page, field: str) -> str:
    loc = page.locator('[id="control_label_' + field + '"] > b')
    need(loc.count() == 1, "NATIVE_CAPTION_MISSING_" + field)
    return loc.inner_text().strip()


def help_source(page, field: str) -> str:
    loc = page.locator(
        '[id="row_' + field + '"] div[data-for="help_for_' + field + '"] small'
    )
    need(loc.count() == 1, "NATIVE_POPUP_SOURCE_MISSING_" + field)
    return loc.inner_text()


def value_snapshot(page, fields: tuple[str, ...]) -> dict[str, str]:
    # Retain values only in memory for read-only comparison; never print them.
    return {f: control(page, f).input_value() for f in fields}


def model_digest(source: dict) -> str:
    return hashlib.sha256(
        json.dumps(source, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def wait_locale(page, mode: str) -> None:
    actual = page.evaluate("document.documentElement.lang || ''")
    need(actual.lower().startswith(mode), "PROFILE_HTML_LOCALE_WRONG_" + mode)


def wait_native_load(page, endpoint: str, url: str, form_id: str) -> None:
    # Only real installed GUI form/GET; no mocked route or page.set_content.
    with page.expect_response(
        lambda res: endpoint in res.url and res.status == 200,
        timeout=55000,
    ):
        page.goto(ORIGIN + url, wait_until="domcontentloaded", timeout=55000)
    page.locator("form#" + form_id).wait_for(timeout=45000)


def f5_and_wait(page, endpoint: str) -> None:
    with page.expect_response(
        lambda res: endpoint in res.url and res.status == 200,
        timeout=55000,
    ):
        page.reload(wait_until="domcontentloaded", timeout=55000)


def native_form_toggle(page, form_id: str, kind: str):
    # Genuine OPNsense toggle only: exact ID, or a single native toggle
    # within this form; never create a control or manipulate hidden styles.
    need(kind in ("show_advanced", "show_all_help"), "BAD_NATIVE_TOGGLE_KIND")
    exact = page.locator('[id="' + kind + '_' + form_id + '"]')
    if exact.count() == 1:
        return exact
    form = page.locator('form#' + form_id)
    need(form.count() == 1, "NATIVE_FORM_MISSING_" + form_id)
    alternatives = form.locator('[id^="' + kind + '_"]')
    if alternatives.count() == 1:
        return alternatives
    ids = page.locator('[id^="' + kind + '_"]').evaluate_all(
        "els => els.map(x => x.id).filter(x => /^[A-Za-z0-9_]+$/.test(x)).slice(0, 6)"
    )
    raise Refusal("NATIVE_TOGGLE_MISSING_OR_AMBIGUOUS_" + kind +
                  ":in_form=" + str(alternatives.count()) +
                  ":on_page=" + ",".join(ids))


def verify_help_cycle(page, form_id: str, field: str, token: str) -> None:
    before = control(page, field).input_value()
    source_text = help_source(page, field)
    need(token in source_text, "NATIVE_HELP_NOT_LOCALIZED_" + field)
    # OPNsense 26.7 form_input_tr.volt renders the real help inside
    # div[data-for="help_for_FIELD"]; help_block_FIELD is reserved for
    # validation errors and is never the Full Help container.
    source = page.locator(
        '[id="row_' + field + '"] div[data-for="help_for_' + field + '"]'
    )
    need(source.count() == 1, "NATIVE_HELP_SOURCE_MISSING_" + field)
    icon = page.locator('[id="help_for_' + field + '"]')
    need(icon.count() == 1, "NATIVE_HELP_ICON_MISSING_" + field)
    toggle = native_form_toggle(page, form_id, "show_all_help")
    # The global help state may have been restored from sessionStorage.
    # Normalize it through the native UI rather than manipulating DOM/CSS.
    if "fa-toggle-on" in (toggle.get_attribute("class") or ""):
        toggle.click()
    source.wait_for(state="hidden", timeout=12000)
    icon.click()
    source.wait_for(state="visible", timeout=12000)
    need(token in source.inner_text(), "NATIVE_POPUP_NOT_LOCALIZED_" + field)
    need(control(page, field).input_value() == before, "POPUP_CHANGED_VALUE_" + field)
    icon.click()
    source.wait_for(state="hidden", timeout=12000)
    toggle.click()
    source.wait_for(state="visible", timeout=12000)
    need(token in source.inner_text(), "FULL_HELP_NOT_LOCALIZED_" + field)
    need(control(page, field).input_value() == before, "FULL_HELP_CHANGED_VALUE_" + field)
    toggle.click()
    source.wait_for(state="hidden", timeout=12000)
    need(control(page, field).input_value() == before, "HIDE_HELP_CHANGED_VALUE_" + field)

def check_resource_help_cache(page, mode: str) -> str:
    """Real native Help + backend response, without mocked routing or mutation."""
    toggle = native_form_toggle(page, "frm_GeneralSettings", "show_all_help")
    # Help and Service collapse are independent native controls. Open the
    # Service table first, and never toggle an already-on help switch OFF.
    service_body = page.locator("#zapretServiceBody")
    need(service_body.count() == 1, "P4B_SERVICE_BODY_MISSING")
    if not service_body.is_visible():
        page.locator("#zapretServiceHeader").click()
        service_body.wait_for(state="visible", timeout=6000)
    was_on = "fa-toggle-on" in (toggle.get_attribute("class") or "")
    if not was_on:
        toggle.click()
    clicked_on = "fa-toggle-on" in (toggle.get_attribute("class") or "")
    # Stock initFormHelpUI can restore the preset by toggling the icon
    # class again. Do not repair/force the icon from the test. The production
    # Help binding must continue showing the catalog while its real native
    # help source remains visible with the saved preset.
    page.wait_for_timeout(350)
    settled_on = "fa-toggle-on" in (toggle.get_attribute("class") or "")
    panel = page.locator("#zapretExtraResourceHelp")
    if not panel.is_visible():
        state = page.evaluate("""() => ({
            icon_on: document.getElementById('show_all_help_frm_GeneralSettings')
                     ?.classList.contains('fa-toggle-on') || false,
            panel_display: document.getElementById('zapretExtraResourceHelp')
                           ?.style.display || '',
            service_visible: !!document.getElementById('zapretServiceBody')
                              ?.getBoundingClientRect().height,
            preset_on: (() => {
                try { return sessionStorage.getItem('all_help_preset') === '1'; }
                catch (e) { return false; }
            })(),
            native_help_shown: document.querySelector(
                '[id="row_zapret.strategy.trafficargs"] ' +
                'div[data-for="help_for_zapret.strategy.trafficargs"]'
            )?.classList.contains('show') || false,
            native_help_hidden: document.querySelector(
                '[id="row_zapret.strategy.trafficargs"] ' +
                'div[data-for="help_for_zapret.strategy.trafficargs"]'
            )?.classList.contains('hidden') || false
        })""")
        raise Refusal("P4B_NATIVE_HELP_PANEL_HIDDEN:" +
                      "was_on=" + str(was_on) +
                      ":clicked_on=" + str(clicked_on) +
                      ":settled_on=" + str(settled_on) +
                      ":icon_on=" + str(state["icon_on"]) +
                      ":panel_display=" + str(state["panel_display"]) +
                      ":service_visible=" + str(state["service_visible"]) +
                      ":preset_on=" + str(state["preset_on"]) +
                      ":native_help_shown=" + str(state["native_help_shown"]) +
                      ":native_help_hidden=" + str(state["native_help_hidden"]))
    # Read the same production cache-only API with the browser's real
    # authenticated jQuery session. Never forge the response or mutate Config.
    data = page.evaluate("""async () => {
        try {
            return await new Promise(resolve => {
                $.ajax({
                    type: 'POST',
                    url: '/api/zapret/service/resourcesInventory',
                    dataType: 'json',
                    timeout: 10000
                }).done(resolve).fail(() => resolve({status: 'unavailable'}));
            });
        } catch (error) {
            return {status: 'unavailable'};
        }
    }""")
    need(isinstance(data, dict), "P4B_REAL_CACHE_RESPONSE_INVALID")
    if data.get("status") != "ok":
        text = "Кэш списка ресурсов недоступен" if mode == "ru" else "The resource list cache is unavailable"
        panel.locator("p").first.wait_for(state="visible", timeout=12000)
        need(text in panel.inner_text(), "P4B_UNAVAILABLE_MUST_STAY_UNKNOWN_" + mode)
        need(panel.locator("ul.zapret-resource-list li").count() == 0,
             "P4B_UNAVAILABLE_MUST_NOT_SHOW_CACHED_FILES")
        status = "unavailable"
    else:
        need(type(data.get("installed")) is bool and
             isinstance(data.get("lua"), list) and isinstance(data.get("bin"), list),
             "P4B_REAL_CACHE_SHAPE_INVALID")
        panel.locator(".zapret-resource-columns").wait_for(state="visible", timeout=12000)
        optional_note = ("Дополнительные ресурсы пока не установлены" if mode == "ru"
                         else "Additional Resources have not been installed")
        if data["installed"]:
            need(optional_note not in panel.inner_text(),
                 "P4B_INSTALLED_HAS_FALSE_ABSENCE_NOTICE")
        else:
            need(optional_note in panel.inner_text(),
                 "P4B_NATIVE_ONLY_ABSENCE_NOTICE_MISSING")
        # Each category can independently be empty. Do not mistakenly
        # demand zero empty-state rows when the other category has files.
        empty = "Нет установленных файлов" if mode == "ru" else "No installed files"
        expected = []
        for kind in ("lua", "bin"):
            if data[kind]:
                expected.extend(entry["name"] for entry in data[kind])
            else:
                expected.append(empty)
        rendered = panel.locator("ul.zapret-resource-list > li").all_inner_texts()
        need(rendered == expected, "P4B_NATIVE_RESOURCES_HIDDEN_OR_CHANGED_" + mode)
        status = "ok-optional" if data["installed"] else "ok-native-only"
    # The isolated authenticated tab is closed by the caller; no state
    # restoration click is needed, and the real user Config is untouched.
    return status


def check_p4_native_gui(page, mode: str) -> str:
    """Actual installed Strategies form: native Advanced + final-file editor.

    Read-only Chromium: no form Apply, Auto Hostlist Save, engine or IPFW.
    The saved-value/concurrency and timed-restart write paths have separate
    acceptance boundaries; this check does not pretend to exercise them.
    """
    form_id = "frm_GeneralSettings"
    selection = control(page, "zapret.general.autorestart")
    toggle = native_form_toggle(page, form_id, "show_advanced")
    # TZ6v2: original native form owns a separate Advanced-only schedule row;
    # the old inline-right-of-Enabled layout is explicitly superseded.
    row = page.locator('[id="row_zapret.general.autorestart"]')
    row.wait_for(state="attached", timeout=12000)
    need(row.evaluate(
        "(el) => el !== "
        "document.getElementById('zapret.general.enabled').closest('tr') "
        "&& el.contains(document.getElementById('zapret.general.autorestart'))"),
        "P4_RESTART_NOT_SEPARATE_NATIVE_ROW")
    expected_label = "Автоперезагрузка" if mode == "ru" else "Auto Restart"
    need(caption(page, "zapret.general.autorestart") == expected_label,
         "P4_RESTART_LABEL_WRONG_" + mode)
    need(caption(page, "zapret.general.enabled") ==
         ("Включить" if mode == "ru" else "Enable"),
         "P4_ENABLED_MISLABELLED_AS_AUTORESTART_" + mode)
    options = selection.evaluate(
        "s => Array.from(s.options).map(o => [o.value, o.textContent.trim()])")
    wanted = (
        [("off", "Выключено"), ("hourly", "Раз в час"),
         ("daily", "Раз в день"), ("weekly", "Раз в неделю"),
         ("monthly", "Раз в месяц")]
        if mode == "ru" else
        [("off", "Off"), ("hourly", "Every hour"),
         ("daily", "Every day"), ("weekly", "Every week"),
         ("monthly", "Every month")]
    )
    need(options == [list(pair) for pair in wanted],
         "P4_RESTART_CHOICES_OR_LOCALE_WRONG_" + mode)
    saved = selection.input_value()
    need(saved == "off", "P4_CLEAN_INSTALL_RESTART_NOT_OFF")
    if "fa-toggle-on" in (toggle.get_attribute("class") or ""):
        toggle.click()
    row.wait_for(state="hidden", timeout=12000)
    # Native form initialization and its Advanced event handler own the
    # state change; verify that real advanced fields opened before our row.
    page.wait_for_timeout(250)
    toggle.click()
    page.locator('[id="help_for_zapret.strategy.extraargs"]').wait_for(
        state="visible", timeout=12000)
    try:
        row.wait_for(state="visible", timeout=12000)
    except Exception as exc:
        # Non-sensitive visibility evidence only: no domains, values, cookies,
        # settings, or Config content from the disposable guest.
        state = page.evaluate("""() => {
            const el = document.getElementById('row_zapret.general.autorestart');
            const icon = document.getElementById('show_advanced_frm_GeneralSettings');
            const native = document.getElementById('row_zapret.strategy.extraargs');
            const label = el?.querySelector('label');
            const parent = el?.closest('tr');
            const td = el?.closest('td');
            return {
                inline_style: el?.style.display || '',
                inline_computed: el ? getComputedStyle(el).display : '',
                label_visible: !!label && !!label.getClientRects().length,
                td_display: td ? getComputedStyle(td).display : '',
                parent_display: parent ? getComputedStyle(parent).display : '',
                native_display: native ? getComputedStyle(native).display : '',
                native_visible: !!native && !!native.getClientRects().length,
                icon_on: !!icon?.classList.contains('fa-toggle-on'),
                icon_count: document.querySelectorAll(
                    '[id="show_advanced_frm_GeneralSettings"]').length
            };
        }""")
        raise Refusal("P4_RESTART_NATIVE_ADVANCED_ROW_HIDDEN:" +
                      json.dumps(state, sort_keys=True)) from exc
    need(selection.input_value() == saved,
         "P4_SHOW_ADVANCED_RESET_RESTART")
    selection.select_option(value="hourly")
    toggle.click()
    row.wait_for(state="hidden", timeout=12000)
    need(selection.input_value() == "hourly",
         "P4_HIDE_ADVANCED_RESET_UNSAVED_RESTART")
    toggle.click()
    page.locator('[id="help_for_zapret.strategy.extraargs"]').wait_for(
        state="visible", timeout=12000)
    row.wait_for(state="visible", timeout=12000)
    need(selection.input_value() == "hourly",
         "P4_RESHOW_ADVANCED_LOST_RESTART")
    selection.select_option(value=saved)

    # TZ6v2: three discovered-only read-backed inputs. Manual native
    # textarea fields have not moved and all three found fields are NOT
    # part of getFormData()/Config XML.
    snap = check_tz6v3_five_source_read(page)
    specs = (
        ("youtube_found", "zapretYoutubeFound",
         "Найденные домены YouTube" if mode == "ru" else "YouTube Found Domains"),
        ("user_found", "zapretUserFound",
         "Найденные домены пользователя" if mode == "ru" else "User Found Domains"),
        ("shared_found", "zapretSharedFound",
         "Общий список найденных доменов" if mode == "ru" else "Shared Found Domains"),
    )
    for name, input_id, label_text in specs:
        row = page.locator("#" + input_id + "Row")
        row.wait_for(state="attached", timeout=12000)
        need(row.locator("label").inner_text().strip() == label_text,
             "TZ6V2_FIVE_EDITOR_LABEL_WRONG_" + mode + "_" + name)
        source = snap["editors"][name]
        field = page.locator("#" + input_id)
        need(field.count() == 1 and field.input_value() == source["content"],
             "TZ6V2_BROWSER_FOUND_SOURCE_NOT_LOADED_" + mode + "_" + name)
        need(field.is_enabled() == snap["auto_owned_complete"],
             "TZ6V2_BROWSER_UNINITIALIZED_SOURCE_WRONG_" + name)
        help_block = row.locator('[data-for="help_for_' + input_id + '"]')
        need(help_block.count() == 1 and
             help_block.evaluate("(el) => el.parentElement.contains("
                                 "document.getElementById('" + input_id + "'))"),
             "TZ6V2_HELP_NOT_UNDER_TEXTAREA_" + name)
        need("! and ^ are forbidden" in (help_block.text_content() or "") if mode == "en"
             else "! и ^ запрещены" in (help_block.text_content() or ""),
             "TZ6V2_DISCOVERED_FLAGS_HELP_MISSING_" + mode)
        need(page.evaluate("""id => {
            const field = document.getElementById(id);
            return !field.hasAttribute('name') &&
                !field.id.startsWith('zapret.');
        }""", input_id), "TZ6V2_FOUND_FIELD_NOT_SEPARATED_FROM_CONFIG")
    for input_id, manual in (("zapretYoutubeFound", "youtubedomains"),
                             ("zapretUserFound", "userdomains")):
        disclosure = page.locator("#" + input_id + "Toggle")
        found_row = page.locator("#" + input_id + "Row")
        need(not found_row.is_visible() and
             disclosure.get_attribute("aria-expanded") == "false",
             "TZ6V2_FOUND_ROW_NOT_COLLAPSED_" + input_id)
        disclosure.click()
        found_row.wait_for(state="visible", timeout=12000)
        need(disclosure.get_attribute("aria-expanded") == "true",
             "TZ6V2_FOUND_DISCLOSURE_NOT_OPENED_" + input_id)
        disclosure.click()
        found_row.wait_for(state="hidden", timeout=12000)
        need(disclosure.get_attribute("aria-expanded") == "false",
             "TZ6V2_FOUND_DISCLOSURE_NOT_CLOSED_" + input_id)
    need(page.locator("#zapretSharedFoundRow").is_visible(),
         "TZ6V2_SHARED_EDITOR_NOT_VISIBLE")
    need(page.locator("#zapretAutoHostlistSave").count() == 0 and
         page.locator("#zapretAutoHostlistReload").count() == 0 and
         page.locator("#zapretAutoHostlistField").count() == 0 and
         page.locator("#reconfigureAct").count() == 1,
         "TZ6V2_LEGACY_SAVE_RELOAD_OR_SECOND_APPLY_PRESENT")
    widths = page.evaluate("""() => [
        document.getElementById('zapretSharedFound').getBoundingClientRect().width,
        document.getElementById('zapret.hostlist.userdomains').getBoundingClientRect().width
    ]""")
    need(widths[1] > 0 and 0.8 <= widths[0] / widths[1] <= 1.2,
         "TZ6V2_SHARED_EDITOR_NOT_NATIVE_WIDTH_" + mode)
    # Global OPNsense Help toggle must affect *new* inline blocks too.
    full_help_toggle = native_form_toggle(page, form_id, "show_all_help")
    full_help_toggle.click()
    page.wait_for_timeout(130)
    state_one = page.locator("#zapretSharedFoundRow .zapret-found-help").is_visible()
    full_help_toggle.click()
    page.wait_for_timeout(130)
    need(page.locator("#zapretSharedFoundRow .zapret-found-help").is_visible() != state_one,
         "TZ6V2_NATIVE_HELP_NOT_TOGGLING_FOUND_FIELD")
    return "five-native-read"


def check_tz6v3_five_source_read(page) -> dict:
    """Installed Config-locked root read; saved manual content stays in native GUI."""
    snapshot = page.evaluate("""async () => {
        return await new Promise(resolve => {
            $.ajax({
                type: 'POST',
                url: '/api/zapret/settings/hostlistEditorsRead',
                dataType: 'json',
                timeout: 15000
            }).done(resolve).fail(() => resolve({result: 'error'}));
        });
    }""")
    need(isinstance(snapshot, dict) and snapshot.get('result') == 'ok' and
         snapshot.get('kind') == 'tz6v3-five-hostlist-snapshot' and
         snapshot.get('schema_version') == 3 and
         snapshot.get('commit_authorized') is False and
         isinstance(snapshot.get('config_revision'), str) and
         len(snapshot['config_revision']) == 64,
         "TZ6V3_INSTALLED_FIVE_SOURCE_READ_NOT_QUALIFIED")
    editors = snapshot.get('editors')
    owners = {
        "youtube_manual": "config", "youtube_found": "auto-owned",
        "user_manual": "config", "user_found": "auto-owned",
        "shared_found": "shared-auto",
    }
    need(isinstance(editors, dict) and list(editors) == list(owners),
         "TZ6V3_FIVE_SOURCE_NAMES_NOT_ORDERED")
    manual_fields = {
        "youtube_manual": "zapret.hostlist.youtubedomains",
        "user_manual": "zapret.hostlist.userdomains",
    }
    for name, owner in owners.items():
        row = editors[name]
        need(isinstance(row, dict) and row.get('owner') == owner,
             "TZ6V3_SOURCE_OWNER_INVALID")
        status, revision = row.get('status'), row.get('revision')
        allowed = (("empty", "populated") if owner == "config" else
                   ("missing", "empty", "populated") if owner == "shared-auto"
                   else ("uninitialized", "empty", "populated"))
        need(status in allowed, "TZ6V3_SOURCE_STATUS_INVALID")
        if owner == "config":
            actual = control(page, manual_fields[name]).input_value()
            payload = actual.encode("utf-8")
            need("content" not in row and
                 type(row.get("length_bytes")) is int and
                 row["length_bytes"] == len(payload) and
                 status == ("empty" if not payload else "populated") and
                 revision == hashlib.sha256(b"present\0" + payload).hexdigest(),
                 "TZ6V3_MANUAL_MODEL_ATTESTATION_MISMATCH")
            continue
        need(isinstance(row.get('content'), str) and
             "length_bytes" not in row, "TZ6V3_FOUND_CONTENT_INVALID")
        if status == "uninitialized":
            need(owner == "auto-owned" and row['content'] == "" and
                 revision is None, "TZ6V3_UNINITIALIZED_FORGED_EMPTY")
        else:
            need(isinstance(revision, str) and len(revision) == 64 and
                 all(c in "0123456789abcdef" for c in revision),
                 "TZ6V3_SOURCE_REVISION_MISSING")
            need((status == "populated") == bool(row['content']),
                 "TZ6V3_SOURCE_CONTENT_STATUS_INCONSISTENT")
            expected = hashlib.sha256(
                b"missing\0" if status == "missing"
                else b"present\0" + row['content'].encode("utf-8")
            ).hexdigest()
            need(expected == revision, "TZ6V3_FOUND_REVISION_MISMATCH")
    complete = snapshot.get('auto_owned_complete')
    need(type(complete) is bool and
         (editors['youtube_found']['status'] != 'uninitialized') == complete and
         (editors['user_found']['status'] != 'uninitialized') == complete,
         "TZ6V3_OWNERSHIP_INCOMPLETE_MISREPRESENTED")
    if complete:
        # WebCrypto baseline verification is asynchronous in installed GUI.
        page.wait_for_function(
            "expected => document.getElementById('zapretUserFound')?.value === expected",
            arg=editors['user_found']['content'], timeout=15000
        )
    return snapshot

def check_strategies(page, mode: str) -> tuple[dict[str, str], str]:
    wait_native_load(page, "/api/zapret/settings/get", "/ui/zapret", "frm_GeneralSettings")
    wait_locale(page, mode)
    expected = (
        ("Стратегия обработки трафика", "Режим выбора целей", "Как найти стратегию")
        if mode == "ru" else
        ("Traffic Strategy", "Target Mode", "How to find your strategy")
    )
    need(caption(page, "zapret.strategy.trafficargs") == expected[0], "STRATEGY_LABEL_WRONG_" + mode)
    need(page.locator("#zapretReleaseApplyText").inner_text().strip() ==
         ("Установить версию" if mode == "ru" else "Install Version"),
         "P4_UPSTREAM_ACTION_AMBIGUOUS_" + mode)
    need(caption(page, "zapret.hostlist.mode") == expected[1], "TARGET_MODE_LABEL_WRONG_" + mode)
    need(caption(page, "zapretStrategiesInfoSource") == expected[2], "STRATEGY_INFO_LABEL_WRONG_" + mode)
    need(page.locator('[id="zapretStrategiesInfoSource"]').count() == 1, "STRATEGY_INFO_SPAN_MISSING")
    mode_field = control(page, "zapret.hostlist.mode")
    options = mode_field.evaluate(
        "s=>Array.from(s.options).map(x=>({value:x.value,text:x.textContent.trim()}))"
    )
    need({x["value"] for x in options if x["value"]} == {"all", "list", "auto"},
         "MODE_VALUES_CHANGED")
    if mode == "ru":
        by_id = {x["value"]: x["text"] for x in options}
        need(by_id["auto"] == "Автоопределение заблокированных доменов",
             "TARGET_MODE_AUTO_TRANSLATION_MISSING")
    else:
        need(all("Автоопределение" not in x["text"] for x in options),
             "EN_TARGET_MODE_USES_RU")
    p4_editor_status = check_p4_native_gui(page, mode)
    original_five_source_read = check_tz6v3_five_source_read(page)
    initial = value_snapshot(page, FIELDS_GENERAL)
    need("zapret.hostlist.mode" in initial, "TARGET_MODE_SNAPSHOT_MISSING")
    field = control(page, "zapret.hostlist.userdomains")
    marker = "\np3-ci-only.example.test"
    field.fill(initial["zapret.hostlist.userdomains"] + marker)
    # Extra Arguments is a native advanced form row. Open native Advanced
    # Mode only when its help icon is hidden, not by rewriting styles.
    advanced_help = page.locator('[id="help_for_zapret.strategy.extraargs"]')
    need(advanced_help.count() == 1, "STRATEGIES_ADVANCED_HELP_MISSING")
    if not advanced_help.is_visible():
        advanced = native_form_toggle(page, "frm_GeneralSettings", "show_advanced")
        advanced.click()
        advanced_help.wait_for(state="visible", timeout=12000)
    # P4: verify the newly rendered native popup/Full Help, not just source XML.
    p4_token = "входящих/исходящих счётчиков conntrack" if mode == "ru" else "incoming/outgoing conntrack counter"
    protocol_help = help_source(page, "zapret.strategy.trafficargs")
    language_note = "не готовые стратегии" if mode == "ru" else "not runnable strategies"
    need(language_note in protocol_help and "quic_initial" in protocol_help
         and "wireguard_initiation" in protocol_help,
         "P4C_PROTOCOL_REFERENCE_NOT_LOCALIZED_" + mode)
    verify_help_cycle(page, "frm_GeneralSettings", "zapret.strategy.trafficargs", p4_token)
    info_token = ("Если Лаборатория подтвердила отдельный профиль" if mode == "ru"
                  else "If the Lab verified an independent profile")
    need(info_token in page.locator("#zapretStrategiesInfoSource").inner_text(),
         "P4_STRATEGIES_TRANSFER_INFO_MISSING_" + mode)
    help_token = "Не обязательно глобальные" if mode == "ru" else "Not necessarily global"
    verify_help_cycle(page, "frm_GeneralSettings", "zapret.strategy.extraargs", help_token)
    need(field.input_value().endswith(marker), "STRATEGY_EDIT_CHANGED_BY_HELP")
    # Restore the unsaved probe before F5, avoiding any native dirty-form
    # browser warning; still assert the persisted value after actual reload.
    field.fill(initial["zapret.hostlist.userdomains"])
    f5_and_wait(page, "/api/zapret/settings/get")
    wait_locale(page, mode)
    need(value_snapshot(page, FIELDS_GENERAL) == initial, "STRATEGIES_F5_SAVED_OR_CHANGED_VALUES")
    need(check_tz6v3_five_source_read(page) == original_five_source_read,
         "TZ6V2_NATIVE_F5_CHANGED_FIVE_SOURCE_BASELINE")
    # P4b runs in a separate real tab sharing this authenticated OPNsense
    # context/user profile. Earlier Full Help popup probes in the first tab
    # cannot leak their per-tab native sessionStorage/animation state.
    inventory_page = page.context.new_page()
    try:
        wait_native_load(inventory_page, "/api/zapret/settings/get",
                         "/ui/zapret", "frm_GeneralSettings")
        wait_locale(inventory_page, mode)
        inventory_page.wait_for_timeout(350)
        cache_state = check_resource_help_cache(inventory_page, mode)
    finally:
        inventory_page.close()
    need(value_snapshot(page, FIELDS_GENERAL) == initial,
         "P4B_RESOURCE_HELP_CHANGED_SAVED_VALUES")
    return initial, cache_state, p4_editor_status


def check_lab_guidance(page, mode: str) -> bool:
    # Real authenticated Laboratory page; no route interception, synthetic DOM,
    # settings POST, Run/Stop, or service/FD9/IPFW change.
    page.goto(ORIGIN + "/ui/zapret/diagnostics", wait_until="domcontentloaded", timeout=45000)
    wait_locale(page, mode)
    paragraphs = page.locator("#strategyLabSummary p")
    paragraphs.nth(3).wait_for(state="attached", timeout=20000)
    need(paragraphs.count() == 4, "P4_NATIVE_LAB_GUIDANCE_PARAGRAPHS_" + mode)
    help_switch = page.locator("#strategyLabHelpToggle")
    bar = page.locator("#zapretLabHelpBar")
    need(bar.count() == 1 and bar.is_visible(), "P6_LAB_PAGE_HELP_BAR_MISSING_" + mode)
    need(bar.locator("#strategyLabHelpToggle").count() == 1,
         "P6_LAB_HELP_NOT_AT_PAGE_TOP_" + mode)
    # Follow OPNsense stable/26.7 base_form first table row rather than
    # a custom dark content-box-header (owner's visual mismatch in _48).
    need(bar.locator("table.table.table-striped.table-condensed "
                    "tbody tr td[colspan='3'] .pull-right "
                    "#strategyLabHelpToggle").count() == 1,
         "P6_LAB_NATIVE_HELP_TABLE_ROW_MISSING_" + mode)
    need(bar.locator(".fa-info-circle.text-primary").count() == 1 and
         bar.locator("small#strategyLabHelpLabel").count() == 1,
         "P6_LAB_NATIVE_INFO_AND_SMALL_LABEL_MISSING_" + mode)
    need(bar.locator(".content-box-header").count() == 0,
         "P6_LAB_CUSTOM_DARK_HEADER_RETURNED_" + mode)
    need(bar.locator(".fa-toggle-off.text-danger").count() == 1,
         "P6_LAB_NATIVE_OFF_ICON_MISSING_" + mode)
    need(page.locator("#strategyLabSummary").evaluate(
        "(el) => getComputedStyle(el).fontSize") == "13px",
         "P6_LAB_GUIDANCE_SIZE_" + mode)
    need(help_switch.count() == 1 and help_switch.is_visible(),
         "P6_LAB_HELP_SWITCH_MISSING_" + mode)
    need(not paragraphs.nth(0).is_visible() and
         help_switch.get_attribute("aria-pressed") == "false",
         "P6_LAB_HELP_OFF_LEAK_" + mode)
    help_switch.click()
    paragraphs.nth(3).wait_for(state="visible", timeout=12000)
    need(help_switch.get_attribute("aria-pressed") == "true",
         "P6_LAB_HELP_ON_MISSING_" + mode)
    transfer = paragraphs.nth(2).inner_text()
    caveat = paragraphs.nth(3).inner_text()
    transfer_token = ("новый --new нужен только для самостоятельного профиля"
                      if mode == "ru" else
                      "use --new only for a genuinely independent profile")
    caveat_token = ("HTTP/TLS, QUIC и произвольный UDP не взаимозаменяемы"
                    if mode == "ru" else
                    "HTTP/TLS, QUIC and generic UDP are not interchangeable")
    need(transfer_token in transfer and "--in-range" in transfer and
         "--out-range" in transfer, "P4_NATIVE_LAB_TRANSFER_MISSING_" + mode)
    copy_token = ("Кнопка копирует полный профиль в буфер, но не сохраняет его в Стратегии"
                  if mode == "ru" else
                  "The button copies the complete profile to your clipboard, but does not save it to Traffic Strategy")
    unverified_token = ("копия остаётся непроверенным кандидатом"
                        if mode == "ru" else "the copy remains an unverified candidate")
    need(copy_token in transfer and unverified_token in transfer,
         "P4_A17_NATIVE_LAB_COPY_PROVENANCE_MISSING_" + mode)
    need(caveat_token in caveat, "P4_NATIVE_LAB_PROTOCOL_SCOPE_MISSING_" + mode)
    help_switch.click()
    need(not paragraphs.nth(0).is_visible() and
         help_switch.get_attribute("aria-pressed") == "false" and
         page.locator("#strategyLabDomainInput").is_visible(),
         "P6_LAB_HELP_OFF_CHANGED_FUNCTIONAL_CONTROLS_" + mode)
    return True


def check_s05s_lab_restoration_summary(page, mode: str) -> None:
    """Installed Lab DOM, historical result read mocked; never run/stop Lab."""
    from urllib.parse import parse_qs

    job_id = 'job.S05SFixture'
    expected = ('Восстановление не подтверждено' if mode == 'ru' else
                'Restoration not verified')
    # Shape from the accepted real same-job RESTORE_FAILED evidence. No raw
    # logs, IPs, persisted fixtures, or new physical failure injection.
    response = {'job_id': job_id, 'state': 'error', 'outcome': 'RESTORE_FAILED',
                'mode': 'standard', 'current_stage': '99', 'stages': [],
                'restoration': {'verified': False, 'strategy_unchanged': False}}
    calls = []
    pattern = '**/api/zapret/strategy_lab/result'

    def result_read(route):
        request = route.request
        fields = parse_qs(request.post_data or '')
        calls.append((request.method, fields.get('job_id')))
        if request.method != 'POST' or fields.get('job_id') != [job_id]:
            route.abort()
            return
        route.fulfill(status=200, content_type='application/json',
                      body=json.dumps(response))

    page.route(pattern, result_read)
    try:
        field = page.locator('#strategyLabSavedJobInput')
        field.fill(job_id)
        page.locator('#strategyLabOpenSavedJob').click()
        summary = page.locator('#strategyLabResultRestoration')
        page.locator('#strategyLabResultBox').wait_for(state='visible', timeout=10000)
        need(summary.inner_text() == expected, 'S05S_LAB_RESTORATION_SUMMARY_' + mode)
        need(calls == [('POST', [job_id])], 'S05S_LAB_RESULT_READ_ID_' + mode)
    finally:
        page.unroute(pattern, result_read)
        page.evaluate("sessionStorage.removeItem('zapret2.strategyLab.selectedSavedJob')")
    print('S05S_INSTALLED_LAB_SUMMARY_MOCKED_RESULT_' + mode.upper() + '=PASS')


def lifecycle_failure_cases(mode: str):
    """Independent expected phrases shared by installed and source checks."""
    need(mode in ("en", "ru"), "P3_LIFECYCLE_LOCALE_INVALID")
    return (
        ("started", "stop", ("Остановка Zapret2 не подтверждена." if mode == "ru"
                               else "Zapret2 Stop was not confirmed.")),
        ("stopped", "start", ("Запуск Zapret2 не подтверждён." if mode == "ru"
                                 else "Zapret2 Start was not confirmed.")),
    )


def check_s03e2_lifecycle_failure_browser(context, mode: str) -> None:
    """Real logged-in Chromium + real Strategies listener; mocked HTTP 503.

    All Start/Stop HTTP requests are fulfilled inside Playwright and NEVER
    reach configd or the OPNsense guest. Runtime and resources status are
    intentionally synthetic to render an actionable Start/Stop button on a
    clean guest without an installed upstream engine. This proves GUI
    consumer/translation only, NOT native producer or physical lifecycle.
    """
    for state, action, expected in lifecycle_failure_cases(mode):
        probe = context.new_page()
        mutations = []
        def runtime_stub(route):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({
                              "status": "ok", "installed": True, "busy": False,
                              "version": "v1.0.7", "setup": "ready", "service": state
                          }))
        def resources_stub(route):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({
                              "status": "ok", "installed": False,
                              "busy": False, "phase": "not_installed"
                          }))
        def mutation_stub(route):
            mutations.append(route.request.url.rsplit("/", 1)[-1])
            # Prevent any physical Start/Stop: never route.continue_().
            route.fulfill(status=503, content_type="application/json",
                          body='{"message":""}')
        try:
            probe.route("**/api/zapret/service/runtime", runtime_stub)
            probe.route("**/api/zapret/service/resourcesStatus", resources_stub)
            probe.route("**/api/zapret/service/start", mutation_stub)
            probe.route("**/api/zapret/service/stop", mutation_stub)
            wait_native_load(probe, "/api/zapret/settings/get", "/ui/zapret",
                             "frm_GeneralSettings")
            wait_locale(probe, mode)
            probe.wait_for_function(
                "() => {const b=document.querySelector('#zapretServiceControl');"
                "return !!b && !b.disabled && b.offsetWidth > 0;}",
                timeout=20000,
            )
            with probe.expect_response(
                lambda response: response.request.method == "POST" and
                    response.url.split("?")[0].endswith("/api/zapret/service/" + action),
                timeout=25000,
            ) as result:
                probe.locator("#zapretServiceControl").click(timeout=20000)
            need(result.value.status == 503 and mutations == [action],
                 "S03E2_BROWSER_MUTATING_REQUEST_NOT_INTERCEPTED_" + mode + action)
            probe.get_by_text(expected, exact=False).first.wait_for(
                state="visible", timeout=15000)
            title = ("Ошибка управления службой" if mode == "ru"
                     else "Service operation failed")
            probe.get_by_text(title, exact=False).first.wait_for(
                state="visible", timeout=15000)
        finally:
            probe.close()
    print("S03E2_ACTUAL_OPNSENSE_CHROMIUM_MOCKED_HTTP_RU_EN_" + mode.upper() + "=PASS")


def check_voice(page, mode: str) -> tuple[dict[str, str], bool]:
    wait_native_load(page, "/api/zapret/voice/load", "/ui/zapret/voice", "frm_VoiceSettings")
    wait_locale(page, mode)
    # S03e2: true installed Chromium DOM in both EN/RU, never a source-only
    # assertion. Voice has no independent Start/Stop entrypoint or service.
    need(page.locator("#voiceServiceControl").count() == 0 and
         page.locator("#voiceServiceControlSlot").count() == 0,
         "S03E2_VOICE_DUPLICATE_LIFECYCLE_BUTTON_" + mode)
    need(page.locator("#voiceServiceState").count() == 1 and
         page.locator("#voiceIPFWState").count() == 1 and
         page.locator("#voiceApply").count() == 1,
         "S03E2_VOICE_READONLY_STATUS_OR_SHARED_APPLY_MISSING_" + mode)
    labels = (
        ("Telegram — параметры", "Параметры передачи голоса", "Проверить")
        if mode == "ru" else
        ("Telegram Parameters", "Voice Transmission Parameters", "Validate")
    )
    need(caption(page, "zapret.voice.telegram.args") == labels[0], "VOICE_ARGS_LABEL_WRONG_" + mode)
    section = control(page, "zapret.voice.telegram.enabled").locator(
        "xpath=ancestor::table[1]/thead/tr/th/div/b"
    )
    need(section.count() == 1 and section.inner_text().strip() == labels[1],
         "VOICE_SECTION_WRONG_" + mode)
    need(page.locator("#voiceValidate").inner_text().strip() == labels[2],
         "VOICE_VALIDATE_LABEL_WRONG_" + mode)
    need(caption(page, "zapretVoiceInfoSource") ==
         ("Как работают голосовые профили" if mode == "ru" else "About Voice Profiles"),
         "VOICE_INFO_LABEL_WRONG_" + mode)
    initial = value_snapshot(page, FIELDS_VOICE)
    for name in SERVICES:
        help_text = help_source(page, "zapret.hostlist." + name + "ips")
        need("<IPSET:" + name + ">" in help_text, "VOICE_SERVICE_SELECTOR_MISSING_" + name)
    help_token = "другие Lua-действия" if mode == "ru" else "Other Lua actions"
    verify_help_cycle(page, "frm_VoiceSettings", "zapret.voice.telegram.args", help_token)
    # Invalid IPSET is a read-only validation: no Save Draft, Apply, start,
    # stop or configd mutation request. All five service IPSETs are checked
    # even while services are disabled.
    ip_field = control(page, "zapret.hostlist.telegramips")
    ip_field.fill("999.999.999.999")
    page.wait_for_function(
        "()=>{let b=document.querySelector('#voiceValidate');return !!b && !b.disabled;}",
        timeout=45000,
    )
    with page.expect_response(
        lambda res: res.request.method == "POST" and
        res.url.split("?")[0].endswith("/api/zapret/voice/validate"),
        timeout=55000,
    ) as response:
        page.locator("#voiceValidate").click()
    reply = response.value
    need(reply.status == 200, "VOICE_VALIDATE_HTTP_STATUS")
    payload = reply.json()
    need(isinstance(payload, dict) and payload.get("result") == "failed",
         "VOICE_INVALID_IPSET_WAS_ACCEPTED")
    errors = payload.get("validations", {})
    need(isinstance(errors, dict) and "zapret.hostlist.telegramips" in errors,
         "VOICE_VALIDATION_FIELD_NOT_REPORTED")
    # Check the real visible native status and localized field rendering,
    # never trust an opaque model source-only translation assertion.
    status = page.locator("#voiceValidationStatus")
    expected_prefix = (
        "Исправьте отмеченные поля" if mode == "ru"
        else "Correct highlighted fields"
    )
    page.wait_for_function(
        "prefix=>document.querySelector('#voiceValidationStatus')?.textContent?.startsWith(prefix)",
        arg=expected_prefix, timeout=20000,
    )
    txt = status.inner_text()
    if mode == "ru":
        need("Исправьте отмеченные поля" in txt and "Invalid" not in txt,
             "RU_VOICE_ERROR_UNTRANSLATED")
    else:
        need("Correct" in txt or "Fix" in txt or "marked" in txt,
             "EN_VOICE_ERROR_NOT_DISPLAYED")
    ip_field.fill(initial["zapret.hostlist.telegramips"])
    f5_and_wait(page, "/api/zapret/voice/load")
    wait_locale(page, mode)
    need(value_snapshot(page, FIELDS_VOICE) == initial, "VOICE_F5_SAVED_OR_CHANGED_VALUES")
    return initial, True


def login(page) -> None:
    page.goto(ORIGIN + "/index.php", wait_until="domcontentloaded", timeout=45000)
    page.locator('input[name="usernamefld"]').fill("root")
    # A disposable guest's initial login only; never log this value.
    page.locator('input[name="passwordfld"]').fill("opnsense")
    submits = page.locator('button[type="submit"],input[type="submit"]')
    if submits.count():
        submits.first.click()
    else:
        page.locator('input[name="passwordfld"]').press("Enter")


def browser_run(mode: str) -> None:
    from playwright.sync_api import sync_playwright

    need(mode in ("ru", "en") and os.environ.get("GITHUB_ACTIONS") == "true"
         and os.environ.get("ZAPRET2_P3_NATIVE_LOCALE") == "1",
         "DISPOSABLE_P3_BROWSER_OPTIN_REQUIRED")
    path = RESULT_DIR / ("p3-browser-i18n-" + mode + ".json")
    need(not path.exists() and not path.is_symlink(), "P3_LOCALE_RECEIPT_PREEXISTS")
    with sync_playwright() as pw:
        browser_args = {'executable_path': os.environ['STAGE5_LOCAL_CHROMIUM']} if os.environ.get('STAGE5_LOCAL_CHROMIUM') else {}
        browser = pw.chromium.launch(headless=True, **browser_args)
        try:
            context = browser.new_context(ignore_https_errors=True)
            page = context.new_page()
            login(page)
            strategies, cache_state, p4_editor_status = check_strategies(page, mode)
            check_s03e2_lifecycle_failure_browser(context, mode)
            voice, validated = check_voice(page, mode)
            lab_guidance = check_lab_guidance(page, mode)
            check_s05s_lab_restoration_summary(page, mode)
            context.close()
        finally:
            browser.close()
    identity = model_digest({"strategies": strategies, "voice": voice})
    if mode == "ru":
        old = RESULT_DIR / "p3-browser-i18n-en.json"
        need(old.is_file() and not old.is_symlink(), "EN_PROFILE_RECEIPT_MISSING")
        prior = json.loads(old.read_text(encoding="utf-8"))
        need(prior.get("result") == "PASS_P3_INSTALLED_BROWSER_RUEN" and
             prior.get("locale") == "en" and
             prior.get("model_digest") == identity,
             "MODEL_VALUES_CHANGED_BETWEEN_EN_AND_RU_USER_PROFILES")
    path.parent.mkdir(parents=True, exist_ok=True)
    receipt = {
        "result": "PASS_P3_INSTALLED_BROWSER_RUEN",
        "locale": mode,
        "real_browser": True,
        "logged_in_user_profile": "root",
        "strategies_form_checked": True,
        "voice_form_checked": True,
        "native_popup_and_full_help_checked": True,
        "f5_values_unchanged": True,
        "readonly_voice_error_checked": validated,
        "s03e2_voice_lifecycle_button_absent_native_dom": True,
        "s03e2_browser_http503_start_stop_ruen": True,
        "s03e2_http503_intercepted_no_physical_service_transition": True,
        "s03e2_native_lifecycle_error_producer_tested": False,
        "strategy_lab_p4_guidance_checked": lab_guidance,
        "s05s_installed_lab_summary_mocked_result_checked": True,
        "strategies_p4_native_full_help_checked": True,
        "tz6v2_five_editors_read_only_gui_checked": True,
        "tz6v2_five_editor_status": p4_editor_status,
        "resource_help_cache_state": cache_state,
        "resource_help_actual_backend_checked": True,
        "apply_or_save_sent": False,
        "model_digest": identity,
        "owner_appliance_touched": False,
    }
    path.write_text(json.dumps(receipt, sort_keys=True) + "\n", encoding="utf-8")
    print("P3_INSTALLED_PROFILE_LOCALE=" + mode + " PASS (no user data or credentials printed)")


def self_test() -> None:
    # Same actual handler as the existing inert source gate; the expectations
    # are those used by the installed HTTP-503 browser fixture, not derived
    # from the handler. This must fail before provisioning OPNsense.
    harness = runpy.run_path(str(Path(__file__).with_name(
        "test-tz6v5-s03e2-gui-lifecycle-handler.py")))
    browser_cases = [(state, mode, expected)
                     for mode in ("en", "ru")
                     for state, _action, expected in lifecycle_failure_cases(mode)]
    harness["test_js_handler"](*harness["assert_source"](),
                               browser_cases=browser_cases)
    a = {"voice": {"telegram": "x"}, "strategies": {"mode": "all"}}
    b = {"strategies": {"mode": "all"}, "voice": {"telegram": "x"}}
    need(model_digest(a) == model_digest(b), "DIGEST_NOT_DETERMINISTIC")
    need(model_digest(a) != model_digest({"voice": {"telegram": "other"}}),
         "DIGEST_DID_NOT_DETECT_CHANGED_VALUES")
    # The disposable guest may not have PHP's optional POSIX extension.
    # Keep a negative safety witness on Linux and a source contract that
    # never requires posix_geteuid() to exist before allowing native checks.
    guard = (Path(__file__).with_name("p3-native-profile-locale.php")
             .read_text(encoding="utf-8"))
    need("!function_exists('posix_geteuid')" not in guard and
         "function_exists('posix_geteuid')" in guard and
         "/usr/bin/id -u 2>/dev/null" in guard and
         "fileowner('/conf/config.xml')" in guard and
         "posix_getpwnam('wwwonly')" in guard and
         "/usr/bin/id -u wwwonly" in guard and
         "REFUSED_CONFIG_OWNER_UNEXPECTED" in guard and
         "is_writable('/conf/config.xml')" in guard and
         "stage5-browser-wan-ci.pub" in guard and
         "REFUSED_GUEST_WITNESS_INVALID" in guard,
         "P3_GUEST_GUARD_IS_NOT_EXTENSION_OPTIONAL_AND_CI_BOUND")
    if sys.platform.startswith("linux") and shutil.which("php"):
        proof = subprocess.run(
            ["php", str(Path(__file__).with_name("p3-native-profile-locale.php")),
             "en_US"],
            env={**os.environ, "GITHUB_ACTIONS": "true",
                 "ZAPRET2_P3_NATIVE_LOCALE": "1"},
            text=True, capture_output=True, check=False, timeout=15,
        )
        need(proof.returncode == 2 and
             "P3_PROFILE_LOCALE=REFUSED_NOT_FREEBSD" in proof.stderr and
             not proof.stdout,
             "P3_PHP_GUEST_GUARD_ACCEPTED_NON_BSD_RUNNER")
    print("P3_BROWSER_LOCALE_SELF_TEST=PASS_ONLY_OFFLINE")


def main() -> int:
    try:
        args = sys.argv[1:]
        if args == ["--self-test"]:
            self_test()
        elif args in (["--en-browser"], ["--ru-browser"]):
            browser_run(args[0][2:4])
        else:
            raise Refusal("P3_BROWSER_LOCALE_BAD_MODE")
        return 0
    except (Refusal, OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        print("P3_BROWSER_LOCALE=REFUSED:" + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

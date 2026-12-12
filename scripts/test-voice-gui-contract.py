#!/usr/bin/env python3
"""Static contract for the staged Voice Transmission GUI; not runtime validation."""
from pathlib import Path
import re
from html import unescape
import shutil
import subprocess
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src/opnsense/mvc/app"
MODEL = SRC / "models/OPNsense/Zapret/Zapret.xml"
FORM = SRC / "controllers/OPNsense/Zapret/forms/voice.xml"
MENU = SRC / "models/OPNsense/Zapret/Menu/Menu.xml"
CONTROLLER = SRC / "controllers/OPNsense/Zapret/VoiceController.php"
VIEW = SRC / "views/OPNsense/Zapret/voice.volt"
STRATEGIES_VIEW = SRC / "views/OPNsense/Zapret/general.volt"
SERVICES = ("telegram", "discord", "x", "sip", "custom")
BAD_FIELDS = ("laninterface", "incominginterface", "processlocaludp", "restoreonboot")

def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)

def test_apply_failure_notification(view: str, strategies_view: str) -> None:
    node = shutil.which("node")
    check(node is not None, "Node required for actual Apply diagnostic renderer")
    for page, source in (("voice", view), ("strategies", strategies_view)):
        match = re.search(r"^( +)function localizeApplyFailure\(receipt, page, russian\) \{.*?^\1\}",
                          source, re.MULTILINE | re.DOTALL)
        check(match is not None, "Apply diagnostic formatter missing: " + page)
        check(("localizeApplyFailure(reply, 'voice', isRussian)" if page == "voice" else
               "localizeApplyFailure(data, 'strategies', isRussian)") in source,
              "Apply diagnostic is not consumed by real handler: " + page)
        script = match.group(0) + "\nconst page = " + repr(page) + ";\n" + r"""
const id='a'.repeat(32), ref='original-shared-apply-journal:'+id+':'+ 'd'.repeat(64);
for (const [stage,code,excerpt] of [
    ['D16','ENGINE_START_NO_LIVE_PID','bind (DIVERT4): Address already in use'],
    ['D16','ENGINE_START_STABILITY_UNVERIFIED',null],
    ['D17','IPFW_ATTACH_FAILED','ipfw: getsockopt(IP_FW_XADD): Invalid argument']]) {
    const d={schema:1,action:page==='voice'?'voice-apply':'apply',operation_id:id,code,stage,exit_status:70,
      runtime_before:'UNKNOWN',runtime_after:'UNKNOWN',active_generation:null,verification:'uncertain',
      stderr_excerpt:excerpt,log_ref:ref};
    const receipt={result:'failed',applied:false,requires_review:true,lifecycle_result:d};
    for (const ru of [true,false]) {
        const out=localizeApplyFailure(receipt,page,ru);
        if (!out || !out.includes(ref) || !out.includes(stage+' / '+code) ||
            !out.includes(ru?'Диагностика:':'Diagnostic:') ||
            (excerpt===null ? out.includes('stderr:') : !out.includes(excerpt))) throw Error('diagnostic lost');
        for (const bad of [{...receipt,requires_review:false}, {...receipt,applied:true},
            {...receipt,lifecycle_result:{...d,stderr_excerpt:'private.example'}},
            {...receipt,lifecycle_result:{...d,runtime_after:'RUNNING'}},
            {...receipt,lifecycle_result:{...d,log_ref:ref.replace(id,'b'.repeat(32))}}]) {
            if (localizeApplyFailure(bad,page,ru)!==null) throw Error('forged diagnostic');
        }
        const restored={...receipt,lifecycle_result:{...d,runtime_before:'STOPPED',runtime_after:'STOPPED',verification:'verified'}};
        const restoredText=localizeApplyFailure(restored,page,ru);
        if (page==='strategies') {
            if (!restoredText || !restoredText.includes(ref) || !restoredText.includes(ru?'служба остановлена':'service stopped')) throw Error('linked Saved Start diagnostic lost');
            for (const bad of [{runtime_before:'UNKNOWN'},{runtime_after:'RUNNING'},{verification:'uncertain'}]) {
                if (localizeApplyFailure({...restored,lifecycle_result:{...restored.lifecycle_result,...bad}},page,ru)!==null) throw Error('false restored diagnostic');
            }
        } else if (restoredText!==null) throw Error('foreign linked Saved Start diagnostic');
        if (localizeApplyFailure(receipt,page==='voice'?'strategies':'voice',ru)!==null) throw Error('foreign page');
    }
}
"""
        subprocess.run([node, "-e", script], check=True, timeout=10)


def main() -> None:
    model = ET.parse(MODEL).getroot()
    form = ET.parse(FORM).getroot()
    menu = ET.parse(MENU).getroot()
    controller = CONTROLLER.read_text(encoding="utf-8")
    view = VIEW.read_text(encoding="utf-8")
    strategies_view = STRATEGIES_VIEW.read_text(encoding="utf-8")
    test_apply_failure_notification(view, strategies_view)
    # Hide only the redundant third-column help content for Exclude IPSet.
    # Preserve the original native td and its striped background in RU/EN.
    check("row.addClass('zapret-exclude-ipset-inline-help-only')" in strategies_view and
          "#frm_GeneralSettings tr.zapret-exclude-ipset-inline-help-only > td:nth-child(3) > .help-block {" in strategies_view and
          "display: none !important;" in strategies_view and
          "visibility: hidden !important;" not in strategies_view and
          "if (!isRussian) return;" in strategies_view and
          "row.find('.help-block').first()" in strategies_view,
          "Exclude IPSet RU/EN inline-only help layout regressed")
    fields = [f.findtext("id") for f in form.findall("./field")
              if f.findtext("id") and f.findtext("type") != "info"]
    required = []
    for name in SERVICES:
        required.extend((f"zapret.voice.{name}.enabled", f"zapret.voice.{name}.args"))
    for name in SERVICES:
        required.append(f"zapret.hostlist.{name}ips")
    check(fields == required, f"Voice form field order/identities changed: {fields!r}")
    check([f.findtext("label") for f in form.findall("./field") if f.findtext("type") == "header"] ==
          ["Voice Transmission Parameters", "Destination IP Addresses"],
          "Voice form is missing the native section headers")
    check(any(f.findtext("type") == "info" for f in form.findall("./field")),
          "Voice inline help/info is missing")
    info = next((f.findtext("text", default="") for f in form.findall("./field")
                 if f.findtext("type") == "info"), "")
    check("Use Apply to validate, save and activate" in info and
          "Save inactive draft only stores all-OFF" in info and
          "Validate checks syntax without saving" in info,
          "Voice info contradicts implemented Apply/draft/validate")
    for service in SERVICES:
        checkbox = next((f for f in form.findall("./field")
                         if f.findtext("id") == f"zapret.voice.{service}.enabled"), None)
        help_text = checkbox.findtext("help", default="") if checkbox is not None else ""
        check("Apply validates, saves and activates" in help_text and
              "Save inactive draft requires all Voice services OFF" in help_text and
              "future activation" not in help_text,
              f"{service}: checkbox help contradicts the shared Apply")
    check("Включённый STUN-профиль применяется" in view and
          "Enabled STUN profiles use the shared Apply button" in view and
          "localizedHelp = text.enableHelp" in view and
          "info.text(text.infoText)" in view,
          "RU/EN dynamic help differs from actual shared Apply")
    info_field = next((f for f in form.findall("./field")
                       if f.findtext("type") == "info"), None)
    check(info_field is not None and info_field.findtext("id") == "zapretVoiceInfoSource"
          and '<span id="zapretVoiceInfoSource">' not in info
          and "form.find('#zapretVoiceInfoSource')" in view
          and "form.find('#control_label_zapretVoiceInfoSource > b').text(text.infoTitle)" in view,
          "Native OPNsense info field must use a real span id and translated caption")
    check("setSectionTitle('zapret.voice.telegram.enabled', text.parameters)" in view and
          "setSectionTitle('zapret.hostlist.telegramips', text.destinations)" in view and
          "closest('table').children('thead').find('th b').first().text(translated)" in view and
          "var titles = {" not in view,
          "Voice section headings must use the actual native thead from stable form IDs")
    check("function setFieldLabel(id, translated)" in view and
          "setFieldLabel('zapret.voice.' + key + '.enabled', display)" in view and
          "setFieldLabel('zapret.voice.' + key + '.args', display + ' — параметры')" in view and
          "setFieldLabel('zapret.hostlist.' + key + 'ips', 'IPSET ' + display)" in view and
          "var label = $(input).closest('tr').find('div.control-label > b').first()" in view and
          "label.text(translated)" in view and
          "$(input).attr('aria-label', translated)" in view and
          "closest('tr').find('label')" not in view,
          "All 15 Voice captions must use the real OPNsense 26.7 div.control-label > b, with accessible labels")
    check("var original = names[key] + ' Parameters'" not in view and
          "visible.text().trim()" in view and
          "Shared IPv4 or CIDR targets/.test(visible.text())" not in view,
          "Voice label/help translation must not inspect English DOM prose")
    # P3: each native Voice IPSET popup/Full Help must retain its unique
    # managed <IPSET:name> selector. Earlier generic JS help overwrote the
    # per-service native form XML markers on both RU and EN pages.
    check("function sharedVoiceIPSETHelp(fieldId)" in view and
          "else localizedHelp = sharedVoiceIPSETHelp(id);" in view and
          "row.find('div[data-for^=\"help_for_\"] small').html(localizedHelp);" in view and
          "if (visible.length && visible.text().trim())" in view,
          "Voice IPSET popover/F5 must render the per-service selector")
    help_match = re.search(
        r"^    function sharedVoiceIPSETHelp\(fieldId\) \{.*?^    \}",
        view, re.MULTILINE | re.DOTALL,
    )
    check(help_match is not None and
          "var match = /^zapret\\.hostlist\\.(telegram|discord|x|sip|custom)ips$/" in
          help_match.group(0) and
          "match[1]" in help_match.group(0) and
          ".val(" not in help_match.group(0) and
          ".value =" not in help_match.group(0),
          "Voice IPSET help must use only five immutable form IDs; never write fields")
    for service in SERVICES:
        native = next((f for f in form.findall("./field")
                       if f.findtext("id") == f"zapret.hostlist.{service}ips"), None)
        check(native is not None and
              f"<IPSET:{service}>" in unescape(native.findtext("help", "")),
              f"Native Voice IPSET help missing managed selector for {service}")
    if shutil.which("node"):
        script = (
            "var text={ipHelp:'Shared IPSET help.'};var ru=false;\n"
            + help_match.group(0)
            + "\n"
            + """function eq(a,b){if(a!==b)throw Error(JSON.stringify([a,b]));}
for (const service of ['telegram','discord','x','sip','custom']) {
  const id='zapret.hostlist.'+service+'ips';
  const html=sharedVoiceIPSETHelp(id);
  if (!html.includes('&lt;IPSET:'+service+'&gt;')) throw Error('wrong selector '+id);
  if (html.includes('IPSET:undefined')) throw Error('missing service '+id);
  if (!html.includes('Use this target in Traffic Strategy as ')) throw Error('EN help');
}
eq(sharedVoiceIPSETHelp('zapret.hostlist.unknownips'),null);
eq(sharedVoiceIPSETHelp('zapret.hostlist.customips<script>'),null);
eq(sharedVoiceIPSETHelp('zapret.voice.telegram.args'),null);
ru=true;
for (const service of ['telegram','discord','x','sip','custom']) {
  const html=sharedVoiceIPSETHelp('zapret.hostlist.'+service+'ips');
  if (!html.includes('В Traffic Strategy используйте ') ||
      !html.includes('&lt;IPSET:'+service+'&gt;')) throw Error('RU help '+service);
}
"""
        )
        checked = subprocess.run(
            ["node", "-"], input=script, text=True,
            capture_output=True, check=False,
        )
        check(checked.returncode == 0,
              "Voice per-service RU/EN IPSET popover help contract: " + checked.stderr)

    # Native English help and both dynamic RU/EN popup sources must match
    # the real VoiceCandidateValidator::parseArgs() contract: mandatory STUN
    # selectors, only the bounded fake Lua action, no generic Lua language.
    validator = (
        SRC / "controllers/OPNsense/Zapret/Api/VoiceCandidateValidator.php"
    ).read_text(encoding="utf-8")
    check("array_shift($parts) !== '--lua-desync=fake'" in validator and
          "foreach (['--filter-udp', '--filter-l7', '--payload'] as $required)" in validator and
          "self::validateFake($item, $field, $errors)" in validator,
          "Voice help policy must be grounded in actual strict native validator")
    required_args = (
        "--filter-udp=*", "--filter-l7=stun", "--payload=stun",
        "--out-range", "--lua-desync=fake:blob=0x01020304",
        "--new", "L3", "IPSET",
    )
    for service in SERVICES:
        native = next((field for field in form.findall("./field")
                       if field.findtext("id") == f"zapret.voice.{service}.args"), None)
        help_text = native.findtext("help", "") if native is not None else ""
        check(all(option in help_text for option in required_args) and
              "other Lua actions are rejected" in help_text and
              "Native Lua actions are optional" not in help_text,
              f"{service}: Voice native help must not imply arbitrary Lua support")
    dictionary = re.search(
        r"^    var text = ru \? \{.*?^    \};",
        view, re.MULTILINE | re.DOTALL,
    )
    check(dictionary is not None and
          "localizedHelp = text.argsHelp" in view,
          "Voice active popup/F5 argsHelp must be the actual RU/EN text dictionary")
    if shutil.which("node"):
        help_script = (
            "var ru=true;\n" + dictionary.group(0) + "\n"
            "const helpRu=text.argsHelp;\nru=false;\n"
            + dictionary.group(0) + "\n"
            "const helpEn=text.argsHelp;\n"
            + """for (const help of [helpRu,helpEn]) {
  for (const token of ['--filter-udp=*','--filter-l7=stun',
       '--payload=stun','--out-range',
       '--lua-desync=fake:blob=0x01020304','--new','L3','IPSET']) {
    if (!help.includes(token)) throw Error('Voice args help missing '+token);
  }
  if (help.includes('and optional <code>--lua-desync</code> actions') ||
      help.includes('и необязательные действия <code>--lua-desync</code>')) {
    throw Error('unsafe generic Lua advice');
  }
}
if (!helpRu.includes('другие Lua-действия') ||
    !helpEn.includes('Other Lua actions are rejected')) {
  throw Error('Lua restriction absent from actual RU/EN text');
}
"""
        )
        checked = subprocess.run(
            ["node", "-"], input=help_script,
            text=True, capture_output=True, check=False,
        )
        check(checked.returncode == 0,
              "Actual Voice RU/EN STUN help must match validator: " + checked.stderr)

    # P3 native status diagnostics: when backend distinguishes partial
    # engine/monitor, mismatched release, or stray IPFW objects after Stop,
    # show a bounded RU/EN reason, not an untranslated status or raw kernel
    # output. This is display only; start/stop and Apply gates stay unchanged.
    inspector = (
        ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend/voice_live_inspect.py"
    ).read_text(encoding="utf-8")
    check('"condition": "common-runtime-" + runtime["state"]' in inspector and
          '"condition": "common-stopped-with-kernel-objects"' in inspector and
          '"partial", "unverified-release"' in inspector,
          "Voice status locale mapping must reflect actual native backend conditions")
    status_helper = re.search(
        r"^    function localizeVoiceInspectionDetail\(state, condition, unverified\) \{.*?^    \}",
        view, re.MULTILINE | re.DOTALL,
    )
    locale_dict = re.search(
        r"^    var text = ru \? \{.*?^    \};",
        view, re.MULTILINE | re.DOTALL,
    )
    check(status_helper is not None and locale_dict is not None and
          "localizeVoiceInspectionDetail(\n                    state, reply && reply.condition, unverified" in view and
          "voiceInspectionState = ['ready', 'stopped'].includes(state) ? state : null" in view and
          ".html(" not in status_helper.group(0) and
          ".val(" not in status_helper.group(0),
          "Read-only Voice condition details must use known codes without enabling control")
    if shutil.which("node"):
        code = (
            "var ru=true;\n" + locale_dict.group(0) + "\n"
            "const ruText=text;\nru=false;\n" + locale_dict.group(0) + "\n"
            "const enText=text;\n" + status_helper.group(0) + "\n"
            + """function eq(a,b){if(a!==b)throw Error(JSON.stringify([a,b]));}
for(const [locale,words] of [
 [ruText,['частично','проверенным файлам','остались объекты IPFW','согласованность сохранённых настроек и службы']],
 [enText,['partially running','not verified','IPFW kernel objects remain','saved settings and runtime']]
]) {
  text=locale;
  const states=[
    ['interrupted','common-runtime-partial'],
    ['interrupted','common-runtime-unverified-release'],
    ['foreign-or-modified-rules','common-stopped-with-kernel-objects'],
    ['inspection-error','managed-learning-owner-pair-required']
  ];
  states.forEach(([state,condition],i) => {
    const description=localizeVoiceInspectionDetail(state,condition,false);
    if (!description.includes(words[i])) throw Error('untranslated native '+condition);
  });
  eq(localizeVoiceInspectionDetail('unverified-profiles','ignored',true),
     locale.commonProfileUnverified);
  eq(localizeVoiceInspectionDetail('ready','common-runtime-partial',false),'');
  eq(localizeVoiceInspectionDetail('stopped','common-stopped-with-kernel-objects',false),'');
  eq(localizeVoiceInspectionDetail('interrupted','common-stopped-with-kernel-objects',false),'');
  eq(localizeVoiceInspectionDetail('foreign-or-modified-rules','common-runtime-partial',false),'');
  eq(localizeVoiceInspectionDetail('interrupted','untrusted PRIVATE CONFIG',false),'');
  for(const state of ['ready','stopped','interrupted','foreign-or-modified-rules']) {
    eq(localizeVoiceInspectionDetail(state,'managed-learning-owner-pair-required',false),'');
  }
  eq(localizeVoiceInspectionDetail('inspection-error','untrusted PRIVATE CONFIG',false),'');
  eq(localizeVoiceInspectionDetail('foreign-or-modified-rules','<img onerror=alert(1)>',false),'');
}
"""
        )
        parsed = subprocess.run(
            ["node", "-"], input=code, text=True,
            capture_output=True, check=False,
        )
        check(parsed.returncode == 0,
              "Voice actual RU/EN native inspection status translations: " + parsed.stderr)

    for name in SERVICES:
        enable = model.find(f"./items/voice/{name}/enabled")
        args = model.find(f"./items/voice/{name}/args")
        ips = model.find(f"./items/hostlist/{name}ips")
        check(enable is not None and enable.get("type") == "BooleanField" and
              enable.findtext("Default") == "0", f"{name}: enabled must default OFF")
        check(args is not None and args.get("type") == "TextField",
              f"{name}: native parameters are not a TextField")
        check(ips is not None and ips.get("type") == "TextField",
              f"{name}: missing shared hostlist IPSET")
        check(f"<IPSET:{name}>" in ET.tostring(form, encoding="unicode") or
              f"&lt;IPSET:{name}&gt;" in FORM.read_text(encoding="utf-8"),
              f"{name}: field must document the exact shared placeholder")
    check(model.find("./items/voice/waninterface") is not None,
          "Legacy Voice WAN must remain readable but not editable")
    check("zapret.voice.waninterface" not in fields and
          "Voice always uses the WAN selected on the Strategies page" in info,
          "Voice must inherit Strategies WAN without a selector")
    check(menu.find("./Services/Zapret/General").get("order") == "0", "Strategies menu order changed")
    check(menu.find("./Services/Zapret/Voice").get("order") == "1", "Voice menu order missing")
    check(menu.find("./Services/Zapret/Diagnostics").get("order") == "2", "Laboratory menu order changed")
    check("function indexAction()" in controller and "getForm('voice')" in controller and
          "OPNsense/Zapret/voice" in controller, "Voice UI controller/form entry missing")
    for marker in ("base_form", "frm_VoiceSettings", "/api/zapret/voice/load",
                   "voiceServiceState", "voiceIPFWState", "voiceImplementationNotice"):
        check(marker in view, f"Voice view missing {marker}")
    # Voice has no independent lifecycle button, only passive status/IPFW + Apply.
    check('id="voiceServiceControl"' not in view and
          "voiceControlPending" not in view and
          "$('#voiceServiceControl')" not in view and
          "url:'/api/zapret/service/' + action" not in view and
          "voiceRuntimeAligned()" in view,
          "Voice duplicate Start/Stop control must not return")
    menu_runtime = (MENU.parent / "Menu.php").read_text(encoding="utf-8")
    check("'Voice' => 'Передача голоса'" in menu_runtime and
          menu.find("./Services/Zapret/Voice").get("VisibleName") == "Voice Transmission",
          "Voice navigation translation must be owned by the native menu builder")
    for marker in (
                   "'Параметры передачи голоса'",
                   "'Voice Transmission Parameters'", "'Как работают голосовые профили'",
                   "'About Voice Profiles'", "'Служба Zapret2'", "'Zapret2 Service'"):
        check(marker in view, f"Missing RU/EN translation: {marker}")
    check("/api/zapret/voice/inspect" in view and
          "refreshVoiceIPFW" in view and "voiceIPFWState" in view,
          "Voice read-only IPFW diagnostics are missing from GUI")
    check("voiceRecoveryLabel" not in view and
          "/api/zapret/voice/recoveryStatus" not in view,
          "Retired PoC recovery controls must not reappear in the five-profile GUI")
    status_api = SRC / "controllers/OPNsense/Zapret/Api/VoiceController.php"
    status_php = status_api.read_text(encoding="utf-8")
    check("showVoiceProfileObservations(reply)" in view and
          "voice-profile-observation" in view and
          "common-config-mismatch" in view and
          "common-profile-unverified" in view and
          "STUN-профиль, dvtws2 и IPFW подтверждены; звонок не проверен" in view and
          "STUN profile, dvtws2 and IPFW verified; call untested" in view and
          "refreshVoiceHealthSettled().always(function ()" in view and
          "hash_equals($committedDigest, VoiceSettingsSnapshot::digest($current))" in status_php and
          "'saved_enabled' => $enabled" in status_php and
          "voiceEffectiveWan: 'WAN'" in view and
          "voiceUdpPorts: 'UDP'" in view and
          "voiceIpsetCount: 'IPSET записей'" in view and
          "voiceProfileId: 'Applied profile'" in view and
          "profile.profile_id + '@' + profile.profile_revision" in view and
          "$status['profile_id'] = $id" in status_php and
          "$status['ipset_entries'] = $count" in status_php,
          "Voice GUI must show saved ON/OFF, applied profile, physical WAN, UDP and IPSET")
    # Match actual phases emitted by the single common Apply journal.
    native_inspector = (
        ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend/voice_live_inspect.py"
    ).read_text(encoding="utf-8")
    check('"shared-apply-" + phase' in native_inspector and
          "voiceIPFWDetail" in view and
          all(f"'shared-apply-{phase}'" in view for phase in (
              "prepared", "activating", "activated", "config-saved",
              "restore-failed", "requires-review"
          )) and
          "Общее применение" in view and "Shared Apply" in view and
          "common-config-mismatch" in view and
          "common-profile-unverified" in view,
          "Voice GUI must explain actual shared Apply phases in RU/EN")
    check(all(term not in view for term in (
              "prepared-needs-previous-verification",
              "interrupted-needs-kernel-runtime-review",
              "committed-needs-cleanup-review",
              "Interrupted cutover", "old Telegram PoC",
              "старый Telegram PoC", "cutoverPrepared",
          )) and "old Telegram PoC" not in info,
          "Active Voice page must not suggest retired PoC migration")
    for term in ("'Общий движок и правила подтверждены'", "'Shared engine and IPFW verified'",
                 "'Новая Voice-конфигурация не активирована'", "'New Voice configuration not activated'"):
        check(term in view, f"Missing read-only Voice diagnostic localization: {term}")
    shared_php = (SRC / "controllers/OPNsense/Zapret/Api/SettingsApply.php").read_text(encoding="utf-8")
    check("public function inspectAction()" in status_php and
          "configdRun('zapret voice_inspect'" in status_php and
          "public function applyAction()" in status_php,
          "Voice diagnostics and shared native Apply must both be available")
    configd = (ROOT / "src/opnsense/service/conf/actions.d/actions_zapret.conf").read_text(encoding="utf-8")
    check("[voice_recovery_status]" not in configd and
          "public function recoveryStatusAction()" not in status_php,
          "Private old-PoC recovery API must stay retired")
    check("[voice_inspect]" in configd and
          "voice_live_inspect.py; exit 0" in configd,
          "Native Voice inspection must use a fixed read-only configd action")
    dynamic_errors = view.split("var dynamic = [", 1)[1].split("];", 1)[0]
    check(all(stage in dynamic_errors for stage in (
              "bundle-verify", "config-preflight", "runtime-preflight"
          )), "RU Voice GUI masks native pre-journal refusal stages")
    check("function localizeVoiceErrors(errors)" in view and
          "handleFormValidation('frm_VoiceSettings', localizeVoiceErrors(" in view and
          "Некорректный IPv4/CIDR" in view and
          "Смещение UDP-фрагмента fake" in view,
          "Russian native Voice field validation guidance is missing")
    check("/api/zapret/voice/validate" in view and
          "getFormData('frm_VoiceSettings')" in view and
          'id="voiceValidate"' in view and
          'id="voiceValidationStatus"' in view,
          "Voice GUI missing syntax-only Validate control")
    # The owner's screenshots show all four controls occupying the full
    # horizontal row; a following inline validation span can be pushed off
    # screen together with help text. Preserve action IDs and dedicate a
    # visible, wrapping block to the actual AJAX result and a second to help.
    check(re.search(
          r'<div\s+id="voiceValidationStatus"[^>]*role="status"[^>]*></div>',
          view) is not None and
          '<div id="voiceImplementationNotice"></div>' in view and
          '#voiceValidationStatus, #voiceImplementationNotice {' in view and
          'display: block;' in view.split(
              '#voiceValidationStatus, #voiceImplementationNotice {', 1
          )[1].split('}', 1)[0] and
          'overflow-wrap: break-word;' in view.split(
              '#voiceValidationStatus, #voiceImplementationNotice {', 1
          )[1].split('}', 1)[0],
          "Voice Validate feedback and implementation notice must be "
          "separate wrapping visible blocks, never trailing inline spans")
    for term in ("'Проверить'", "'Validate'", "'Синтаксис проверен (без применения)'",
                 "'Syntax checked (not applied)'"):
        check(term in view, f"Voice validation UI missing localization {term}")
    validator = SRC / "controllers/OPNsense/Zapret/Api/VoiceCandidateValidator.php"
    voice_validator = validator.read_text(encoding="utf-8")
    check("class VoiceCandidateValidator" in voice_validator and
          "function check(" in voice_validator and
          "Config::" not in voice_validator and "configdRun" not in voice_validator,
          "Voice candidate syntax check must not mutate active config")
    check("public function validateAction()" in status_php,
          "Voice read-only syntax validation action is unavailable")
    check("public function loadAction()" in status_php and
          "VoiceSettingsSnapshot::digest($nodes)" in status_php and
          "SettingsApply::prepareVoice($current, $fields, $sync['snapshot'])" in status_php and
          "SettingsApply.php" in status_php and
          "VoiceApplyCandidate::prepare($previous, $submitted, $snapshot)" in shared_php and
          "VoiceSettingsSnapshot::digest($previous)" in shared_php and
          "VoiceSettingsSnapshot::requireFresh($live, $plan['dependencies'])" in shared_php and
          "finally {" in status_php,
          "Voice load/validation must retain the locked freshness gate through shared Apply")
    check("voiceSnapshot.val(record.snapshot)" in view and
          "id: 'zapret.sync.snapshot'" in view and
          "record.snapshot" in view,
          "Voice GUI must retain the same model snapshot as the loaded fields")
    for field in fields:
        check(not any(bad in field for bad in BAD_FIELDS), f"Forbidden toggle: {field}")
    check('<IPSET:telegram>' in ET.tostring(form, encoding="unicode") or
          'zapret.hostlist.telegramips' in fields,
          "Telegram must reuse hostlist.telegramips")
    check(r"\\\\." not in view,
          "Voice JavaScript regexes must escape a dot once, not twice")
    # Parse the exact inline browser JavaScript, not just regex for UI labels.
    match = re.search(r"<script>(.*?)</script>", view, re.DOTALL)
    check(match is not None, "Voice view is missing inline JavaScript")
    if shutil.which("node"):
        # Parse the second real browser client of the same FD9 Apply.
        strategies_script = re.search(r"<script>(.*?)</script>",
                                      strategies_view, re.DOTALL)
        check(strategies_script is not None,
              "Strategies GUI missing browser JavaScript")
        syntax = subprocess.run(
            ["node", "--check", "-"], input=strategies_script.group(1),
            text=True, capture_output=True, check=False,
        )
        check(syntax.returncode == 0,
              "Strategies GUI JS syntax: " + syntax.stderr)
        check("function localizeStrategiesApplyError(message, reason)" in strategies_script.group(1) and
          "reason === 'runtime-not-installed'" in strategies_script.group(1) and
          "Кандидат изменяет поля, не принадлежащие форме" in strategies_script.group(1) and
          "Предварительная проверка настроек не пройдена" in strategies_script.group(1) and
          "localizeStrategiesApplyError(data.message, data.reason)" in strategies_script.group(1),
          "Strategies Apply must restore RU locale on safe rejection")
        notice_helper = re.search(
            r"        function localizeStrategiesApplyError\(message, reason\) \{.*?^        \}",
            strategies_script.group(1), re.DOTALL | re.MULTILINE,
        )
        check(notice_helper is not None, "Missing-runtime localization helper absent")
        reason_js = (
            "let isRussian=true;\n" + notice_helper.group(0) + "\n"
            "if(localizeStrategiesApplyError('server text RU','runtime-not-installed') !== "
            "'Требуется установка службы zapret2') throw Error('RU exact notice');\n"
            "isRussian=false;\n"
            "if(localizeStrategiesApplyError('server text RU','runtime-not-installed') !== "
            "'The zapret2 service must be installed') throw Error('EN exact notice');\n"
        )
        notice_run = subprocess.run(
            ["node", "-"], input=reason_js, text=True,
            capture_output=True, check=False,
        )
        check(notice_run.returncode == 0,
              "Strategies missing-upstream localized notice failed: " + notice_run.stderr)
        # Execute the actual RU/EN browser helper: a static phrase
        # assertion alone would not have caught the untranslated dialog.
        normalization_helper = re.search(
            r"        function localizeStrategiesNormalizationSummary\(lines\) \{.*?^        \}",
            strategies_script.group(1), re.DOTALL | re.MULTILINE,
        )
        check(normalization_helper is not None and
              "title: isRussian ? 'Настройки нормализованы'" in strategies_script.group(1) and
              "localizeStrategiesNormalizationSummary(data.normalization)" in strategies_script.group(1),
              "Strategies normalization notice RU translation or wiring missing")
        localization_js = (
            "let isRussian=true;\n" + normalization_helper.group(0) + "\n"
            "const cases=[\n"
            "['Exclude IPSet: normalized 1, removed duplicates 0', 'Исключить IPSet: нормализовано 1, удалено повторов 0'],\n"
            "['Telegram IPs: normalized 0, removed duplicates 2', 'IPSET Telegram: нормализовано 0, удалено повторов 2'],\n"
            "['YouTube Domains: normalized 2, removed duplicates 3', 'Домены YouTube: нормализовано 2, удалено повторов 3'],\n"
            "['User Domains: normalized 3, removed duplicates 0', 'Пользовательские домены: нормализовано 3, удалено повторов 0'],\n"
            "['Exclude Domains: normalized 1, removed duplicates 1', 'Исключить домены: нормализовано 1, удалено повторов 1']\n"
            "];\n"
            "for(const [source, expected] of cases){\n"
            "  if(localizeStrategiesNormalizationSummary([source])[0]!==expected)\n"
            "    throw Error('RU normalization mismatch: '+source);\n"
            "}\n"
            "const unknown='Future Label: normalized 1, removed duplicates 0';\n"
            "const ruFallback='Подробности нормализации недоступны. Проверьте сохранённые настройки.';\n"
            "const enFallback='Normalization details unavailable. Verify saved settings.';\n"
            "const malicious='YouTube Domains: normalized 1, removed duplicates 0 <img onerror=alert(1)>';\n"
            "for(const bad of [unknown, malicious, 73, null, {'secret':'PRIVATE'}]){\n"
            "  if(localizeStrategiesNormalizationSummary([bad])[0]!==ruFallback)\n"
            "    throw Error('Unknown/malformed RU normalization receipt leaked');\n"
            "}\n"
            "if(localizeStrategiesNormalizationSummary('PRIVATE')[0]!==ruFallback)\n"
            "  throw Error('Non-array RU normalization receipt leaked');\n"
            "isRussian=false;\n"
            "for(const [source] of cases){\n"
            "  if(localizeStrategiesNormalizationSummary([source])[0]!==source)\n"
            "    throw Error('English normalization summary modified');\n"
            "}\n"
            "for(const bad of [unknown, malicious, null, 73]){\n"
            "  if(localizeStrategiesNormalizationSummary([bad])[0]!==enFallback)\n"
            "    throw Error('Unknown/malformed EN normalization receipt leaked');\n"
            "}\n"
            "if(localizeStrategiesNormalizationSummary('PRIVATE')[0]!==enFallback)\n"
            "  throw Error('Non-array EN normalization receipt leaked');\n"
        )
        localization_run = subprocess.run(
            ["node", "-"], input=localization_js, text=True,
            capture_output=True, check=False,
        )
        check(localization_run.returncode == 0,
              "Strategies RU/EN normalization dialog: " + localization_run.stderr)
        check("strategiesApplyPending" in strategies_script.group(1) and
              "strategiesApplyNeedsReview" in strategies_script.group(1) and
              "data.requires_review === true" in strategies_script.group(1) and
              "timeout: 630000" in strategies_script.group(1) and
              "reloadSettings().done" in strategies_script.group(1),
              "Strategies browser shared Apply review gate missing")
        parsed = subprocess.run(
            ["node", "--check", "-"], input=match.group(1),
            text=True, capture_output=True, check=False,
        )
        check(parsed.returncode == 0,
              "Voice browser JavaScript syntax error: " + parsed.stderr)
        check("voiceReleaseSelect" not in view and
              "voiceReleaseApply" not in view and
              "/api/zapret/service/releases" not in view and
              "/api/zapret/service/install" not in view,
              "Voice page contains unrequested upstream release manager")
        check('div[data-for^="help_for_"] small' in view and
              "row.find('.help-block').first()" in view and
              "localizedHelp" in view and
              "Shared model candidate is not normalized" in view and
              "result[key] = 'Ошибка проверки настроек." in view,
              "Native help source and validation messages are not localized")
        # Execute the real GUI Config mutation gate: both writers must be
        # single-flight; an uncertain Apply cannot be followed by draft save.
        mutation_gate = re.search(
            r"    function reconcileVoiceMutationControls\(\) \{.*?^    \}",
            match.group(1), re.DOTALL | re.MULTILINE,
        )
        check(mutation_gate is not None, "Voice Config mutation gate missing")
        gate_script = (
            "let voiceMutationPending=false,"
            "voiceApplyNeedsReview=false,token='a'.repeat(64),disabled=true;\n"
            + "const voiceSnapshot={val:()=>token};\n"
            + "function $(selector) {if(selector!=='#voiceSaveDraft,#voiceApply')"
              "throw Error('wrong controls');return {prop:(name,value)=>"
              "{if(name!=='disabled')throw Error('wrong prop');disabled=value;}};}\n"
            + mutation_gate.group(0) + "\n"
            + "function check(ok,label){if(!ok)throw Error(label);}\n"
            + "reconcileVoiceMutationControls();check(!disabled,'clean form blocked');\n"
            + "voiceMutationPending=true;reconcileVoiceMutationControls();"
              "check(disabled,'parallel Apply/Save Draft permitted');\n"
            + "voiceMutationPending=false;voiceApplyNeedsReview=true;"
              "reconcileVoiceMutationControls();"
              "check(disabled,'unknown Apply permitted draft overwrite');\n"
            + "voiceApplyNeedsReview=false;token='';"
              "reconcileVoiceMutationControls();"
              "check(disabled,'missing baseline permitted write');\n"
        )
        gate_run = subprocess.run(
            ["node", "-"], input=gate_script, text=True,
            capture_output=True, check=False,
        )
        check(gate_run.returncode == 0,
              "Voice GUI Config mutation regression: " + gate_run.stderr)
        # Drive the actual Save Draft event handler with a minimal AJAX
        # harness. A rejected validation permits correction, but an unknown
        # result, network failure or post-write error must block retries.
        save_handler = re.search(
            r"    \$\('#voiceSaveDraft'\)\.on\('click', function \(\) \{.*?^    \}\);",
            match.group(1), re.DOTALL | re.MULTILINE,
        )
        check(save_handler is not None, "Voice Save Draft handler missing")
        failure_helper = re.search(
            r"    function formFailure\(reason, errors\) \{.*?^    \}",
            match.group(1), re.DOTALL | re.MULTILINE,
        )
        check(failure_helper is not None, "Global Voice errors must remain visible")
        multipart_helper = re.search(
            r"    function voiceMultipart\(action\) \{.*?^    \}",
            match.group(1), re.DOTALL | re.MULTILINE,
        )
        other_handlers = []
        for control in ("voiceValidate", "voicePreviewDraft", "voiceApply"):
            handler = re.search(
                rf"    \$\('#{control}'\)\.on\('click', function \(\) \{{.*?^    \}}\);",
                match.group(1), re.DOTALL | re.MULTILINE,
            )
            check(handler is not None, "Missing Voice handler: " + control)
            other_handlers.append(handler.group(0))
        save_script = (
            "let click,calls,voiceMutationPending=false,"
              "voiceApplyNeedsReview=false,voiceInspectionState=null,voiceListBaseline=null;const handlers={};\n"
            + "const text={loading:'loading',draftSaved:'saved',"
              "draftFailed:'failed',draftReview:'review'};\n"
            + "const button={disabled:false,prop(name,value){"
              "if(name!=='disabled')throw Error('bad property');"
              "if(value===undefined)return this.disabled;"
              "this.disabled=!!value;return this;}};\n"
            + "const display={value:'',text(value){if(value===undefined)"
              "return this.value;this.value=value;return this;}};\n"
            + "const voiceSnapshot={value:'a'.repeat(64),val(value){"
              "if(value!==undefined)this.value=value;return this.value;}};\n"
            + "function $(item){if(item===button)return button;"
              "if(/^#voice(Validate|PreviewDraft|SaveDraft|Apply)$/.test(item))return {on:(ev,fn)=>{handlers[item]=fn;if(item==='#voiceSaveDraft')click=fn;}};"
              "if(item==='#voiceValidationStatus')return display;"
              "throw Error('unexpected DOM target '+item);}\n"
            + "$.ajax=(request)=>{calls={request};return {done(fn){calls.done=fn;return this;},"
              "fail(fn){calls.fail=fn;return this;},"
              "always(fn){calls.always=fn;return this;}};};\n"
            + "const large='2001:db8:0:1:1234:5678:9abc:def0\\n'.repeat(3000);"
              "function getFormData(){return {zapret:{sync:{snapshot:voiceSnapshot.val()},"
              "voice:{telegram:{enabled:'0',args:'draft'}},hostlist:{telegramips:large}}};}"
              "$.param=function(obj){const out=new URLSearchParams();"
              "function walk(o,p){for(const [k,v] of Object.entries(o)){const n=p?p+'['+k+']':k;"
              "if(v&&typeof v==='object')walk(v,n);else out.append(n,v);}}"
              "walk(obj,'');return out.toString();};"

              "function handleFormValidation(){}"
              "function localizeVoiceErrors(x){return x;}\n"
            + "function reconcileVoiceServiceStatus(){"
              "button.disabled=voiceMutationPending||"
              "voiceApplyNeedsReview;}\n"
            + (multipart_helper.group(0) if multipart_helper else "") + "\n"
            + failure_helper.group(0) + "\n"
            + save_handler.group(0) + "\n" + "\n".join(other_handlers) + "\n"
            + "function check(ok,why){if(!ok)throw Error(why);}\n"
            + "function start(){voiceMutationPending=false;"
              "voiceApplyNeedsReview=false;button.disabled=false;"
              "click.call(button);check(voiceMutationPending&&button.disabled,"
              "'save did not lock Config');}\n"
            + "start();check(calls.request.data instanceof FormData,'Voice save not multipart');"
              "check(calls.request.processData===false&&calls.request.contentType===false,'Voice multipart AJAX flags');"
              "const manifest=JSON.parse(calls.request.data.get('voice_form_manifest'));"
              "check(manifest.snapshot===voiceSnapshot.val()&&manifest.action==='saveDraft','Voice JSON baseline');"
              "check(!calls.request.data.has('zapret[hostlist][telegramips]'),'Duplicate Voice large IPSET');"
              "check(JSON.parse(calls.request.data.get('list_upload_manifest')).join() === 'telegramips','Voice upload manifest');"
              "const saveBlob=calls.request.data.get('list_telegramips');"
              "check(saveBlob.name==='list_telegramips.txt','Voice upload name');"
              "saveBlob.text().then(x=>check(x===large,'Voice large IPSET bytes lost'));"
              "check(!calls.request.data.has('zapret[sync][snapshot]'),'Duplicate Voice baseline');"
            + "calls.done({result:'failed',validations:{"
              "'zapret.voice.telegram.args':'invalid'}});calls.always();"
              "check(!voiceApplyNeedsReview&&!button.disabled,"
              "'pre-write validation rejection locked the form');\n"
            + "start();calls.fail();calls.always();"
              "check(voiceApplyNeedsReview&&button.disabled&&display.value==='review',"
              "'network failure allowed blind draft retry');\n"
            + "start();calls.done({result:'failed',requires_review:true,"
              "validations:{'zapret.voice.waninterface':'save failed'}});calls.always();"
              "check(voiceApplyNeedsReview&&button.disabled,"
              "'post-write error allowed blind draft retry');\n"
            + "start();calls.done(null);calls.always();"
              "check(voiceApplyNeedsReview&&button.disabled,"
              "'malformed result permitted Config write');\n"
            + "start();calls.done({result:'saved',applied:false,"
              "snapshot:'b'.repeat(64)});calls.always();"
              "check(!voiceApplyNeedsReview&&!button.disabled&&"
              "voiceSnapshot.val()==='b'.repeat(64),"
              "'confirmed draft failed to advance snapshot');\n"            + "for(const [control,action] of [['#voiceValidate','validate'],['#voicePreviewDraft','previewDraft'],['#voiceApply','apply']]){"
              "voiceMutationPending=false;voiceApplyNeedsReview=false;button.disabled=false;calls=null;"
              "handlers[control].call(button);const req=calls.request;"
              "check(req.url==='/api/zapret/voice/'+action&&req.data instanceof FormData,'Voice action transport '+action);"
              "check(req.processData===false&&req.contentType===false,'Voice action flags '+action);"
              "const wire=JSON.parse(req.data.get('voice_form_manifest'));"
              "check(wire.action===action&&wire.snapshot===voiceSnapshot.val(),'Voice action manifest '+action);"
              "check(!req.data.has('zapret[hostlist][telegramips]'),'Duplicate Voice action IPSET '+action);"
              "check(wire.unchanged_lists.join()==='telegramips','Unchanged Voice manifest '+action);"
              "check(!req.data.has('list_telegramips')&&!req.data.has('list_upload_manifest'),'Unchanged Voice IPSET uploaded '+action);"
              "check(!req.data.has('zapret[sync][snapshot]'),'Duplicate Voice action baseline '+action); }\n"
            + "voiceSnapshot.val('c'.repeat(64));const stale=voiceMultipart('validate');"
              "check(stale.get('list_telegramips').size===Buffer.byteLength(large),'Stale baseline suppressed edit');"
              "check(!JSON.parse(stale.get('voice_form_manifest')).unchanged_lists,'Stale omission manifest');"
              "voiceSnapshot.val('b'.repeat(64));voiceListBaseline.lists.telegramips='different';"
              "const changed=voiceMultipart('validate');check(changed.get('list_telegramips').size===Buffer.byteLength(large),'Changed list omitted');"

        )
        save_run = subprocess.run(
            ["node", "-"], input=save_script, text=True,
            capture_output=True, check=False,
        )
        check(save_run.returncode == 0,
              "Voice Save Draft response regression: " + save_run.stderr)
        # Exercise the actual two-witness GUI gate and asynchronous settled
        # health join instead of only looking for marker strings. This must
        # not hit a browser, OPNsense or external service.
        aligned = re.search(
            r"    function voiceRuntimeAligned\(\) \{.*?^    \}",
            match.group(1), re.DOTALL | re.MULTILINE,
        )
        settled = re.search(
            r"    function refreshVoiceHealthSettled\(\) \{.*?^    \}",
            match.group(1), re.DOTALL | re.MULTILINE,
        )
        verified = re.search(
            r"    function voiceProfilesVerified\(reply\) \{.*?^    \}",
            match.group(1), re.DOTALL | re.MULTILINE,
        )
        check(aligned is not None and settled is not None and verified is not None,
              "Voice needs native profile proof, runtime status and settled health join")
        js_test = (
            "let runtimeInstalled = true, runtimeState = 'started', "
            "voiceInspectionState = 'ready';\n"
            + aligned.group(0) + "\n"
            + verified.group(0) + "\n"
            + "function check(ok, message) { if (!ok) throw Error(message); }\n"
            + "const names = ['telegram', 'discord', 'x', 'sip', 'custom'];\n"
            + "const disabled = () => ({saved_enabled:false,runtime:'disabled',"
              "media_verified:false,call_verified:false});\n"
            + "const allOff = () => Object.fromEntries(names.map(n => [n,disabled()]));\n"
            + "const ready = {state:'ready',profiles:allOff()};\n"
            + "check(voiceProfilesVerified(ready), 'valid native five OFF rejected');\n"
            + "const on = {...ready,profiles:allOff()};\n"
            + "on.profiles.telegram = {saved_enabled:true,runtime:'active',"
              "media_verified:false,call_verified:false,profile_id:'voice-telegram',"
              "profile_revision:'123456abcdef',wan:'vtnet1',udp_ports:'3478-3481',"
              "ipset_entries:2,rule:19000,rule_packets:7,rule_bytes:280};\n"
            + "check(voiceProfilesVerified(on), 'verified ON profile rejected');\n"
            + "const stopped = structuredClone(on); stopped.state='stopped';"
              "stopped.profiles.telegram.runtime='stopped';\n"
            + "check(voiceProfilesVerified(stopped), 'stopped ON profile rejected');\n"
            + "delete stopped.profiles.telegram.rule;\n"
            + "check(voiceProfilesVerified(stopped), 'stopped profile incorrectly requires live rule');\n"
            + "const invalid = (mutate) => { const copy=structuredClone(on);"
              "mutate(copy);check(!voiceProfilesVerified(copy),"
              "'contradictory five-profile observation accepted'); };\n"
            + "invalid(x => { delete x.profiles.telegram; x.profiles.ghost=disabled(); });\n"
            + "invalid(x => { x.profiles.telegram.runtime='disabled'; });\n"
            + "invalid(x => { x.profiles.telegram.profile_id='voice-sip'; });\n"
            + "invalid(x => { x.profiles.telegram.ipset_entries=0; });\n"
            + "invalid(x => { delete x.profiles.telegram.rule; });\n"
            + "invalid(x => { x.profiles.telegram.rule=0; });\n"
            + "invalid(x => { x.profiles.telegram.rule=65535; });\n"
            + "invalid(x => { x.profiles.telegram.rule='19000'; });\n"
            + "invalid(x => { x.profiles.telegram.media_verified=true; });\n"
            + "invalid(x => { x.profiles.sip.runtime='active'; });\n"
            + "invalid(x => { x.profiles.extra=disabled(); });\n"
            + "invalid(x => { x.state='stopped'; });\n"
            + "check(!voiceProfilesVerified({state:'ready',profiles:[]}),"
              "'array profiles accepted');\n"
            + "check(voiceRuntimeAligned(), 'ready running not recognized');\n"
            + "voiceInspectionState = 'stopped';\n"
            + "check(!voiceRuntimeAligned(), 'started with stopped IPFW falsely green');\n"
            + "runtimeState = 'stopped';\n"
            + "check(voiceRuntimeAligned(), 'stopped common owner not recognized');\n"
            + "voiceInspectionState = null;\n"
            + "check(!voiceRuntimeAligned(), 'unverified IPFW falsely green');\n"
            + "voiceInspectionState = 'ready';\n"
            + "check(!voiceRuntimeAligned(), 'stopped with running IPFW falsely green');\n"
            + "runtimeInstalled = false;\n"
            + "check(!voiceRuntimeAligned(), 'uninstalled plugin falsely green');\n"
            + "let failFirst, finishSecond, completed = false;\n"
            + "function refreshRuntime() { return new Promise((resolve, reject) => "
              "{ failFirst = reject; }); }\n"
            + "function refreshVoiceIPFW() { return new Promise((resolve) => "
              "{ finishSecond = resolve; }); }\n"
            + "const $ = { when: (...promises) => Promise.all(promises) };\n"
            + settled.group(0) + "\n"
            + "(async function () {\n"
            + "  const joined = refreshVoiceHealthSettled().then("
              "() => { completed = true; });\n"
            + "  failFirst(Error('runtime status unavailable'));\n"
            + "  await new Promise(resolve => setImmediate(resolve));\n"
            + "  check(!completed, 'health unlocked before inspect settled');\n"
            + "  finishSecond(); await joined;\n"
            + "  check(completed, 'health did not settle after both responses');\n"
            + "})().catch(e => { console.error(e); process.exitCode = 1; });\n"
        )
        executed = subprocess.run(
            ["node", "-"], input=js_test, text=True,
            capture_output=True, check=False,
        )
        check(executed.returncode == 0,
              "Voice async health reconciliation failed: " + executed.stderr)
        # Execute the actual state presentation with conflicting read-only
        # witnesses (owner-live: setup_status=started, voice_inspect=uninitialized).
        # This must present the common service truth without green Voice/Start.
        presenter = re.search(
            r"    function reconcileVoiceServiceStatus\(\) \{.*?^    \}",
            match.group(1), re.DOTALL | re.MULTILINE,
        )
        check(presenter is not None, "Voice service status presenter missing")
        badge_script = (
            "let runtimeInstalled=true,runtimeState='started',"
            "voiceInspectionState=null,voiceMutationPending=false,"
            "voiceApplyNeedsReview=false;\n"
            "const text={running:'Запущена',stopped:'Остановлена',error:'Ошибка',"
            "incomplete:'Неизвестно',runningUnverified:'Запущена · Voice не подтверждён',"
            "stoppedUnverified:'Остановлена · Voice не подтверждён'};\n"
            "const badge={classes:'',value:'',removeClass(){this.classes='';return this;},"
            "addClass(value){this.classes=value;return this;},"
            "text(value){this.value=value;return this;}};\n"
            "function $(key){if(key!=='#voiceServiceState')throw Error(key);return badge;}\n"
            "function voiceRuntimeAligned(){return runtimeInstalled && ("
            "(runtimeState==='started' && voiceInspectionState==='ready') ||"
            "(runtimeState==='stopped' && voiceInspectionState==='stopped'));}\n"
            "function reconcileVoiceMutationControls(){}\n"
            + presenter.group(0) + "\n"
            "function assert(ok,msg){if(!ok)throw Error(msg)};\n"
            "reconcileVoiceServiceStatus();"
            "assert(badge.value===text.runningUnverified &&"
            "badge.classes==='label-warning','uninitialized Voice hid started Zapret2');"
            "voiceInspectionState='ready';reconcileVoiceServiceStatus();"
            "assert(badge.value===text.running&&badge.classes==='label-success',"
            "'verified owner not shown green');\n"
            "runtimeState='stopped';voiceInspectionState=null;"
            "reconcileVoiceServiceStatus();"
            "assert(badge.value===text.stoppedUnverified &&"
            "badge.classes==='label-default','stopped service misreported');\n"
            "runtimeInstalled=false;runtimeState='error';"
            "reconcileVoiceServiceStatus();"
            "assert(badge.value===text.error && badge.classes==='label-danger',"
            "'runtime error falsely healthy');\n"
        )
        badge_run = subprocess.run(
            ["node", "-"], input=badge_script, text=True,
            capture_output=True, check=False,
        )
        check(badge_run.returncode == 0,
              "Voice live service-status display regression: " + badge_run.stderr)
    else:
        print("SKIP: Node.js is unavailable; browser JavaScript syntax was not checked")
    check("if (button.prop('disabled') || voiceMutationPending ||" in view and
          view.count("voiceApplyNeedsReview) return;") == 2 and
          "voiceMutationPending = false;\n            reconcileVoiceServiceStatus();" in view and
          "reconcileVoiceMutationControls();" in view,
          "Both Voice Config writers must share pending/review exclusion")
    check("voiceRuntimeAligned()" in view and
          "!voiceProfilesVerified(reply)" in view and
          "unverified ? 'unverified-profiles' : reportedState" in view and
          "showVoiceProfileObservations(unverified ? null : reply)" in view and
          "voiceControlPending" not in view and
          "voiceInspectionState = null" in view and
          "voiceMutationPending = true" in view and
          "refreshVoiceHealthSettled().always(function ()" in view and
          "reconcileVoiceServiceStatus()" in view,
          "Voice Apply preserves its two-witness health gate")
    # Both read-only inspector and GUI must expose the same verified,
    # per-profile IPFW rule identity. Counters may be unavailable on FreeBSD
    # but must never be fabricated or rounded in browser JavaScript.
    check("$seenRules = []" in status_php and
          "isset($seenRules[$rule])" in status_php and
          "$status['rule'] = $rule" in status_php and
          "['rule_packets', 'rule_bytes']" in status_php and
          "$value <= 9007199254740991" in status_php and
          "voiceRule: 'Правило IPFW'" in view and
          "voiceRule: 'IPFW rule'" in view and
          "voicePackets: 'Пакеты'" in view and
          "voiceBytes: 'Bytes'" in view and
          "Number.isSafeInteger(profile.rule_packets)" in view and
          "Number.isSafeInteger(profile.rule_bytes)" in view and
          "reply.state === 'stopped'" in view and
          "Number.isInteger(profile.rule)" in view,
          "Voice GUI must display only verified native IPFW rules and safe counters")
    # Read-only runtime observations always occupy the same block beneath
    # each checkbox, regardless of native OPNsense full-help or per-field
    # help visibility. The original help div and field IDs remain intact.
    observation_css = view.split(
        "#frm_VoiceSettings tr.voice-profile-checkbox-row > td:nth-child(2) > .voice-profile-observation {", 1
    )[-1].split("}", 1)[0]
    check("cell.closest('tr').addClass('voice-profile-checkbox-row')" in view and
          "cell.children('.voice-profile-observation')" in view and
          ".insertAfter(input)" in view and
          "var help = $(input).closest('tr').find('.help-block')" not in view and
          "display: block;" in observation_css and
          "margin: 10px 0 8px;" in observation_css and
          "max-width: 100%;" in observation_css and
          "display: inline-block;" not in observation_css and
          ":has(> div[data-for" not in view,
          "Voice observation must remain below the checkbox with help ON or OFF")
    # The optional OFF-only draft save remains separate from the real
    # ON/OFF native Apply; no form identity or Apply behavior changes.
    check('id="voiceSaveDraft"' in view and
          "$('#voiceSaveDraft').on('click'" in view and
          "'/api/zapret/voice/saveDraft'" in view,
          "Voice UI must expose the real inactive-draft save action")
    check("public function saveDraftAction()" in status_php and
          "serializeToConfig(false, true)" in status_php and
          "'requires_review' => true, 'validations'" in status_php and
          "VoiceSettingsSnapshot::digest($model->getNodes())" in status_php,
          "Voice draft must persist using the native model and fresh snapshot")
    check("Save inactive draft requires all Voice services OFF; use Apply to change active profiles" in status_php and
          "Применение голоса пока недоступно" not in view and
          "Для изменения активных профилей используйте «Применить»" in view and
          "Native Voice ON still needs the shared IPFW cutover" not in view and
          "'applied' => false" in status_php and
          "throwReadOnly()" in status_php,
          "Voice draft cannot claim activation or bypass write privileges")
    # The approved Voice GUI stays unchanged. Its existing Apply action
    # now calls the ONE native Strategies/Voice transaction under original
    # FD9, including ON. The release installer stays on Strategies.
    check("ipfwStopped:" in view and
          "state === 'stopped' ? text.ipfwStopped" in view and
          "'ready', 'stopped', 'uninitialized'" in status_php,
          "Committed common Stop must show neutral stopped IPFW, not failure")
    check('id="voiceApply"' in view and
          "$('#voiceApply').on('click'" in view and
          "'/api/zapret/voice/apply'" in view,
          "Unchanged Voice Apply must remain wired to its own API")
    # The same existing button must truthfully expose ON/OFF Apply. A
    # configd timeout is not an invitation to repeat a possibly live writer.
    check("$('#voiceApply').text(text.apply)" in view and
          "voiceApplyNeedsReview = true" in view and
          "reply.requires_review === true" in view and
          "timeout: 630000" in view and
          "text.applyReview" in view and
          "Apply inactive settings" not in view and
          "Voice activation remains unavailable" not in view,
          "Voice Apply must show real ON/OFF semantics and block uncertain retries")
    check("SharedApplyEnvelope::encode('voice'" in status_php and
          "'zapret shared_apply'" in status_php and
          "configdpRun(" in status_php and
          "applied-id=" in status_php and
          "throwReadOnly()" in status_php and
          "configdRun('zapret reconfigure'" not in status_php,
          "Voice ON/OFF Apply must call one native FD9 Config/runtime transaction")
    check('id="voiceValidate"' in view and
          "'/api/zapret/voice/validate'" in view,
          "Voice validation control must remain usable")
    check('"/api/zapret/settings/apply"' not in view and
          "'/api/zapret/service/install'" not in view,
          "Voice must not accidentally reuse Strategies Apply or the installer")
    print("PASS: native Voice localization and shared Apply without release installer")

if __name__ == "__main__":
    main()

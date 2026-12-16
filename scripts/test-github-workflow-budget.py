#!/usr/bin/env python3
"""Hard PR/VM fan-out budget: offline, zero-network GitHub policy regression."""
from pathlib import Path
import re
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MIGRATED_NATIVE = (
    'stage2-configd-worker-readonly.yml',
    'stage2-native-production-build.yml',
    'stage2-original-old-fd9-nonrecursive.yml',
    'stage2-real-firmware-unlock-bypass.yml',
    'stage2-real-held-fd9-native-pkg.yml',
    'stage2-real-native-boot-syshook.yml',
    'stage2-real-native-clean-install.yml',
    'stage2-real-native-force-reinstall.yml',
    'stage2-real-native-locked-unsafe-owner.yml',
    'stage2-real-native-running-upgrade.yml',
    'stage2-real-native-shared-voice.yml',
    'stage2-real-native-stopped-upgrade.yml',
    'stage2-real-native-unsafe-owner-replacement.yml',
    'stage2-real-native-voice-http.yml',
    'stage5-native-browser-wan.yml',
    'stage5-native-cross-clean-running.yml',
    'stage5-native-real-shared-voice-reboot.yml',
    'stage5-native-running-voice.yml',
    'stage5-native-single-artifact.yml',
)
CONCURRENCY_GROUP = ('group: ${{ github.workflow }}-${{ github.event_name }}-'
                     '${{ github.event.pull_request.number || github.run_id }}')
CANCEL = "cancel-in-progress: ${{ github.event_name == 'pull_request' }}"


def normalize_revision(contents):
    return re.sub(r'(?m)^(PLUGIN_REVISION=)[ \t]*\d+[ \t]*$',
                  r'\1 __REVISION__', contents)


class BudgetContracts(unittest.TestCase):
    def test_pr_signed_curl_cache_producer_and_consumers(self):
        """Only the existing central successful native build saves PR cache."""
        workflows = ROOT / '.github/workflows'
        trusted = "github.event_name == 'pull_request' && github.event.pull_request.head.repo.full_name == github.repository"
        key = "signed-private-curl-v2-${{ hashFiles('compatibility.json') }}"
        def extract(path, name):
            body = (workflows / path).read_text()
            match = re.search(r'(?ms)^  ' + re.escape(name) + r':\n.*?(?=^  [A-Za-z0-9_-]+:\n|\Z)', body)
            self.assertIsNotNone(match, (path, name))
            return match.group(0)
        central = extract('ci.yml', 'package')
        targets = {'g03-native-disposable-first-install.yml': ['native-g03'], 'g06-native-fault-rollback.yml': ['native-g06-fault'], 'g06-native-shared-voice.yml': ['native-g06'], 'g08-native-prestart-lab.yml': ['native-g08'], 'g09-native-stage60.yml': ['native-g09'], 'native-owner79-bootstrap.yml': ['native'], 'owner-p0-protected-rescue.yml': ['native'], 'p5b2b-native-preview.yml': ['native'], 'p5c-native-preview.yml': ['native'], 's10-retired-auto-found-native.yml': ['native'], 'stage2-real-native-force-reinstall.yml': ['same-version-reinstall'], 'stage5-native-browser-wan.yml': ['genuine-installed-browser-wan'], 'stage5-native-cross-clean-running.yml': ['build-and-verify-clean-install'], 'stage5-native-running-voice.yml': ['one-native-sha-live-voice'], 'tz6v4-schema3-native-lifecycle.yml': ['native', 'native-stopped-list'], 'tz6v5-s04c-native-inventory.yml': ['cold', 'hot'], 'tz6v5-s05c1-plain-fd9-native.yml': ['hot', 'cold'],
                   'protected-native-pkg-update.yml': ['native'],
                   'stage2-native-production-build.yml': ['official-native-product-build'],
                   'tz6v5-s05b2a-native-real-exit.yml': ['original_late_exit'],
                   'tz6v5-s03e3j-auto-stage20-sample.yml': ['native'],
                   'stage2-real-held-fd9-native-pkg.yml': ['real-held-fd9'],
                   'stage2-real-firmware-unlock-bypass.yml': ['native-configd-unlock'],
                   'g05-native-disposable-wan-only.yml': ['native-g05'],
                   'g04-native-disposable-config-init.yml': ['native-g04']}
        for path, names in targets.items():
            for name in names:
                with self.subTest(path=path, job=name):
                    body = extract(path, name)
                    self.assertIn(trusted, body)
                    self.assertIn('actions/cache/restore@caa296126883cff596d87d8935842f9db880ef25', body)
                    self.assertIn('key: ' + key, body)
                    self.assertIn('export ZAPRET2_CURL_CI_CACHE=1', body)
                    self.assertLess(body.index('actions/cache/restore@'), body.index('vmactions/opnsense-vm@'))
                    self.assertNotIn('restore-keys:', body)
                    # No new PR cache publishers on native consumer lanes.
                    if path != 'tz6v4-schema3-native-lifecycle.yml':
                        self.assertNotIn('actions/cache/save@', body)
        self.assertIn('curl_cache_pinned', central)
        self.assertIn(trusted, central)
        self.assertIn('actions/cache/restore@caa296126883cff596d87d8935842f9db880ef25', central)
        self.assertIn('key: ' + key, central)
        self.assertIn('export ZAPRET2_CURL_CI_CACHE=1', central)
        self.assertIn('copyback: true', central)
        self.assertIn('actions/cache/save@caa296126883cff596d87d8935842f9db880ef25', central)
        self.assertNotIn('restore-keys:', central)
        self.assertLess(central.index('Verify real native package hook bodies'), central.index('Verify qualified signed curl archive before PR cache save'))
        self.assertLess(central.index('Verify qualified signed curl archive before PR cache save'), central.index('actions/cache/save@'))
        self.assertIn("steps.curl-cache.outputs.cache-hit != 'true'", central)
        self.assertNotIn('always()', central)
        self.assertNotIn('continue-on-error:', central)

    def test_pr_signed_curl_cache_save_checks_actual_archive_and_build_receipt(self):
        workflow = (ROOT / '.github/workflows/ci.yml').read_text()
        match = re.search(r"(?ms)^      - name: Verify qualified signed curl archive before PR cache save\n.*?^          python3 - <<'PY'\n(.*?)^          PY\n", workflow)
        self.assertIsNotNone(match)
        import textwrap
        validator = textwrap.dedent(match.group(1))
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            payload = b'fixture archive'
            sha = hashlib.sha256(payload).hexdigest()
            lock = {"selection":"pinned", "source_pkg_sha256":sha, "elf_sha256":"a"*64,
                    "chrome_profile":"chrome152", "version":"2.3.2", "abi":"FreeBSD:15:amd64"}
            (base / 'compatibility.json').write_text(json.dumps({'private_curl_impersonate':lock}))
            (base / 'dist').mkdir()
            receipt = {"status":"PASS_OFFICIAL_NATIVE_BUILD_SOURCE_ONLY", "project_sha":"b"*40,
                       "private_release_source_lock_verified":True, "private_signed_source_sha256":sha,
                       "private_elf_sha256":lock['elf_sha256'], "private_chrome_profile":lock['chrome_profile'],
                       "private_source_version":lock['version'], "target_abi":lock['abi']}
            rp = base / 'dist/native-build-evidence.json'
            rp.write_text(json.dumps(receipt))
            cache = base / '.ci-private-curl-cache/All'
            cache.mkdir(parents=True)
            archive = cache / 'curl-impersonate-2.3.2.pkg'
            archive.write_bytes(payload)
            env = dict(os.environ, EXPECTED_HEAD='b'*40)
            def run(ok):
                out = subprocess.run([sys.executable, '-c', validator], cwd=td, env=env,
                                     capture_output=True, text=True, timeout=5)
                self.assertEqual(out.returncode == 0, ok, out.stdout+out.stderr)
            run(True)
            archive.write_bytes(b'changed'); run(False)
            archive.write_bytes(payload)
            (cache / 'extra').write_bytes(b'extra'); run(False); (cache / 'extra').unlink()
            (cache / 'alias').symlink_to(archive); run(False); (cache / 'alias').unlink()
            receipt['project_sha'] = 'c'*40; rp.write_text(json.dumps(receipt)); run(False)
            receipt['project_sha'] = 'b'*40; receipt['private_release_source_lock_verified'] = False
            rp.write_text(json.dumps(receipt)); run(False)

    def test_docs_only_pr_and_main_skip_external_stage0_inventory(self):
        workflow = (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8')
        match = re.search(r'(?ms)^  stage0-source-audit:\n(.*?)(?=^  [a-z][\w-]+:\n|\Z)', workflow)
        self.assertIsNotNone(match)
        stage0 = match.group(1)
        self.assertIn("if: ${{ github.event_name == 'workflow_dispatch' || needs.changes.outputs.docs_only != 'true' }}", stage0)
        self.assertNotIn("github.event_name != 'pull_request'", stage0)
        self.assertIn('docs_only: ${{ steps.paths.outputs.docs_only }}', workflow)
        self.assertIn('changed=$(git diff --name-only', workflow)
        self.assertIn('old_makefile=$(git show', workflow)
        self.assertIn('new_makefile=$(git show', workflow)

    def test_only_metadata_bump_is_nonsemantic(self):
        base = 'PLUGIN_NAME= zapret2-restyle\nPLUGIN_REVISION=    2\nPLUGIN_DEPENDS= python\n'
        bumped = base.replace('REVISION=    2', 'REVISION=    3')
        semantic = bumped.replace('DEPENDS= python', 'DEPENDS= python git')
        self.assertEqual(normalize_revision(base), normalize_revision(bumped))
        self.assertNotEqual(normalize_revision(base), normalize_revision(semantic))

    def test_all_native_vm_workflows_omit_version_only_makefile_trigger(self):
        found = list((ROOT / '.github/workflows').glob('*.yml'))
        self.assertGreaterEqual(len(found), 50)
        for path in found:
            content = path.read_text(encoding='utf-8')
            if 'vmactions/opnsense-vm' not in content and 'vmactions/freebsd-vm' not in content:
                continue
            self.assertNotRegex(content, r'(?m)^      - Makefile\s*$',
                                f'{path.name}: broad VM triggered by every revision')
            for trigger in ('.github/workflows/ci.yml',
                            '.github/workflows/release.yml'):
                self.assertNotRegex(content, rf'(?m)^      - {re.escape(trigger)}\s*$',
                                    f'{path.name}: CI-only YAML triggered native VM')

    def test_all_19_expensive_migrated_workflows_have_pr_safe_concurrency(self):
        self.assertEqual(len(MIGRATED_NATIVE), len(set(MIGRATED_NATIVE)))
        self.assertEqual(len(MIGRATED_NATIVE), 19)
        for name in MIGRATED_NATIVE:
            body = (ROOT / '.github/workflows' / name).read_text(encoding='utf-8')
            self.assertIn('  pull_request:', body, name)
            self.assertIn(CONCURRENCY_GROUP, body, name)
            self.assertIn(CANCEL, body, name)
            self.assertNotRegex(body, r'(?m)^      - Makefile\s*$', name)

    def test_native_workflow_yaml_change_does_not_self_trigger_vm(self):
        # Workflow YAML is checked by this fast PR gate; native replay is manual.
        for name in MIGRATED_NATIVE:
            body = (ROOT / '.github/workflows' / name).read_text(encoding='utf-8')
            self.assertNotIn('      - .github/workflows/' + name, body, name)

    def test_core_ci_retains_exact_revision_only_semantic_classifier(self):
        body = (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8')
        for term in ('old_makefile=$(git show', 'new_makefile=$(git show',
                     'classified_changed', 'if [[ "${old_makefile}" == "${new_makefile}" ]]'):
            self.assertIn(term, body)
        self.assertIn('cancel-in-progress: ${{ github.event_name ==', body)

    def test_central_ci_legacy_vm_requires_its_own_file_scope(self):
        """A broad src/ or package=True must not awaken frozen historical VMs."""
        body = (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8')
        scoped = {
            'stage0-package-baseline': 'stage0_archive_baseline',
            'stage0-historical-hook-fd9': 'stage0_historical_fd9',
            'stage0-real-pkg-scheduler': 'stage0_pkg_scheduler',
            'stage0-private-elf-native-runtime': 'stage0_private_elf',
            'native-ipfw-table': 'native_wan_process',
        }
        for name, selector in scoped.items():
            match = re.search(
                rf'(?ms)^  {re.escape(name)}:\n(.*?)(?=^  [a-z][\w-]+:\n|\Z)', body)
            self.assertIsNotNone(match, f'missing CI job: {name}')
            gate = match.group(1).split('    steps:\n', 1)[0]
            self.assertIn(f"needs.changes.outputs.{selector} == 'true'", gate, name)
            self.assertNotIn("needs.changes.outputs.package == 'true'", gate, name)
            self.assertIn("github.event_name == 'workflow_dispatch'", gate, name)

    def test_native_ipfw_producer_routes_to_existing_real_kernel_witness(self):
        """An adapter error-code change cannot silently skip the native fault test."""
        body = (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8')
        gate = body.split('          native_wan_process=false\n', 1)[1].split(
            '          stage0_private_elf=false\n', 1)[0]
        self.assertIn(
            'src/opnsense/scripts/OPNsense/Zapret/backend/voice_ipfw_adapter[.]py',
            gate,
        )
        self.assertIn(
            'src/opnsense/scripts/OPNsense/Zapret/backend/firewall[.]sh',
            gate,
        )
        self.assertIn(
            'src/opnsense/scripts/OPNsense/Zapret/backend/apply_runtime[.]sh',
            gate,
        )
        self.assertIn('native_wan_process=true', gate)
        self.assertIn(
            "needs.changes.outputs.native_wan_process == 'true'",
            body.split('  native-ipfw-table:\n', 1)[1].split('    steps:\n', 1)[0],
        )

    def test_ci_only_edit_never_requires_expensive_plugin_package(self):
        body = (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8')
        classifier = body.split('          package=false\n', 1)[1].split(
            '          # Native engine Exclude proof', 1)[0]
        self.assertNotIn('.github/workflows/ci', classifier,
                         'CI workflow change is policy-only, not packaged source')
        self.assertIn('src/', classifier, 'real packaged source must remain qualified')
        self.assertIn('old_makefile=$(git show', body)
        self.assertIn('new_makefile=$(git show', body)

    def test_long_strategy_lab_matrix_is_changed_scope_or_manual_only(self):
        body = (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8')
        self.assertIn('strategy_lab: ${{ steps.paths.outputs.strategy_lab }}', body)
        self.assertRegex(body, r'(?m)^      - name: Test Strategy Lab corrective matrix\n'
                               r'        if: .*needs\.changes\.outputs\.strategy_lab ==')
        self.assertIn('strategy_lab=false', body)
        self.assertIn('scripts/test-strategy-lab-', body)

    def test_global_exclusion_regression_uses_scoped_native_not_s3_campaign(self):
        for name in ('stage5-native-running-voice.yml',
                     'stage5-native-cross-clean-running.yml'):
            text = (ROOT / '.github/workflows' / name).read_text()
            self.assertNotIn('      - scripts/test-global-exclusions.py', text)
            self.assertIn('  workflow_dispatch:', text)
        self.assertIn('python3.13 scripts/test-global-exclusions.py',
                      (ROOT / '.github/workflows/ci.yml').read_text())
        self.assertIn('      - src/opnsense/scripts/OPNsense/Zapret/backend/global_exclusions.py',
                      (ROOT / '.github/workflows/p0-native-auto-observer.yml').read_text())

    def test_package_provider_checks_do_not_replay_historical_cutover_guests(self):
        for path in (ROOT / '.github/workflows').glob('*.yml'):
            text = path.read_text()
            if 'vmactions/' not in text:
                continue
            # The current central CI owns real archive/provider qualification;
            # do not rebuild it in ten historical lifecycle campaigns as well.
            self.assertNotIn('      - scripts/native-opnsense-package.py', text, path.name)
            self.assertNotIn('      - scripts/test-native-opnsense-package.py', text, path.name)
        for name in ('stage2-real-native-running-upgrade.yml',
                     'stage2-real-native-unsafe-owner-replacement.yml'):
            text = (ROOT / '.github/workflows' / name).read_text()
            self.assertIn('  workflow_dispatch:', text)
            self.assertIn('      - scripts/stage2-opnsense-real-native-clean-install.py', text)
        self.assertIn('scripts/native-opnsense-package\\.py$',
                      (ROOT / '.github/workflows/ci.yml').read_text())

    def test_frozen_native_cutover_witnesses_are_exact_manual_replays(self):
        historical = {
            'stage2-opnsense-native-provider-preflight.yml':
                '1578b1383386d7c79e217c791c0c3d7ce2d7d0fa',
            'stage2-opnsense-native-private-source.yml':
                'f4cad48989a5f04bc9935b38ae15ead205bddda7',
        }
        for name, sha in historical.items():
            body = (ROOT / '.github/workflows' / name).read_text()
            self.assertIn('  workflow_dispatch:', body, name)
            self.assertNotIn('  pull_request:', body, name)
            self.assertIn('HISTORICAL_PROJECT_SHA: ' + sha, body, name)
            self.assertIn('ref: ${{ env.HISTORICAL_PROJECT_SHA }}', body, name)
            self.assertIn('ZAPRET2_STAGE0_PROJECT_SHA="${{ env.HISTORICAL_PROJECT_SHA }}"', body, name)
        current = (ROOT / '.github/workflows/ci.yml').read_text()
        for module in ('stage2-opnsense-native-provider-preflight',
                       'stage2-opnsense-native-private-source'):
            self.assertIn('scripts/' + module + r'\.py$', current)
        self.assertIn('sh scripts/build-pkg.sh', current)

    def test_lab_fixture_change_only_uses_scoped_lab_ci_not_both_stage5_s3(self):
        # GH-069: a changed mock-backed Lab e2e fixture belongs to the fast
        # corrective matrix, NOT two unrelated S3 guests that fetch the
        # 73-resource GitHub catalog over and over.
        ci = (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8')
        self.assertIn('scripts/test-strategy-lab-', ci)
        self.assertIn('run: sh scripts/test-strategy-lab-corrective-matrix.sh', ci)
        for name in ('stage5-native-running-voice.yml',
                     'stage5-native-cross-clean-running.yml'):
            body = (ROOT / '.github/workflows' / name).read_text(encoding='utf-8')
            self.assertNotIn('      - scripts/test-strategy-lab-e2e.sh', body,
                             name + ': unrelated S3 network fanout on Lab fixture')
            self.assertIn('  workflow_dispatch:', body,
                          name + ': S3 must remain manually invocable')
            self.assertIn('      - scripts/stage5-native-running-voice-artifact.py',
                          body, name + ': real Stage5 changes must still trigger S3')

    def test_stage0_audit_and_g03_do_not_double_trigger_every_pr(self):
        archive = (ROOT / '.github/workflows/stage0-audit-closure.yml').read_text(
            encoding='utf-8').split('permissions:', 1)[0]
        for broad in ('      - Makefile', '      - docs/START_HERE.md',
                      '      - docs/PROJECT_STATE.md', '      - docs/ROADMAP.md'):
            self.assertNotIn(broad, archive)
        g03 = (ROOT / '.github/workflows/g03-native-disposable-first-install.yml').read_text(
            encoding='utf-8').split('permissions:', 1)[0]
        self.assertIn('  pull_request:', g03)
        self.assertNotIn('  push:', g03,
                         'same branch must not produce duplicate push/PR preflight jobs')

    def test_stage5_g03_fixture_pr_qualification_is_not_repeated_on_main(self):
        body = (ROOT / '.github/workflows/stage5-native-cross-clean-running.yml').read_text(encoding='utf-8')
        push, pr = body.split('  pull_request:', 1)
        for path in ('scripts/stage2-opnsense-g03-first-install.py',
                     'scripts/stage2-opnsense-g03-native-prepared.py',
                     'scripts/stage2-opnsense-g03-native-prepared.php'):
            self.assertNotIn('      - ' + path, push)
            self.assertIn('      - ' + path, pr)
        self.assertIn('  workflow_dispatch:', pr)

    def test_g03_native_setup_gate_rejects_only_help_exemption(self):
        workflow = (ROOT / '.github/workflows/g03-native-disposable-first-install.yml').read_text(
            encoding='utf-8')
        scope = (ROOT / 'scripts/g03_native_scope.py').read_text(encoding='utf-8')
        self.assertIn('  scope-g03:', workflow)
        self.assertIn('needs: [fast-g03, scope-g03]', workflow)
        self.assertIn("if: needs.scope-g03.outputs.native_required == 'true'", workflow)
        self.assertIn('python3 scripts/g03_native_scope.py --self-test', workflow)
        self.assertIn('python3 scripts/g03_native_scope.py --classify', workflow)
        self.assertIn('fetch-depth: 0', workflow)
        self.assertIn('G03_BASE_SHA:', workflow)
        self.assertIn('G03_HEAD_SHA:', workflow)
        self.assertIn('SETUP_PATHS & changed', scope)
        self.assertIn('return without_help(base_view) != without_help(head_view)', scope)
        self.assertIn('assert native_required({VIEW}, base, updated.replace("setup();", "changedSetup();"))', scope)
        self.assertIn('assert not native_required({VIEW}, base, updated)', scope)

    def test_extra_inventory_test_changes_do_not_launch_historical_running_vms(self):
        # GH-067/GH-071: a Python cache *test* change is S0/S1, whereas a
        # change to the actual installed cache code may justify native S3.
        for name in ('stage5-native-cross-clean-running.yml',
                     'stage5-native-running-voice.yml'):
            text = (ROOT / '.github/workflows' / name).read_text(encoding='utf-8')
            trigger = text.split('permissions:', 1)[0]
            self.assertNotIn('      - scripts/test-extra-resources-inventory-cache.py',
                             trigger, name)
            self.assertEqual(
                trigger.count('      - src/opnsense/scripts/OPNsense/Zapret/'
                              'extra_resources_inventory_cache.py'), 2, name)
            self.assertIn('cancel-in-progress:', text, name)

    def test_watchdog_hourly_fallback_and_ci_event(self):
        body = (ROOT / '.github/workflows/pr-completion-watchdog.yml').read_text(encoding='utf-8')
        self.assertIn("cron: '7 * * * *'", body)
        self.assertIn('workflow_run:', body)
        self.assertIn('cancel-in-progress: false', body)
        self.assertNotIn("cron: '7,17,27,37,47,57 * * * *'", body)

    def test_native_browser_p3_stays_bounded_and_preserves_native_evidence(self):
        # GH-071: UI smoke must not implicitly rebuild old RUNNING systems.
        # DNS/hypervisor outages must fail before an expensive guest launch.
        workflow = (ROOT / '.github/workflows/stage5-native-browser-wan.yml').read_text(
            encoding='utf-8')
        match = re.search(r'(?m)^    timeout-minutes: (\d+)\s*$', workflow)
        self.assertIsNotNone(match, 'native UI job must have an explicit budget')
        self.assertLessEqual(int(match.group(1)), 15)
        self.assertIn('cache-after-prepare: true', workflow)
        self.assertNotIn('disable-cache: true', workflow)
        self.assertIn('Fail early if host DNS cannot install QEMU', workflow)
        self.assertIn('timeout 8 getent ahostsv4', workflow)
        self.assertLess(workflow.index('Fail early if host DNS cannot install QEMU'),
                        workflow.index('uses: vmactions/opnsense-vm@'))
        self.assertIn('stage2-opnsense-real-native-clean-install.py', workflow)
        self.assertNotIn('stage2-opnsense-real-native-running-upgrade.py', workflow)
        for real_check in ('scripts/stage5-browser-wan.py --browser',
                           'scripts/stage5-browser-wan.py --native-confirm',
                           'scripts/p3-browser-i18n.py --en-browser',
                           'scripts/p3-browser-i18n.py --ru-browser'):
            self.assertIn(real_check, workflow)

    def test_user_journey_first_and_full_matrix_only_for_critical_scope(self):
        """A policy-only or UI edit must not launch both historical matrices."""
        ci = (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8')
        scope = (ROOT / 'scripts/ci_owner_journey_scope.py').read_text(encoding='utf-8')
        self.assertIn('name: Fast affected user-path contracts', ci)
        self.assertIn('timeout-minutes: 5', ci)
        self.assertIn('php scripts/test-python-owned-model-validation.php', ci)
        self.assertIn('php scripts/test-shared-apply-envelope.php', ci)
        self.assertIn('php scripts/test-owner-p6-large-domains.php', ci)
        self.assertIn('python3.13 scripts/test-owner-p6-list-ui.py', ci)
        self.assertIn('python3 scripts/ci_owner_journey_scope.py --self-test', ci)
        for job in ('voice-contract', 'validate'):
            match = re.search(rf'(?ms)^  {job}:\n(.*?)(?=^  [a-z][\w-]+:\n|\Z)', ci)
            self.assertIsNotNone(match, job)
            header = match.group(1).split('    steps:\n', 1)[0]
            self.assertIn('needs: [changes, journey]', header, job)
            self.assertIn("needs.changes.outputs.full_matrix == 'true'", header, job)
        package = re.search(r'(?ms)^  package:\n(.*?)(?=^  [a-z][\w-]+:\n|\Z)', ci)
        self.assertIsNotNone(package)
        self.assertIn('needs: [changes, journey]', package.group(1).split('    steps:\n', 1)[0])
        self.assertIn('CRITICAL_FLOW', scope)
        self.assertIn("API + 'SharedApplyEnvelope.php'", scope)
        self.assertIn("FORM + 'models/OPNsense/Zapret/Zapret.xml'", scope)
        self.assertIn('full_matrix = True', scope)
        self.assertIn("path.startswith('docs/')", scope)

    def test_journey_parallel_partition_and_fail_closed_aggregate(self):
        import ast
        import os
        import subprocess
        ci = (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8')
        jobs = {}
        for name in ('journey-core', 'journey-p2e', 'journey-producer', 'journey-owner', 'journey'):
            match = re.search(rf'(?ms)^  {name}:\n(.*?)(?=^  [a-z][\w-]+:\n|\Z)', ci)
            self.assertIsNotNone(match, name)
            jobs[name] = match.group(1)
            self.assertIn('timeout-minutes: 5', jobs[name])
            if name != 'journey':
                self.assertIn('needs: changes', jobs[name])
        self.assertIn("shard: ['0/3', '1/3', '2/3']", jobs['journey-p2e'])
        self.assertIn('fail-fast: false', jobs['journey-p2e'])
        self.assertIn('max-parallel: 3', jobs['journey-p2e'])
        self.assertIn('--ci-shard', jobs['journey-p2e'])
        self.assertIn("needs.changes.outputs.owner_flow == 'true'", jobs['journey-owner'])
        self.assertIn('always() && needs.changes.result', jobs['journey'])
        self.assertIn('needs: [changes, journey-core, journey-p2e, journey-producer, journey-owner]', jobs['journey'])
        source = (ROOT / 'scripts/test-p2e-original-shared-build.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        function = next(x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == 'ci_shard_names')
        klass = next(x for x in tree.body if isinstance(x, ast.ClassDef) and x.name == 'OriginalSharedGeneration')
        names = [x.name for x in klass.body if isinstance(x, ast.FunctionDef) and x.name.startswith('test_')]
        scope = {}
        exec(compile(ast.Module(body=[function], type_ignores=[]), '<partition>', 'exec'), scope)
        partition = scope['ci_shard_names']
        groups = [partition(names, f'{i}/3') for i in range(3)]
        self.assertEqual(sorted(sum(groups, [])), sorted(names))
        self.assertEqual(len(set(sum(groups, []))), len(names))
        self.assertLessEqual(max(map(len, groups)) - min(map(len, groups)), 1)
        self.assertEqual(groups, [partition(list(reversed(names)), f'{i}/3') for i in range(3)])
        for bad in ('', '3/3', '0/2', '00/3', 'native'):
            with self.assertRaises(ValueError):
                partition(names, bad)
        guard = jobs['journey'].split('        run: |\n', 1)[1]
        guard = '\n'.join(line[10:] for line in guard.splitlines() if line.strip())
        for field in ('CORE', 'P2E', 'PRODUCER'):
            self.assertIn('test "$' + field + '" = success', guard)
        for owner_scope, expected in (('true', 'success'), ('false', 'skipped')):
            good = dict(CORE='success', P2E='success', PRODUCER='success', OWNER_SCOPE=owner_scope, OWNER=expected)
            self.assertEqual(subprocess.run(['sh', '-c', guard], env={**os.environ, **good}).returncode, 0)
            for field in ('CORE', 'P2E', 'PRODUCER', 'OWNER'):
                for bad in ('failure', 'cancelled', 'skipped', 'success', ''):
                    if bad == good[field]:
                        continue
                    env = {**os.environ, **good, field: bad}
                    self.assertNotEqual(subprocess.run(['sh', '-c', guard], env=env).returncode, 0)
        self.assertNotEqual(subprocess.run(['sh', '-c', guard],
            env={**os.environ, 'CORE':'success', 'P2E':'success', 'PRODUCER':'success',
                 'OWNER_SCOPE':'unknown', 'OWNER':'skipped'}).returncode, 0)

    def test_new_changing_path_router_is_fail_closed_and_offline(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'ci_owner_journey_scope',
            ROOT / 'scripts/ci_owner_journey_scope.py'
        )
        self.assertIsNotNone(spec)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.self_test()
        self.assertTrue(module.classify(
            ['src/opnsense/scripts/OPNsense/Zapret/new_unknown_runtime.py']
        )['full_matrix'])
        self.assertFalse(module.classify(
            ['docs/verification/owner-p6-readonly-probe.py']
        )['full_matrix'])

    def test_testing_package_delivery_only_native_on_intentional_dispatch(self):
        """GH-067/072: publisher-rule-only PR never consumes an OPNsense VM."""
        wf = (ROOT / '.github/workflows/testing-package-delivery-ci.yml').read_text(
            encoding='utf-8')
        self.assertIn('  workflow_dispatch:', wf)
        self.assertIn('  pull_request:', wf)
        pkg = re.search(r'(?ms)^  package:\n(.*?)(?=^  [a-z][\w-]+:\n|\Z)', wf)
        self.assertIsNotNone(pkg)
        header = pkg.group(1).split('    steps:\n', 1)[0]
        self.assertIn("if: ${{ github.event_name == 'workflow_dispatch' }}", header)
        self.assertIn('vmactions/opnsense-vm@', pkg.group(1))
        gov = re.search(r'(?ms)^  governance:\n(.*?)(?=^  [a-z][\w-]+:\n|\Z)', wf)
        self.assertIsNotNone(gov)
        self.assertIn('scripts/test-github-branch-hygiene.sh', gov.group(1))

    def test_native_execution_rule_is_canonical_not_just_p3_notes(self):
        rulebook = (ROOT / 'docs/TESTING_RULES.md').read_text(encoding='utf-8')
        agents = (ROOT / 'AGENTS.md').read_text(encoding='utf-8')
        self.assertRegex(rulebook, r'(?m)^GH-071\. \*\*Native-test placement')
        for required in ('pre-provisioned KVM', 'infrastructure failure / NOT TESTED',
                         'owner-live acceptance', 'GitHub-hosted runner',
                         'Cache reusable verified base images'):
            self.assertIn(required, rulebook)
        self.assertIn('GH-071', agents)

    def test_canonical_rules_and_pr_gate_are_mandatory(self):
        rules = ((ROOT / 'docs/GITHUB_PUBLICATION.md').read_text(encoding='utf-8') + '\n' +
                 (ROOT / 'docs/TESTING_RULES.md').read_text(encoding='utf-8'))
        for identifier in range(66, 73):
            self.assertRegex(rules, rf'(?m)^GH-{identifier:03d}\. ')
        self.assertIn('Четыре уровня S0–S3 не означают четырёх', rules)
        self.assertIn('Центральная CI', rules)
        testing = (ROOT / 'docs/TESTING_RULES.md').read_text(encoding='utf-8')
        for risk in ('R0 —', 'R1 —', 'R2 —', 'R3 —'):
            self.assertIn(risk, testing)
        planning = (ROOT / 'docs/DEVELOPMENT_PLANNING.md').read_text(encoding='utf-8')
        self.assertIn('Functional-block principle', planning)
        gate = (ROOT / '.github/workflows/pr-title.yml').read_text(encoding='utf-8')
        self.assertIn('python3 scripts/test-github-workflow-budget.py', gate)


if __name__ == '__main__':
    unittest.main(verbosity=2)

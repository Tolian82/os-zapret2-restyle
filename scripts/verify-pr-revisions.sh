#!/usr/bin/env bash
set -euo pipefail
if (( $# != 3 )); then echo "Usage: verify-pr-revisions.sh BASE HEAD TITLE" >&2; exit 64; fi
BASE_SHA="$1"; HEAD_SHA="$2"; PR_TITLE="$3"
version_at() { git show "$1:VERSION" | tr -d '[:space:]'; }
revision_at() { git show "$1:Makefile" | sed -n 's/^PLUGIN_REVISION=[[:space:]]*//p' | head -1; }
identity_at() {
  local version revision
  version="$(version_at "$1")"; revision="$(revision_at "$1")"
  [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && "$revision" =~ ^(0|[1-9][0-9]*)$ ]] || {
    echo "Invalid version/revision at $1" >&2; return 1;
  }
  printf 'v%s_%s' "$version" "$revision"
}
marker_at() { git cat-file -e "$1:.github/REVISION_GUARD" 2>/dev/null; }
# Immutable history boundary of Draft PR #328. The old development chain
# predates consistent title/revision policy and cannot be rewritten under
# GH-014. Pin its EXACT commit SHA: rewriting or inserting an ancestor
# changes this commit ID and invalidates the bounded grandfathering.
# Any commit after the pinned tip is validated without exception. Other PRs
# lacking this exact ancestry are validated from BASE, with no bypass.
FROZEN_LEGACY_TIP=a7682c46c4071dfdbd33745f70b0278f05322833
frozen_prefix=0
if git cat-file -e "$FROZEN_LEGACY_TIP^{commit}" 2>/dev/null &&
   git merge-base --is-ancestor "$BASE_SHA" "$FROZEN_LEGACY_TIP" &&
   git merge-base --is-ancestor "$FROZEN_LEGACY_TIP" "$HEAD_SHA"; then
  frozen_prefix=1
fi
# Immutable one-time correction for the exact published _106 sequence:
# the native source and its test were mistakenly titled _106 while the
# immutable commits still carried _105; the immediately following Makefile
# commit performed the required _105 -> _106 bump. Never rebase or force
# push those three objects merely to rename their subjects (GH-014).
# This is NOT a general revision or title bypass: exact SHA, direct parent
# chain, exact changed paths and the package correction are all mandatory.
MISLABELED_SOURCE_106=42397b8b19a13a5efa3d93881e965e162969ecd9
MISLABELED_TEST_106=838372b80687961d1902b74793661903659f112f
CORRECTIVE_REVISION_106=c5c11ed5393042f5ee7b2e475794ab2f3ae8a244
immutable_106_correction=0
if git cat-file -e "$CORRECTIVE_REVISION_106^{commit}" 2>/dev/null &&
   git merge-base --is-ancestor "$CORRECTIVE_REVISION_106" "$HEAD_SHA" &&
   [[ "$(git rev-parse "$MISLABELED_TEST_106^")" == "$MISLABELED_SOURCE_106" ]] &&
   [[ "$(git rev-parse "$CORRECTIVE_REVISION_106^")" == "$MISLABELED_TEST_106" ]] &&
   [[ "$(identity_at "$MISLABELED_SOURCE_106")" == "v0.5.2_105" ]] &&
   [[ "$(identity_at "$MISLABELED_TEST_106")" == "v0.5.2_105" ]] &&
   [[ "$(identity_at "$CORRECTIVE_REVISION_106")" == "v0.5.2_106" ]] &&
   [[ "$(git diff --name-only "$MISLABELED_SOURCE_106^" "$MISLABELED_SOURCE_106")" == "src/opnsense/scripts/OPNsense/Zapret/backend/voice_native_legacy_predecessor_route.py" ]] &&
   [[ "$(git diff --name-only "$MISLABELED_TEST_106^" "$MISLABELED_TEST_106")" == "scripts/test-shared-apply-operation.py" ]] &&
   [[ "$(git diff --name-only "$CORRECTIVE_REVISION_106^" "$CORRECTIVE_REVISION_106")" == "Makefile" ]]; then
  immutable_106_correction=1
fi
# Immutable exact correction for ONE docs-only commit at the _121 tip.
# This commit introduced the owner's release-after-code-completion order and
# fixed two relative documentation links. Its immutable subject accidentally
# starts with "docs:" rather than the required "v0.5.2_121:".
# GH-014 prohibits rewriting this already-pushed object. Never broadly
# accept 'docs:' subjects: bind parent, SHA, identical package revision,
# exact previous message and all six documentation-only paths. All new
# commits, including later docs-only ones, still require versioned subjects.
DOCS_121_SUBJECT=a78658d735e69f2bcc71ecf2e083258a267e9ac6
DOCS_121_PARENT=ed5356712ac1e8d361fbc1b83a15030dbca8b49a
immutable_121_docs_subject=0
if git cat-file -e "$DOCS_121_SUBJECT^{commit}" 2>/dev/null &&
   git merge-base --is-ancestor "$DOCS_121_SUBJECT" "$HEAD_SHA" &&
   [[ "$(git rev-parse "$DOCS_121_SUBJECT^")" == "$DOCS_121_PARENT" ]] &&
   [[ "$(identity_at "$DOCS_121_SUBJECT")" == "v0.5.2_121" ]] &&
   [[ "$(identity_at "$DOCS_121_PARENT")" == "v0.5.2_121" ]] &&
   [[ "$(git show -s --format=%s "$DOCS_121_SUBJECT")" == "docs: Freeze live trial until Voice code completion; fix v0.5.2_121 CI links" ]] &&
   [[ "$(git diff --name-only "$DOCS_121_PARENT" "$DOCS_121_SUBJECT")" == "$(printf '%s\n' docs/PROJECT_STATE.md docs/ROADMAP.md docs/START_HERE.md docs/VOICE_CODE_COMPLETION_GATE.md docs/history/current/v0.5.x.md docs/releases/v0.5.2.md)" ]]; then
  immutable_121_docs_subject=1
fi
# Immutable subjects from the already-pushed S14 Source checkpoints in
# Draft PR #1376. GH-014 forbids rewriting these four exact objects.
# Only their historical subject prefix is excepted; every revision/marker
# check below still runs. SHA, direct parent, tree, subject and unchanged
# candidate must agree; a later commit with the same subject is invalid.
immutable_s14_subject() {
  local parent tree subject
  case "$1" in
    3eae25d43a090ca0832ad28ea4b4f25e0b41ed89)
      parent=64a732ddafe78280b769e4d18a70824390be13d2
      tree=4acb10a64a516dcbdd3dcc5b62209e407cc3e7da
      subject='S14: prepare private joined Found D20 readback without Config authority' ;;
    f97e1d56cdaafdeb9f35d7d0e1bd272aaa8ae2e7)
      parent=3eae25d43a090ca0832ad28ea4b4f25e0b41ed89
      tree=dec1544228b3aadf3fa2f9ec68382716e5552cb1
      subject='S14: join RUNNING Found Apply, recovery and original Config commit' ;;
    515ad5e22621db06c98da151ad66d30c30859e55)
      parent=f97e1d56cdaafdeb9f35d7d0e1bd272aaa8ae2e7
      tree=8f06a2b574969dfdec37022aeae25491e81bf12c
      subject='S14 Source: restore extracted abort helper and portable jq fixture' ;;
    acabc9f765917b464b7f7e97d496750c775edbd3)
      parent=515ad5e22621db06c98da151ad66d30c30859e55
      tree=753c9f6fa001c197be90fb8f23c88c33b3126678
      subject='S14 Source: include original activation dependencies in runtime fixtures' ;;
    *) return 1 ;;
  esac
  [[ "$2" == "$subject" && "$3" == "v0.6.5_246" ]] &&
    [[ "$(git show -s --format=%P "$1")" == "$parent" ]] &&
    [[ "$(git rev-parse "$1^{tree}")" == "$tree" ]] &&
    [[ "$(identity_at "$parent")" == "v0.6.5_246" ]]
}
expected="$(identity_at "$HEAD_SHA")"
if [[ "$PR_TITLE" != "$expected: "* ]]; then
  echo "Invalid PR title: $PR_TITLE; required $expected: ..." >&2; exit 1
fi
count=0
frozen_count=0
while IFS= read -r commit; do
  ((count+=1))
  if (( frozen_prefix )); then
    ((frozen_count+=1))
    if [[ "$commit" == "$FROZEN_LEGACY_TIP" ]]; then
      frozen_prefix=0
    fi
    continue
  fi
  if (( immutable_106_correction )) && [[ "$commit" == "$MISLABELED_SOURCE_106" || "$commit" == "$MISLABELED_TEST_106" ]]; then
    # Only the two immutable, exact already-published objects above.
    continue
  fi
  if (( immutable_121_docs_subject )) && [[ "$commit" == "$DOCS_121_SUBJECT" ]]; then
    # EXACT one-object documentation exception; no global title relaxation.
    continue
  fi
  actual="$(git show -s --format=%s "$commit")"
  candidate="$(identity_at "$commit")"
  if [[ "$actual" != "$candidate: "* ]] && ! immutable_s14_subject "$commit" "$actual" "$candidate"; then
    echo "Invalid commit $commit: $actual; expected $candidate: ..." >&2; exit 1
  fi
  # Existing immutable branch commits retain their own subject/candidate.
  # One PR consumes exactly ONE main revision, regardless of its internal fixups.
  if marker_at "$commit" && marker_at "$commit^"; then
    old_version="$(version_at "$commit^")"; new_version="$(version_at "$commit")"
    old_revision="$(revision_at "$commit^")"; new_revision="$(revision_at "$commit")"
    if [[ "$old_version" != "$new_version" ]]; then
      [[ "$new_revision" == 1 ]] || { echo "VERSION transition must reset revision at $commit" >&2; exit 1; }
    elif [[ "$old_revision" != "$new_revision" ]]; then
      if (( 10#$new_revision != 10#$old_revision + 1 )); then
        echo "A branch may only advance revision by one step at $commit: $old_revision -> $new_revision" >&2; exit 1
      fi
    fi
  fi
done < <(git rev-list --reverse "$BASE_SHA..$HEAD_SHA")
((count>0)) || { echo "Empty PR commit history" >&2; exit 1; }
base_version="$(version_at "$BASE_SHA")"
head_version="$(version_at "$HEAD_SHA")"
base_revision="$(revision_at "$BASE_SHA")"
head_revision="$(revision_at "$HEAD_SHA")"
if [[ "$base_version" == "$head_version" ]]; then
  if (( 10#$head_revision != 10#$base_revision + 1 )); then
    echo "Every PR into main must increase PLUGIN_REVISION exactly once: $base_revision -> $head_revision" >&2
    exit 1
  fi
elif [[ "$head_revision" != 1 ]]; then
  echo "VERSION transition must begin at PLUGIN_REVISION=1" >&2
  exit 1
fi
echo "PASS: $count commits ($frozen_count immutable pre-policy commits), base-to-head revision +1 or VERSION reset, PR $expected"

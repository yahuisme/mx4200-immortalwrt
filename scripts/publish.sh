#!/usr/bin/env bash
set -euo pipefail

# Read-only freshness gate; API errors/malformed replies fail closed.
# This check and create are NOT atomic: main may advance between them.
current_main() {
  local head
  head=$(gh api "repos/$GITHUB_REPOSITORY/git/ref/heads/main" --jq '.object.sha') || return 1
  [[ "$head" =~ ^[0-9a-f]{40}$ ]] || return 1
  if [ "$head" != "$GITHUB_SHA" ]; then
    echo '::notice::Obsolete build: skipping release mutations; caches may continue.'
    exit 0
  fi
}
current_main
# Validate BOTH local groups before any Release mutation. Metadata stays
# in Actions artifacts; verify the unchanged official RAM FIT separately.
official_record="$RUNNER_TEMP/official-homewrk/official-initramfs.json"
copy=build-record/official-initramfs.json
if [[ ! -f "$copy" || -L "$copy" ]] || ! cmp -s -- "$official_record" "$copy"; then
  echo '::error::Official build-record copy differs from runner metadata' >&2
  exit 1
fi
proof=$(mktemp -d)
trap 'rm -rf -- "$proof"' EXIT
inventory="$proof/inventory.json"
python3 - "$inventory" "$official_record" "$RUNNER_TEMP/staged-native.txt" <<'PY'
import hashlib
import json
from pathlib import Path
import re
import sys
from scripts.build_profile import load
from scripts.official_initramfs import load_record, verify
from scripts.release_images import native_rows, validate_images
profile = load(Path('user/default'))
official = load_record(sys.argv[2])
if (profile['external_images'] != [official['name']]
        or official['name'] not in profile['release_groups'][official['group']]['images']):
    raise ValueError('Official image must belong to its declared release group')
verify(Path('firmware') / official['group'] / official['name'], official)
# Bind staged native bytes to the collector before either publication.
native = set(profile['images']) - set(profile['external_images'])
record_dir = Path('build-record')
record = json.loads((record_dir / 'build.json').read_text())
staged_sha, staged_config, staged_profiles = Path(sys.argv[3]).read_text().splitlines()
if record['source']['sha'] != staged_sha:
    raise ValueError('Recorded source differs from staged checkout')
config_hash = hashlib.sha256((record_dir / 'final.config').read_bytes()).hexdigest()
if (config_hash != staged_config.split()[0]
        or record['config'] != dict(path='final.config', digest='sha256:' + config_hash)):
    raise ValueError('Recorded config differs from staged config')
entries = record['images']
if (not isinstance(entries, list) or len(entries) != len(native)
        or any(not isinstance(row, dict) for row in entries)
        or {row.get('name') for row in entries} != native):
    raise ValueError('Invalid native build-record image inventory')
recorded = {row['name']: row for row in entries}
profiles = (record_dir / 'targets' / profile['target'] / 'profiles.json').read_bytes()
if hashlib.sha256(profiles).hexdigest() != staged_profiles.split()[0]:
    raise ValueError('Recorded profiles metadata differs from staged profiles')
metadata = json.loads(profiles)
if metadata['version_number'] != 'SNAPSHOT':
    raise ValueError('Expected Snapshot profiles metadata')
for row in native_rows(metadata, profile):
    accepted = recorded[row['name']]
    if (row['size'] != accepted.get('size')
            or not isinstance(row.get('sha256'), str)
            or 'sha256:' + row['sha256'] != accepted.get('digest')):
        raise ValueError('Native image differs from profiles metadata: ' + row['name'])
suffixes = []
inventory = {}
revision = metadata['version_code'].split('-', 1)[0]
for group, device in [('mx4200', 'MX4200'), ('mx4300-homewrk', 'MX4300')]:
    directory = Path('firmware') / group
    expected = set(profile['release_groups'][group]['images'])

    images = validate_images([p for p in directory.iterdir() if p.suffix in ('.bin', '.ubi', '.itb')], expected)
    assets = {}
    for image in images:
        if image.name == official['name']:
            size, digest = official['size'], 'sha256:' + official['sha256']
        else:
            row = recorded[image.name]
            size = image.stat().st_size
            with image.open('rb') as stream:
                digest = 'sha256:' + hashlib.file_digest(stream, 'sha256').hexdigest()
            if type(row.get('size')) is not int or row['size'] != size or row.get('digest') != digest:
                raise ValueError('Staged image differs from build record: ' + image.name)
        assets[image.name] = dict(size=size, digest=digest)
    tag = (directory / 'version.txt').read_text().strip()
    prefix = f'{device}-ImmortalWrt-{revision}-'
    notes_path = directory / 'release-notes.md'
    notes = notes_path.read_text() if notes_path.is_file() and not notes_path.is_symlink() else ''
    if (not tag.startswith(prefix)
            or not re.fullmatch(r'\d{2}\.\d{2}\.\d{2}_\d{2}\.\d{2}\.\d{2}', tag.removeprefix(prefix))
            or not notes.strip()):
        raise ValueError('Invalid staged release identity: ' + group)
    suffixes.append(tag.removeprefix(prefix))
    inventory[group] = dict(tag=tag, body=notes, assets=assets)
if len(set(suffixes)) != 1:
    raise ValueError('Release groups must share revision and timestamp')
Path(sys.argv[1]).write_text(json.dumps(inventory))
PY
declare -A tags draft_urls draft_ids release_ids
for GROUP in mx4200 mx4300-homewrk; do
  tags[$GROUP]=$(jq -er --arg group "$GROUP" '.[$group].tag' "$inventory")
done
release_tags=("${tags[mx4200]}" "${tags[mx4300-homewrk]}")

# Use the checkout's Git credentials, as for tag cleanup. An empty
# lease requires each new ref to be absent; a conflict creates neither.
missing_tags=$(python3 scripts/verify_release.py --check-tags "${release_tags[@]}")
leases=() refspecs=() created_tags=()
while IFS= read -r tag; do
  [ -n "$tag" ] || continue
  ref="refs/tags/$tag"
  leases+=("--force-with-lease=$ref:")
  refspecs+=("$GITHUB_SHA:$ref")
  created_tags+=("$tag")
done <<< "$missing_tags"
if [ "${#refspecs[@]}" -gt 0 ]; then
  current_main
  git push --atomic --no-follow-tags "${leases[@]}" origin "${refspecs[@]}"
  python3 scripts/verify_release.py --wait-tags "${release_tags[@]}" "${created_tags[@]}"
else
  python3 scripts/verify_release.py --require-tags "${release_tags[@]}"
fi
for GROUP in mx4200 mx4300-homewrk; do
  current_main
  VERSION=${tags[$GROUP]}
  names=$(jq -er --arg group "$GROUP" '.[$group].assets | keys[]' "$inventory")
  mapfile -t IMAGES <<< "$names"
  IMAGES=("${IMAGES[@]/#/firmware/$GROUP/}")
  draft_urls[$GROUP]=$(gh release create "$VERSION" "${IMAGES[@]}" --target "$GITHUB_SHA" \
    --verify-tag --title "$VERSION" --notes-file "firmware/$GROUP/release-notes.md" --prerelease=false --draft)
  printf 'Created draft: %s\n' "${draft_urls[$GROUP]}"
done
# The release list can omit drafts. Verify each exact returned URL,
# then publish the verified numeric IDs.
for GROUP in mx4200 mx4300-homewrk; do
  VERSION=${tags[$GROUP]}
  draft_ids[$GROUP]=$(python3 scripts/verify_release.py --group "$GROUP" --draft-url "${draft_urls[$GROUP]}" "$VERSION" "$inventory")
done
if [ "${draft_ids[mx4200]}" = "${draft_ids[mx4300-homewrk]}" ]; then
  echo '::error::Expected distinct draft release IDs' >&2
  exit 1
fi
# Release edits cannot be atomic with these checks or with each other.
# Recheck both refs before each public edit; keep MX4200 as Latest.
for GROUP in mx4200 mx4300-homewrk; do
  id=${draft_ids[$GROUP]}
  LATEST=false
  [ "$GROUP" != mx4200 ] || LATEST=true
  python3 scripts/verify_release.py --require-tags "${release_tags[@]}"
  current_main
  gh api --method PATCH "repos/$GITHUB_REPOSITORY/releases/$id" \
    -F draft=false -f make_latest="$LATEST" --silent ||
    echo "::warning::Publication response uncertain; verifying Release $id without repeating PATCH"
  release_ids[$GROUP]=$(python3 scripts/verify_release.py --group "$GROUP" --expected-id "$id" "${tags[$GROUP]}" "$inventory")
done
# The REST list can omit newly published releases even after exact
# readback succeeds. Require both anchors in a complete GraphQL inventory.
deleted_ids=()
refresh_releases() {
  releases=$(python3 scripts/release_inventory.py) &&
    eligible=$(python3 scripts/release_retention.py "${tags[mx4200]}" "${tags[mx4300-homewrk]}" \
      "${release_ids[mx4200]}" "${release_ids[mx4300-homewrk]}" "${deleted_ids[@]}" <<< "$releases")
}
current_main
if refresh_releases; then
  old_releases=$eligible
  # MX4300 was verified last. Refresh the first group's exact proof
  # after the peer edit as well, but only when something can be pruned.
  if [ -n "$old_releases" ]; then
    python3 scripts/verify_release.py --group mx4200 --expected-id "${release_ids[mx4200]}" "${tags[mx4200]}" "$inventory" > /dev/null
  fi
  while IFS=$'\t' read -r id tag published; do
    [ -n "$id" ] || continue
    endpoint="repos/$GITHUB_REPOSITORY/releases/$id"
    if ! release=$(gh api "$endpoint") ||
      ! python3 scripts/release_retention.py verify "$id" "$tag" "$published" <<< "$release"; then
      echo "::warning::Release $tag (ID $id) could not be reverified; retaining it"
      continue
    fi
    # Observe the raw ref (not the peeled commit of an annotated tag).
    if ! tag_sha=$(gh api "repos/$GITHUB_REPOSITORY/git/ref/tags/$tag" --jq '.object.sha') ||
      ! [[ "$tag_sha" =~ ^[0-9a-fA-F]{40}$ ]]; then
      echo "::warning::Could not read the Git ref for $tag; retaining tag"
      tag_sha=
    fi
    if ! refresh_releases; then
      echo '::warning::Release inventory unavailable or inconsistent; stopping cleanup for both groups'
      break
    fi
    candidate="$id"$'\t'"$tag"$'\t'"$published"
    if [[ $'\n'"$eligible"$'\n' != *$'\n'"$candidate"$'\n'* ]]; then
      echo "::warning::Release $tag (ID $id) is no longer eligible; retaining it"
      continue
    fi
    current_main
    if ! gh api --method DELETE "$endpoint"; then
      echo "::warning::Failed to delete release $tag (ID $id)"
      continue
    fi
    # A previously deleted ID under any tag contradicts DELETE; a
    # different ID reusing this tag only protects this ref.
    deleted_ids+=("$id")
    if ! refresh_releases ||
      ! tag_unused=$(jq -r --arg tag "$tag" 'all(.[][]; .tag_name != $tag)' <<< "$releases"); then
      echo "::warning::Release inventory unavailable or inconsistent; retaining tag $tag and stopping cleanup for both groups"
      break
    fi
    if [ "$tag_unused" != true ]; then
      echo "::warning::Release inventory still uses $tag; retaining tag"
      continue
    fi
    [ -n "$tag_sha" ] || continue
    # A count-preserving change between pages can hide a reused tag.
    # Require two matching reads; the Release and Git APIs are not atomic.
    post_delete_releases=$releases
    if ! refresh_releases || [[ "$releases" != "$post_delete_releases" ]]; then
      echo "::warning::Keeping tag $tag: Release inventory changed before tag deletion or could not be confirmed; stopping cleanup for both groups"
      break
    fi
    current_main
    ref="refs/tags/$tag"
    git push --no-follow-tags --force-with-lease="$ref:$tag_sha" origin ":$ref" ||
      echo "::warning::Failed to delete Git tag $tag with lease (Release $id, ref $tag_sha)"
  done <<< "$old_releases"
else
  echo '::warning::Release inventory unavailable or inconsistent; retaining both groups'
fi

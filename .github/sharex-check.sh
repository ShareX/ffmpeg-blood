#!/usr/bin/env bash
# Runs `blood check` on the repository, and on an empty project that fetches the reading libraries from it at the present commit, as
# ShareX Blood does. Only the second one shows what a fetched package may not have or do (patches 2 and 3 in PATCHES.md).
# Used by .github/workflows/sharex.yml. Set BLOOD_STORE to choose the store.
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
store="${BLOOD_STORE:-.blood/store-sharex}"
blood --db "$store" check

project="$(mktemp -d)"
trap 'rm -rf "$project"' EXIT
rev="$(git rev-parse HEAD)"
caps="[.Env, .Fs, .Scheduler, .Stdio]"
{
  printf 'Package {\n    name: "consumer"\n    src: "."\n    caps: %s\n    deps: [\n' "$caps"
  for p in mp4 mkv h264 hevc vp9 av1; do
    printf '        Dep { name: "%s", caps: %s, source: .Git { url: "file://%s", rev: "%s", path: "libs/%s" } }\n' "$p" "$caps" "$root" "$rev" "$p"
  done
  printf '    ]\n    grants: [Grant { via: ["mkv", "subs"], caps: %s }]\n}\n' "$caps"
} > "$project/package.blood"
printf '/// Only here so that there is something to check.\nnamespace consumer\n\npub fn nothing() -> u64 { 0 }\n' > "$project/consumer.blood"
cd "$project"
export BLOOD_PKG_ALLOW_LOCAL=1
blood pkg lock
blood --db "$project/store" check

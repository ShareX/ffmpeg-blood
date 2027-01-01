#!/usr/bin/env bash
# Runs `blood check` on the repository, and `blood check` and `blood lint` on an empty project that fetches the libraries ShareX
# Blood uses at the present commit. Only the second shows what a fetched package may not have or do (patches 2, 3 and 6 to 8 in
# PATCHES.md).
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
  printf 'Package {\n    name: "consumer"\n    src: "."\n    caps: [.Env, .Fs, .Scheduler, .Stdio, .Process]\n    deps: [\n'
  for p in mp4 mkv h264 hevc vp9 av1 h264enc hevcenc vp9enc av1enc aac opus mp3 gif webp frames scale resample hls; do
    mine="$caps"
    # The manifests of these two ask for .Process as well.
    case "$p" in hevcenc|av1enc) mine="[.Env, .Fs, .Scheduler, .Stdio, .Process]" ;; esac
    printf '        Dep { name: "%s", caps: %s, source: .Git { url: "file://%s", rev: "%s", path: "libs/%s" } }\n' "$p" "$mine" "$root" "$rev" "$p"
  done
  printf '    ]\n    grants: [\n        Grant { via: ["mkv", "subs"], caps: %s }\n        Grant { via: ["aac", "loud"], caps: %s }\n    ]\n}\n' "$caps" "$caps"
} > "$project/package.blood"
printf '/// Only here so that there is something to check.\nnamespace consumer\n\npub fn nothing() -> u64 { 0 }\n' > "$project/consumer.blood"
cd "$project"
export BLOOD_PKG_ALLOW_LOCAL=1
blood pkg lock
blood --db "$project/store" check
blood --db "$project/store" lint

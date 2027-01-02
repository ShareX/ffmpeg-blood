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
  printf 'Package {\n    name: "consumer"\n    src: "."\n    caps: %s\n    deps: [\n' "$caps"
  for p in mp4 mkv h264 hevc vp8 vp9 av1 h264enc hevcenc vp9enc av1enc aac opus mp3 gif webp frames scale resample hls vorbis flac ac3; do
    printf '        Dep { name: "%s", caps: %s, source: .Git { url: "file://%s", rev: "%s", path: "libs/%s" } }\n' "$p" "$caps" "$root" "$rev" "$p"
  done
  # Has C of its own (patch 24).
  printf '        Dep { name: "hwenc", caps: %s, allow_ffi: true, source: .Git { url: "file://%s", rev: "%s", path: "libs/hwenc" } }\n' "$caps" "$root" "$rev"
  printf '    ]\n    grants: [\n        Grant { via: ["mkv", "subs"], caps: %s }\n        Grant { via: ["aac", "loud"], caps: %s }\n    ]\n}\n' "$caps" "$caps"
} > "$project/package.blood"
printf '/// Only here so that there is something to check.\nnamespace consumer\n\npub fn nothing() -> u64 { 0 }\n' > "$project/consumer.blood"
cd "$project"
export BLOOD_PKG_ALLOW_LOCAL=1
blood pkg lock
blood --db "$project/store" check
blood --db "$project/store" lint

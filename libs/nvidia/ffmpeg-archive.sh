#!/bin/sh
# The Linux GPU tests need a static build with CUDA, NVENC and OpenCL.
# Use a dated FFmpeg 9.1 build. Check the same archive for local and downloaded copies.
set -eu
tag=autobuild-2026-12-31-12-43
name=ffmpeg-n9.1-70-g8012bd6348-linux64-gpl-9.1.tar.xz
digest=ccf33a202987e869a76ae369baf12e5d98d4f585086f460f8980ce51e51e9943
archive=${1:-}
if [ -z "$archive" ]; then
  dir=$(dirname "$0")/build
  mkdir -p "$dir"
  archive=$dir/$name
  if [ ! -f "$archive" ]; then
    temp=$(mktemp "$dir/archive.XXXXXXXX")
    trap 'rm -f "$temp"' EXIT
    curl -fsSL --retry 3 --proto '=https' -o "$temp" \
      "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/$tag/$name"
    echo "$digest  $temp" | sha256sum -c - >&2
    mv "$temp" "$archive"
  fi
fi
echo "$digest  $archive" | sha256sum -c - >&2
printf '%s\n' "$archive"

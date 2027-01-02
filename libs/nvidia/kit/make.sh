#!/bin/sh
# Packs everything that the paid machine needs into libs/nvidia/build/full-kit.tar: the tool, the kernels, ffmpeg, the clips and the scripts.
#
#   sh libs/nvidia/kit/make.sh MEDIA_FOLDER [FFMPEG_ARCHIVE]
#
# MEDIA_FOLDER comes from make-media.sh. Without an archive, fetch the pinned static FFmpeg 9.1 build.
# Local archives must match the same checksum. The machine needs neither this repository nor a login: copy the file there, unpack it, run `sh run.sh check`, then `sh run.sh 45`, as root.
set -eu
media=$(cd "$1" && pwd)
archive=${2:-}
[ -z "$archive" ] || archive=$(readlink -f "$archive")
cd "$(dirname "$0")/../../.."
archive=$(sh libs/nvidia/ffmpeg-archive.sh "$archive")
kit=libs/nvidia/build/full-kit
rm -rf "$kit"
mkdir -p "$kit/bin" "$kit/media"
blood=${BLOOD:-blood}
[ -e /usr/include/ffnvcodec/nvEncodeAPI.h ] || { echo "libffmpeg-nvenc-dev is missing: the tool would be built without support for cards" >&2; exit 1; }
"$blood" build nvidia.cli.main --release -o "$kit/bbnvidia"
python3 -I libs/nvidia/tools/translate.py --blood "$blood" --out libs/nvidia/build
cp libs/nvidia/build/kernels.ptx "$kit/"
cp "$archive" "$kit/ffmpeg.tar.xz"
tar xf "$archive" -C "$kit/bin" --strip-components=2 --wildcards '*/bin/ffmpeg' '*/bin/ffprobe'
cp "$media"/noisy-*.mp4 "$media"/hdr-*.mp4 "$media"/clean-dancers.mp4 "$kit/media/"
# The clean clips are only compared with; two seconds of them are enough.
for c in ride tears; do "$kit/bin/ffmpeg" -v error -nostdin -y -i "$media/clean-$c.mp4" -c copy -frames:v 118 "$kit/media/clean-$c.mp4"; done
(cd "$kit/media" && sha256sum *.mp4 > SHA256SUMS)
cp libs/nvidia/kit/run.sh libs/nvidia/kit/kit.py "$kit/"
cat > "$kit/README" <<'T'
sh run.sh check     checks only, one to three minutes
sh run.sh 45        checks and race, at most 45 minutes; see the first lines of the script

Clips: ride, dancers, coaster, driving: Netflix Open Content, "Chimera", CC BY 4.0; tears: "Tears of Steel", (CC) Blender Foundation, CC BY 3.0.
Cut, sizes changed, noise added to those named noisy, colours converted to SDR or to BT.2020.
ffmpeg: https://github.com/BtbN/FFmpeg-Builds, GPL version 3; the licence is in ffmpeg.tar.xz.
T
{ git rev-parse HEAD 2>/dev/null || echo unknown; "$blood" --version; "$kit/bin/ffmpeg" -version | head -1; } > "$kit/VERSIONS"
tar cf "$kit.tar" -C libs/nvidia/build --owner=0 --group=0 --exclude=full-kit/bin full-kit
ls -l "$kit.tar"
sha256sum "$kit.tar"

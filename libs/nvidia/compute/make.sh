#!/bin/sh
# Packs the kit for a machine with CUDA and OpenCL only into libs/nvidia/build/compute-kit.tar.
#
#   sh libs/nvidia/compute/make.sh MEDIA_FOLDER FFMPEG_ARCHIVE
#
# MEDIA_FOLDER comes from libs/nvidia/kit/make-media.sh; only the first second or so of four clips is taken, without encoding again. The archive is
# the pinned FFmpeg 9.1 archive in libs/nvidia/ffmpeg-archive.sh (GPL version 3, its text is inside) and goes along unchanged.
set -eu
media=$(cd "$1" && pwd)
archive=$(readlink -f "$2")
cd "$(dirname "$0")/../../.."
archive=$(sh libs/nvidia/ffmpeg-archive.sh "$archive")
kit=libs/nvidia/build/compute-kit
rm -rf "$kit"
mkdir -p "$kit/clips" libs/nvidia/build/pack
blood=${BLOOD:-blood}
"$blood" build nvidia.cli.main --release -o "$kit/bbnvidia"
python3 -I libs/nvidia/tools/translate.py --blood "$blood" --out libs/nvidia/build
cp libs/nvidia/build/kernels.ptx "$kit/"
cp "$archive" "$kit/ffmpeg.tar.xz"
tar xf "$archive" -C libs/nvidia/build/pack --strip-components=2 --wildcards '*/bin/ffmpeg'
for c in noisy-ride noisy-dancers hdr-coaster hdr-driving; do
  libs/nvidia/build/pack/ffmpeg -v error -nostdin -y -i "$media/$c.mp4" -c copy -frames:v 62 "$kit/clips/${c#*-}.mp4"
done
(cd "$kit/clips" && sha256sum *.mp4 > SHA256SUMS)
cp libs/nvidia/compute/compute.sh libs/nvidia/compute/compute.py "$kit/"
cat > "$kit/README" <<'T'
sh compute.sh      checks and times the kernels of bbnvidia on this machine's NVIDIA card, at most 14 minutes; see the first lines of the script

Clips: Netflix Open Content, "Chimera", CC BY 4.0 (https://opencontent.netflix.com); cut, two toned down to SDR with noise added, two converted to BT.2020.
ffmpeg: https://github.com/BtbN/FFmpeg-Builds, GPL version 3; the licence is in ffmpeg.tar.xz.
T
{ git rev-parse HEAD; "$blood" --version; libs/nvidia/build/pack/ffmpeg -version | head -1; } > "$kit/VERSIONS"
tar cf "$kit.tar" -C libs/nvidia/build --owner=0 --group=0 compute-kit
ls -l "$kit.tar"
sha256sum "$kit.tar"

# Test and benchmark against FFmpeg 9.1

The [reference helper](ffmpeg_reference.py) pins the release and the SHA-256
of its source archive. Only `build` downloads anything. It installs the two
programs in `build/ffmpeg-9.1/bin` inside the checkout. This does not install
or update system packages, change the CLI fallback, or bundle FFmpeg with Smear.

On Ubuntu 24.04, install the development packages in the
[Linux test workflow](../../.github/workflows/test.yml) along with a C compiler,
Make, curl, xz and Python 3. On macOS, use the Command Line Tools, Python 3 and
the following Homebrew dependencies.

```sh
brew install pkgconf x264 x265 opus lame libvpx webp libass fontconfig freetype harfbuzz fribidi
```

```sh
python3 dropin/tools/ffmpeg_reference.py build
python3 dropin/tools/ffmpeg_reference.py check
python3 dropin/tools/ffmpeg_reference.py run python3 dropin/tools/sequence.py build/smear
```

The helper checks explicit paths first, then `FFMPEG` and `FFPROBE`, the
local build, and finally `PATH`. It stops on a version mismatch. Use `run`
for individual scripts that invoke `ffmpeg` or `ffprobe` by name. An optional
VMAF run with `clip_quality.py` needs a 9.1 build with `--enable-libvmaf`.
The standalone Mac scripts check the same release, including alternate
`FF`, `X265`, `FFMPEG_BREW` and `FFMPEG_SVT` builds. Some specialized
experiments require extra build options, such as VideoToolbox, OpenCL,
SVT-AV1, or libzimg for `zscale`. Select a 9.1 build with those features.
The probe layout check and the HEVC opponent search retain explicit
`--reference` and `--old` options for historical compatibility checks.

The optional NVIDIA kits need a separate static Linux build. Their
[archive and SHA-256](../../libs/nvidia/ffmpeg-archive.sh) are pinned to
a dated 9.1-series build. The CPU matrix uses the upstream release above.

External codec libraries may differ between machines. Save each tool’s
`-version` output alongside results.

To change the release, verify the [upstream signature](https://ffmpeg.org/download.html#verify),
edit `VERSION` and `SHA256` together in the helper, and update these instructions.
Rerun the full comparison in a new directory. CI keys its cache on the build
recipe. Check the separate GPU archive when updating the release. No job
follows a release feed or a moving FFmpeg branch.

## Run the conversion matrix

Build Smear in release mode. Install NumPy and Pillow for the image and
audio comparisons in your Python environment. Use fresh input and result
directories. Both reports take the same executable, inputs and trial count.

```sh
python3 dropin/tools/media.py synthetic media
python3 dropin/tools/everyday_report.py build/smear media build/results --runs 6
python3 dropin/tools/format_matrix.py build/smear media build/results/matrix.json --runs 6
```

The 60-command suite supplies 31 cells. The matrix runner measures another
70 and records why 10 combinations do not apply. A handoff to FFmpeg has
no timing ratio. Inspect output differences before citing a speedup.
Use `--resume` with unchanged programs, scripts, inputs and trial count.

## Check the 23 commands with detailed output tests

Use a disposable set of [everyday inputs](media.py) with audible sound in each channel.
Run from the repository root, supplying paths to the wrapper, input directory and JSON report.
Choose a new report filename for each run. The report is overwritten after each case.
The first command generates synthetic inputs in a new or empty directory. It needs
FFmpeg with x264 and LAME, ffprobe and either cwebp or FFmpeg with libwebp.

```sh
python3 dropin/tools/media.py synthetic media
python3 dropin/tools/compat_check.py ./build/smear media default.json --cases 16-18,23,24,27,29 --runs 0
python3 dropin/tools/compat_check.py ./build/smear media ours.json --cases 23,24,27 --installed --ours --runs 6
python3 dropin/tools/test_compat_check.py
```

Case numbers count non-comment commands in [everyday.txt](everyday.txt) starting at 1.
Omit `--cases` for all 23. Use `--ffmpeg PATH` and `--ffprobe PATH` to select real binaries,
including when the installed FFmpeg lacks WebP, drawtext or subtitles. Both
tools must match the pinned release. The script clears inherited `SMEAR_*` settings. Only `--ours` enables
`SMEAR_USE=ours`. By default smear sees an empty directory on PATH and cannot
invoke FFmpeg. Add `--installed` to set `SMEAR_FFMPEG` to the reference binary and
test routing with it available. Both modes require the native trace on every invocation.
Delegation, missing reference features, errors and
mismatches all cause a nonzero final status and suppress the affected ratio.

Both engines run the exact same arguments in a temporary directory next to the report,
with symlinks to the inputs. Leave room for all outputs of one case at a time.
Each gets one untimed warmup. Zero runs checks only the warmups. Otherwise the run count
must be even (default 4 per engine). FFmpeg goes first in round one and the order alternates.
Elapsed milliseconds include launching the command, decoding, processing, writing and
exiting. After timing, the script validates each distinct pair of file hashes. Each passing
timed row includes raw times, medians and FFmpeg median divided by smear median.
A ratio above 1 means smear was faster on this input.

## What a pass means

- Matching stream layout, codec, dimensions, pixel format, average frame rate, decoded
  video frame count, sample rate, channels and decoded sample count per channel.
  Copied streams must match FFmpeg's ordered packet payload hashes.
- Each audio channel has finite samples, RMS above −100 dBFS and peak at most +3 dBFS.
  Signal-to-noise ratio against FFmpeg must reach 6 dB per channel. Fixed-rate MP3 packet
  sizes allow one padding byte. Case 18 must show more variation. Case 33 must be within
  0.5 LU of FFmpeg's integrated loudness with true peak at most −1.4 dBTP.
- Both videos are scored against the original input after applying the requested filters,
  before encoding. Frames are aligned by index for SSIM. Case 60 compares both streams
  at 10-bit YUV 4:2:2 and checks the track languages. Other cases use 8-bit YUV 4:2:0.
  The native mean must reach 0.80 and be no more than 0.03 below FFmpeg's mean.

These thresholds screen for gross errors. They cannot establish perceptual parity, exact
encoder settings, individual timestamps or the presence of small text and logos. Inspect
localized edits and review file sizes alongside the timings before drawing conclusions.

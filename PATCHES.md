# Our patches on smear

This is ShareX's fork of [alecharmon/smear](https://github.com/alecharmon/smear) (MIT). ShareX Blood calls its packages inside its own programs; it does not start the `smear` program.

Base: upstream `main` at `b8498d23e52d6b809dcb0aa579db32b7c766aabc` (2 January 2027). The only upstream release, `v0.1.0`, lacks much of the work we need, so the base is a tested commit. Move the base to a release tag once one contains this commit.

Check this list against the branch: `git log --no-merges b8498d2..sharex`. It also lists the commits of the dropped patches 1 to 3 (below), which stay reachable while the branch holds upstream's version of their lines. The other numbers stay, because the code marks them.

## Branches

| Branch | What it is |
|---|---|
| `main` | An exact copy of upstream `main`. Fast-forward only, never a commit of ours |
| `sharex` | The base above plus the patches below. ShareX Blood pins a full commit of it, never the branch name. Never force-pushed, so pinned commits stay reachable |
| `feat/multi-plane-cameras` | Five commits on `3aad607` for multi-planar cameras on Linux. Another program pins `835c0e9`, so keep the branch. Not part of `sharex` |

## Patches

| # | Where | What was wrong | Our issue | Commits | Upstream |
|---|---|---|---|---|---|
| 4 | `libs/{h264,hevc,vp9,av1}/decoder.blood` | `Video.next` went on through pictures that are never shown without looking at anything, so a caller could not cancel. `Video.next_unless` takes the caller's stop flag. Later corrections: H.264 took 4.2% more instructions, so it has the loop twice; AV1 also looks at the flag between units that hold no picture. Since upstream's H.265 pairs, the H.265 flag goes through `poll_until`; `hevc.extract`, which reads pairs, takes no flag | Issues are off on the fork | `79a2700`, `8e0b1b7`, `cbbb5ab` | [alecharmon/smear#106](https://github.com/alecharmon/smear/pull/106), open |
| 5 | `libs/{hevc,vp9,av1}` | Only H.264 told the matrix and the range that the video names. H.265, VP9 and AV1 pictures now carry `look.matrix` and `look.full` too | Issues are off on the fork | `79058b2` | Not offered: it adds public fields, which needs the owner's yes |
| 6 | programs in `libs/{aac,opus,mp3,gif,webp,frames,scale,resample,loud,hls,h264enc,hevcenc,vp9enc,av1enc}` | As patch 2, for the libraries that a converter calls. The code of `bbframes` that runs `ffmpeg` moved to `libs/frames/cli`, so `frames` needs no `.Process`; `hevcenc` and `av1enc` need none either, and ask for it in their tests only | Issues are off on the fork | `16dc522`, `f6f371e` | [alecharmon/smear#104](https://github.com/alecharmon/smear/pull/104), open, with patches 7 and 8 |
| 7 | `package.blood` of `aac`, `opus`, `webp` | Edges to `loud`, `mp3`, `resample` and `frames` did not allow `.Scheduler` | Issues are off on the fork | `133e383` | [alecharmon/smear#104](https://github.com/alecharmon/smear/pull/104), open |
| 8 | `libs/frames` | `Mixer.new` asked for the processor, which a fetched package may not do, so no project could check after fetching `frames` or `webp`. `round_as_arm` is now asked for by programs; `thumbs` does not ask | Issues are off on the fork | `d2b03a9` | [alecharmon/smear#104](https://github.com/alecharmon/smear/pull/104), open |
| 9 | `libs/gif` | A GIF could only be made from a whole file or standard input. `gif.Stream` | Issues are off on the fork | `2b58fb1` | Not offered: new function |
| 10 | `libs/webp` | The same for animated WebP. `webp.Animation` | Issues are off on the fork | `db327bc` | Not offered: new function |
| 11 | `libs/aac` | AAC could only be made from a WAV file. `aac.Stream`. Later correction: a sample that is not a number made it run for ever | Issues are off on the fork | `805c762`, `7c8932f` | Not offered: new function |
| 12 | `libs/opus` | The same for Opus. `opus.Stream`, 48000 Hz. Later corrections: a piece that ended up to 119 samples before the end of a part left a gap there; a sample that is not a number became a loud click | Issues are off on the fork | `17155a5`, `3707b0e`, `c33fcf5` | Not offered: new function |
| 13 | `libs/frames` | No animated PNG. `frames.Animation` | Issues are off on the fork | `5b8b94b` | Not offered: new function |
| 14 | `libs/vp8` | No VP8 reading. A new decoder (RFC 6386) in the shape of the other video decoders, with `next_unless` and the colours of a picture. It uses `webp`'s arithmetic reader, transforms and loop filter, and changes no file of upstream's except `workspace.blood`. It decodes on the caller's thread; `Options.threads` does nothing | Issues are off on the fork | `ace8768` | Not offered: new function |
| 15 | `libs/aac` | `decode_track` could not be cancelled while walking the sample table or decoding packets. `decode_track_unless` takes a stop flag (`std.sync.Atomic<bool>`), checks it between packets and stretches, removes any partial output on stop, and leaves `decode_track` and `play` unchanged | Issues are off on the fork | `55c72d9` | Not offered: new function |
| 16 | `libs/opus` | `Job.run` could not be cancelled between packets or chunks. `Job.run_unless` takes a stop flag (`std.sync.Atomic<bool>`), stops between packets and write chunks while forwarding ordered channel state so sibling workers never hang, and leaves `Job.run` unchanged | Issues are off on the fork | `d0fc62a` | Not offered: new function |
| 17 | `libs/resample` | `convert_file` could not be cancelled between blocks. `convert_file_unless` takes a stop flag (`std.sync.Atomic<bool>`), checks it before reading, filtering and writing each block, and leaves `convert_file` unchanged | Issues are off on the fork | `dc731a3` | Not offered: new function |
| 18 | `libs/mp3` | A program could only decode MP3 through the command: the frame list and the job have no public fields, and nothing could be cancelled. `open_track` gives rate, channels and the exact length before decoding; `Track.decode_unless` and `unpack_unless` take a stop flag | Issues are off on the fork | `5f5220c` | Not offered: new function |
| 19 | `libs/vorbis` | `Job.run` could not be cancelled. `Job.run_unless` takes a stop flag and looks at it between blocks | Issues are off on the fork | `2f83cb5` | Not offered: new function |
| 20 | `libs/ac3` | `Job.run` could not be cancelled. `Job.run_unless` takes a stop flag and looks at it between stretches of 64 units | Issues are off on the fork | `34c2f24` | Not offered: new function |
| 21 | `libs/flac` | `unpack` could not be cancelled, and with no length in the file a few bytes could ask for any amount of sound on disk. `unpack_unless` takes a stop flag and the most samples that are allowed | Issues are off on the fork | `e57dec1` | Not offered: new function |
| 22 | `package.blood` of `ac3`, `vorbis` | Edges to `loud` and `resample` did not allow `.Scheduler`, so a project that fetches `ac3` or `vorbis` failed its check | Issues are off on the fork | `c26a188` | [alecharmon/smear#104](https://github.com/alecharmon/smear/pull/104), open |
| 23 | programs in `libs/{ac3,vorbis,flac}` | As patch 6, for the libraries that a converter still needs: a plain `blood check` of a project that fetches them refused their command and fuzzer | Issues are off on the fork | `ba5525a` | [alecharmon/smear#104](https://github.com/alecharmon/smear/pull/104), open |
| 24 | `libs/hwenc` (new), `.github`, `workspace.blood` | New feature: H.264 and H.265 on the graphics card. VA-API on Linux; Windows and macOS answer none for now | Not a bug | `7fcfe74`, `e2279ac`, `6fe510f`, `68a6370`, `46b2d72`, `b526022` | Not offered (new feature) |

`libs/trial` (`671d02e`, `981fae0`) is ours alone: one complete call of each encoder, and the calls of a file converter for video and sound, with tests.

`a62f851` and its revert `a16b3fa` also show in the `git log` check below. Together they change nothing; patch 3 took their place.

## Dropped because upstream has them

| # | What | Commits | Upstream |
|---|---|---|---|
| 1 | The H.265 decoder did not link in a program for Windows (`__udivti3`) | `6892abe`, `95feeb5` | [alecharmon/smear#94](https://github.com/alecharmon/smear/pull/94) |
| 2 | Commands and fuzzers of the video libraries as packages of their own | `4edc936` | [alecharmon/smear#102](https://github.com/alecharmon/smear/pull/102) |
| 3 | `.Scheduler` for `mp4`, `mkv` and the packages that depend on them | `b82fb26` | [alecharmon/smear#102](https://github.com/alecharmon/smear/pull/102) |

Not carried as a patch: [alecharmon/smear#103](https://github.com/alecharmon/smear/pull/103) (`smear` and `smear-probe` on Windows and an empty `PATH` entry). It is in this base.

## Rules

- One fix, one commit, one test, one row here. Mark edits in upstream's files with `FORK PATCH: #<number>`.
- A speed patch carries a measurement before and after.
- Bug fixes are offered to upstream as pull requests from its current `main`, without this file. New features need the owner's yes first.
- On each move of the base: replay the patches in order, drop those that upstream has, run the tests of every package that ShareX Blood uses, then move the pin.
- Join the old branch with a merge that takes nothing (`-s ours`) instead of a force-push.

## Checked at this base

Instructions to decode a 10 s 720p30 `testsrc2` film with `hevc.cli` and `h264.cli`, one thread, Linux x64, in millions:

| | Before the move (`0ecb5183`) | After | Upstream `b8498d2` alone |
|---|---|---|---|
| H.265 | 7808.7 | 7794.0 | 7791.7 |
| H.264 | 6973.3 | 6973.3 | 6973.3 |

`next_unless` with an unset flag gives the same counts as `next`. The pictures are byte for byte the same in all three.


Blood 0.0.25, workflow `sharex` (`.github/workflows/sharex.yml`), which runs `blood check` (`.github/sharex-check.sh`, also on a project that only fetches the libraries that ShareX Blood uses) and the tests of the packages in `mp4`, `mkv`, `subs`, `h264`, `hevc`, `vp8`, `vp9`, `av1`, `thumbs`, `jpeg`, `frames`, `webp`, `hls`, `aac`, `mp3`, `opus`, `vorbis`, `flac`, `ac3`, `resample`, `loud`, `gif`, `scale`, `h264enc`, `hevcenc`, `vp9enc`, `av1enc`, `trial` and `hwenc` on Windows x64, Linux x64 and Linux arm64. The runners have no graphics card, so the encoding tests of `hwenc` encode nothing there. The other packages of the repository are not checked. The Windows code of the drop-in program (`dropin/`) is not used by any of these packages.

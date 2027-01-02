# Our patches on smear

This is ShareX's fork of [alecharmon/smear](https://github.com/alecharmon/smear) (MIT). ShareX Blood calls its packages inside its own programs; it does not start the `smear` program.

Base: upstream `main` at `86ec0029f880ae3f1667366ca9f44527c85e39e1` (2 January 2027). The only upstream release, `v0.1.0`, lacks much of the work we need, so the base is a tested commit. Move the base to a release tag once one contains this commit.

Check this list against the branch: `git log --no-merges 86ec002..sharex`.

## Branches

| Branch | What it is |
|---|---|
| `main` | An exact copy of upstream `main`. Fast-forward only, never a commit of ours |
| `sharex` | The base above plus the patches below. ShareX Blood pins a full commit of it, never the branch name. Never force-pushed, so pinned commits stay reachable |
| `feat/multi-plane-cameras` | Five commits on `3aad607` for multi-planar cameras on Linux. Another program pins `835c0e9`, so keep the branch. Not part of `sharex` |

## Patches

| # | Where | What was wrong | Our issue | Commits | Upstream |
|---|---|---|---|---|---|
| 1 | `libs/hevc/intra.blood` | With Blood 0.0.25 a program for Windows that holds the H.265 decoder as `hevcenc` uses it does not link (`__udivti3`). The test "the decoder of this repository gets the encoder's own pictures of a page that is scrolled" shows it | Issues are off on the fork | `6892abe`, `95feeb5` | [alecharmon/smear#94](https://github.com/alecharmon/smear/pull/94), merged 2 January 2027. Drop it at the next move of the base |
| 2 | `libs/{mp4,mkv,h264,hevc,vp9,av1}` | A project that fetches these libraries also checked the command and the fuzzer inside them, and a fetched package may not wire `std.sys.Host`. A plain `blood check` or `blood lint` of that project shows it | Issues are off on the fork | `4edc936` | [alecharmon/smear#102](https://github.com/alecharmon/smear/pull/102), merged 2 January 2027, with patch 3. Drop it at the next move of the base |
| 3 | `package.blood` of `mp4`, `mkv` and of every package that depends on them | `mp4` and `mkv` did not allow the `.Scheduler` their threaded functions need, so a project that fetches them could not grant it, and every `blood lint` and plain `blood check` there was refused | Issues are off on the fork | `b82fb26` | [alecharmon/smear#102](https://github.com/alecharmon/smear/pull/102), merged 2 January 2027, with patch 2. Drop it at the next move of the base |
| 4 | `libs/{h264,hevc,vp9,av1}/decoder.blood` | `Video.next` went on through pictures that are never shown without looking at anything, so a caller could not cancel. `Video.next_unless` takes the caller's stop flag. Later corrections: H.264 took 4.2% more instructions, so it has the loop twice; AV1 also looks at the flag between units that hold no picture | Issues are off on the fork | `79a2700`, `8e0b1b7`, `cbbb5ab` | [alecharmon/smear#106](https://github.com/alecharmon/smear/pull/106), open |
| 5 | `libs/{hevc,vp9,av1}` | Only H.264 told the matrix and the range that the video names. H.265, VP9 and AV1 pictures now carry `look.matrix` and `look.full` too | Issues are off on the fork | `79058b2` | Not offered: it adds public fields, which needs the owner's yes |
| 6 | programs in `libs/{aac,opus,mp3,gif,webp,frames,scale,resample,loud,hls,h264enc,hevcenc,vp9enc,av1enc}` | As patch 2, for the libraries that a converter calls. The code of `bbframes` that runs `ffmpeg` moved to `libs/frames/cli`, so `frames` needs no `.Process` | Issues are off on the fork | `16dc522` | [alecharmon/smear#104](https://github.com/alecharmon/smear/pull/104), open, with patches 7 and 8 |
| 7 | `package.blood` of `aac`, `opus`, `webp` | Edges to `loud`, `mp3`, `resample` and `frames` did not allow `.Scheduler` | Issues are off on the fork | `133e383` | [alecharmon/smear#104](https://github.com/alecharmon/smear/pull/104), open |
| 8 | `libs/frames` | `Mixer.new` asked for the processor, which a fetched package may not do, so no project could check after fetching `frames` or `webp`. `round_as_arm` is now asked for by programs; `thumbs` does not ask | Issues are off on the fork | `d2b03a9` | [alecharmon/smear#104](https://github.com/alecharmon/smear/pull/104), open |
| 9 | `libs/gif` | A GIF could only be made from a whole file or standard input. `gif.Stream` | Issues are off on the fork | `2b58fb1` | Not offered: new function |
| 10 | `libs/webp` | The same for animated WebP. `webp.Animation` | Issues are off on the fork | `db327bc` | Not offered: new function |
| 11 | `libs/aac` | AAC could only be made from a WAV file. `aac.Stream` | Issues are off on the fork | `805c762` | Not offered: new function |
| 12 | `libs/opus` | The same for Opus. `opus.Stream`, 48000 Hz | Issues are off on the fork | `17155a5` | Not offered: new function |
| 13 | `libs/frames` | No animated PNG. `frames.Animation` | Issues are off on the fork | `5b8b94b` | Not offered: new function |

`libs/trial` (`671d02e`) is ours alone: one complete call of each encoder, with tests.

`a62f851` and its revert `a16b3fa` also show in the `git log` check below. Together they change nothing; patch 3 took their place.

## Offered upstream, not carried by `sharex`

- [alecharmon/smear#103](https://github.com/alecharmon/smear/pull/103), merged 2 January 2027: on Windows, `smear` and `smear-probe` could run an `ffmpeg.exe` or `ffprobe.exe` from the current folder when `PATH` has an empty entry. We do not ship that program. It comes with the next move of the base.

## Rules

- One fix, one commit, one test, one row here. Mark edits in upstream's files with `FORK PATCH: #<number>`.
- A speed patch carries a measurement before and after.
- Bug fixes are offered to upstream as pull requests from its current `main`, without this file. New features need the owner's yes first.
- On each move of the base: replay the patches in order, drop those that upstream has, run the tests of every package that ShareX Blood uses, then move the pin.
- Join the old branch with a merge that takes nothing (`-s ours`) instead of a force-push.

## Checked at this base

Blood 0.0.25, workflow `sharex` (`.github/workflows/sharex.yml`), which runs `blood check` (`.github/sharex-check.sh`, also on a project that only fetches the reading libraries) and the tests of the 25 packages in `mp4`, `mkv`, `subs`, `h264`, `hevc`, `vp9`, `av1`, `thumbs`, `jpeg`, `frames`, `webp`, `hls`, `aac`, `mp3`, `opus`, `vorbis`, `flac`, `resample`, `loud`, `gif`, `scale`, `h264enc`, `hevcenc`, `vp9enc` and `av1enc` on Windows x64, Linux x64 and Linux arm64. The other packages of the repository are not checked. The Windows code of the drop-in program (`dropin/`) is not used by any of these packages.

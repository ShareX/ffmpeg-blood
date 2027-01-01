# Our patches on smear

This is ShareX's fork of [alecharmon/smear](https://github.com/alecharmon/smear) (MIT). ShareX Blood calls its packages inside its own programs; it does not start the `smear` program.

Base: upstream `main` at `b4c3cc8d8b57e3186d443da84c392551643ca7fe` (2 January 2027). The only upstream release, `v0.1.0`, lacks much of the work we need, so the base is a tested commit. Move the base to a release tag once one contains this commit.

Check this list against the branch: `git log --no-merges b4c3cc8d..sharex`.

## Branches

| Branch | What it is |
|---|---|
| `main` | An exact copy of upstream `main`. Fast-forward only, never a commit of ours |
| `sharex` | The base above plus the patches below. ShareX Blood pins a full commit of it, never the branch name. Never force-pushed, so pinned commits stay reachable |
| `feat/multi-plane-cameras` | Five commits on `3aad607` for multi-planar cameras on Linux. Another program pins `835c0e9`, so keep the branch. Not part of `sharex` |

## Patches

| # | Where | What was wrong | Our issue | Commits | Upstream |
|---|---|---|---|---|---|

None yet.

## Rules

- One fix, one commit, one test, one row here. Mark edits in upstream's files with `FORK PATCH: #<number>`.
- A speed patch carries a measurement before and after.
- Bug fixes are offered to upstream as pull requests from its current `main`, without this file. New features need the owner's yes first.
- On each move of the base: replay the patches in order, drop those that upstream has, run the tests of every package that ShareX Blood uses, then move the pin.
- Join the old branch with a merge that takes nothing (`-s ours`) instead of a force-push.

## Checked at this base

Linux x86-64, Blood 0.0.25: 240 tests in `thumbs`, `h264`, `jpeg`, `mkv`, `frames`, `webp`, `vp9`, `mp4`, `hevc` and `av1`, all passed. Windows and arm64 are not checked yet.

# HLS from MP4 and back in Blood

## Limitations

- Live playlists, encryption, master playlists, subtitles, DASH. These are refused with a message, except that a
  playlist without `#EXT-X-ENDLIST` is used as far as it goes, with a warning.
- HEVC in TS segments: Apple's specification asks for fragmented MP4 (1.5). `bbhls mp4` reads HEVC from TS.
- Tracks with more than one edit, apart from a pause at the start: 6 FATE files.
- In TS segments: AAC that ADTS cannot name (channel orders from a program config element, and the error resilient and
  low delay kinds): 18 FATE files. `--fmp4` takes them.
- MP3, AC-3, Opus and other sound, and other tracks. The tool says which streams it leaves out.
- LATM sound, also if a table calls it ADTS (`loewe.ts`): the picture is used, the sound is skipped with a warning.
- A file whose decoder settings change works in TS. In fragmented MP4 many players do not follow, GStreamer and ffmpeg
  among them; a warning says so.
- More than one program: the first one with a usable stream is taken, with a message.

## Commands

```
blood build hls.cli.main -o bbhls --release
bbhls make FILE.mp4 [--seconds 6] [--ts | --fmp4] -o DIR
bbhls mp4 FILE.ts|PLAYLIST.m3u8 -o OUT.mp4
bbhls probe FILE.ts [--packets]
```

Without `--ts` or `--fmp4`, H.264 goes into TS and HEVC into fragmented MP4. The playlist is `DIR/index.m3u8`. The
exit status is 0 when done, 1 when refused with a message, and 2 for wrong use.

## Format reference

The playlist format follows [RFC 8216](https://www.rfc-editor.org/rfc/rfc8216).

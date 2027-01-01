# Recording the screen, a camera and sound in Blood: `bbcapture`

## Usage

```
blood build capture.cli.main -o bbcapture --release        # needs the package libpulse-dev
bbcapture list
bbcapture screen --fps 60 --with-sound -o talk.mp4          # until Ctrl-C
bbcapture screen --size 1280x720 --at 100,50 --time 10:00 -o part.mp4
bbcapture camera --device /dev/video0 --size 1920x1080 --with-sound -o me.mp4
bbcapture sound --time 60 -o note.m4a
```

| Wish | Option |
|---|---|
| Rate of the pictures | `--fps N` or `N/D`, 30 if nothing is said. It is a limit: what does not change is not recorded again |
| Sound of the computer, or of the microphone | With `screen`, `--with-sound` takes what the loudspeakers play; with `camera` and `sound` the microphone. `--sound-device NAME` takes any other, with the names of `list` |
| Quality | `--quality` from 12 to 51 (28 if nothing is said) or `--bitrate`, as with `bbh264enc`; `--sound-bitrate` from 48k to 256k |
| Without the pointer | `--no-pointer` |
| A program whose drawing the X server does not report | `--every` takes each picture, needed or not |

- **Cameras** are read through V4L2's single-planar and [multi-planar](https://docs.kernel.org/userspace-api/media/v4l/planar-apis.html) interfaces. With the second, the formats used are [NV12 and NV12M](https://docs.kernel.org/userspace-api/media/v4l/pixfmt-yuv-planar.html), with padded lines. Devices that convert pictures (decoders, encoders, JPEG units) are not cameras. A program can ask `capture.border.device` what a node is and `capture.front_first` for the cameras among them, the one that looks to the front first.
- **Nothing is recorded in the background.** Recording starts only with one of the commands `screen`, `camera` or `sound`. Before the first picture a line says what is recorded and to which file, and one at the end what came of it: pictures, how far the clock of the sound was off, silence that had to be put in, pictures that were left out.
- **An old file with the same name is replaced**, but only after all devices have been opened.
- The exit status is 0, or 1 if the recording was refused or ended early by trouble (with the reason), or 2 for wrong use. Ctrl-C and SIGTERM are a normal end.

## Limitations

- **Wayland.** Programs cannot read the screen there by themselves. What it would take: the desktop portal (`org.freedesktop.portal.ScreenCast`, version 6 on 29 December 2026) over D-Bus with four calls: CreateSession, SelectSources, Start, OpenPipeWireRemote. Start normally shows a window in which the person at the screen chooses what may be recorded; a token can save the question the next time if they agree. The pictures then come through PipeWire's own library, often as handles to memory of the graphics card (DMA-BUF) that has to be read with it. That is a second way in with its own C library, D-Bus messages and colour formats; frames, sound and file would stay as they are. ([documentation](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html))
- **The Mac** and Windows: not supported.
- X servers on other machines, and screens that are not stored as 32 bits with blue first, are refused by name.
- If the screen becomes smaller than the recorded part, the recording ends with a message. If it becomes larger, the old part goes on.
- If nothing has played for a while, the sound device can need about half a second to begin; that much silence is then at the start.
- Even sizes from 16x16. An odd last row or column of a screen is left out.
- **4K at 60 pictures a second is too much** for this machine: the X server copies each picture twice, 33 MB each time, and showed 656 of 660 test pictures more than 8 ms late. 124 pictures for 240 frames were recorded. At 30 a second it was 80 for 90.
- With `screen`, drawing outside of the recorded part also counts as a change, and the same picture is then encoded again.
- One sound device at a time: no mixing of microphone and loudspeakers.
- Pictures without a change are left out, so the file has a variable frame rate. Players show it rightly; some editing programs want a constant one, for which ffmpeg can be used (`-fps_mode cfr`).

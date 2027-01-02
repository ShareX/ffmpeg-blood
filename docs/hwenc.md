# H.264 and H.265 on the graphics card (ShareX only)

`libs/hwenc` encodes 8 bit 4:2:0 pictures with the video encoder of the graphics card, through the system's own interface. It
starts no other program and uses no FFmpeg libraries. Linux uses VA-API; libva is loaded when it is first needed, so a program
that has this package also starts where libva or a card is missing. On Windows and macOS the package builds and answers
"none".

```sh
blood build libs/hwenc/cli -o bbhwenc
./bbhwenc formats
./bbhwenc --codec h265 --bitrate 8000000 in.y4m -o out.mp4
```

## From Blood

The consumer's dependency needs `allow_ffi: true`, and `main` provides `hwenc.Native`.

```blood
let e = hwenc.Encoder.open(hwenc.Settings { codec: .H264, width: 1920, height: 1080, rate: 30, quality: 23 })?
let out = hwenc.Output.open("out.mp4")?
let stop = std.sync.Atomic.new(false)
// For each picture: all of Y, then U, then V. False means that `stop` was set.
let whole = e.push(picture, stop)?
while e.pull() is .Some(p) { out.add(e, p)? }
// After the last one. With false, `close` leaves no file; asked to keep a video that is not whole, it fails.
let done = whole && e.end(stop)?
while e.pull() is .Some(p) { out.add(e, p)? }
out.close(e, done)?
e.close()
```

`hwenc.formats()` lists what this computer can encode, with the smallest and largest size; `hwenc.format(codec, "")` says why
not. A `Packet` is one unit without a start code, its place and whether it is a key picture, which is what the other encoders
give. For another MP4 writer, `Encoder.setup_box` is the content of the sample entry and `Encoder.entry_name` its kind.

## Limits

- Only key pictures and pictures predicted from the one before; one slice in each.
- One picture is on its way at a time.
- `quality` is the quantiser; with `bitrate`, the driver's variable bit rate.
- The H.265 headers describe blocks of 8 to 64 without deeper transforms, which is what AMD's cards write. Other cards
  (Intel, NVIDIA through VA-API) were not tried.

## Where it was tried

AMD Navi 14 with Mesa 26.3.1 and libva 2.24.1. The tests that need a card say on standard error that there is none and pass
without encoding, as on GitHub's runners.

# Animated GIFs

To create a GIF directly from a video with the main CLI, set a frame rate and width.

```sh
smear -i input.mp4 -vf fps=10,scale=320:-1:flags=lanczos clip.gif
```

## Raw RGB input

The standalone `bbgif` tool reads RGB24 frames. Supply the exact frame
dimensions and the playback rate. Use `--in` to read a file or leave it
out to read standard input.

```sh
blood build gif.cli.main --release -o bbgif
./bbgif make --size 320x180 --fps 10 --in frames.rgb -o clip.gif
```

- `--loop 0` plays continuously. Use `--loop no` for a single play.
- `--table clip` shares a palette across all frames. `--table frame`
  selects a palette for each frame.
- `--dither` accepts `diffusion`, `ordered` or `none`.

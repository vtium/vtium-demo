# Demo video

Run `vtium-demo-video` in the [demo](../README.md) to play [scene.mp4](scene.mp4). Press any key to stop, or run `vtium-demo-video 1` to play the six-second loop once.

Three colored spheres bounce around a mirrored sphere on a checkered floor. Six smaller spheres stand farther out. The camera circles the scene once per loop, so the last frame leads back into the first.

## Playback in the terminal

[build/frames.py](../build/frames.py) uses FFmpeg on the build machine to convert the video into 72 PNG files at 384×216 pixels. The guest stores the frames and an `info` file with the dimensions, count, and frame rate in `/usr/share/vtium-demo/video`.

[The player](../guest/usr/bin/vtium-demo-video) sends each file path through the kitty graphics protocol. vtium’s image helper decodes the PNG. The player aims for 12 frames per second and skips late frames to keep time.

The frames add about 5.8 MB to the compressed image. In an earlier comparison on Debian bookworm for ARM64, even the smallest player and its required libraries added about 94 MB. The last column counts the executable and its dependencies missing from the guest, compressed with `gzip -9`.

| Player | Packages including dependencies | Download | Compressed files |
|---|---|---|---|
| FFmpeg 5.1.9 | 223 | 124.3 MB | 93.6 MB |
| mpv 0.35.1 with `--vo=kitty` | 239 | 125.6 MB | 95.8 MB |
| timg 1.4.5 | 232 | 126.6 MB | 97.0 MB |

## Source video

| Property | Value |
|---|---|
| Resolution and duration | 640×360 pixels, 144 frames at 24 frames per second |
| Encoding | H.264 High profile, yuv420p, no sound |
| Size | 965,546 bytes |
| SHA-256 | `9c86706ebeb7b10fd8cf1d85223f9f4d3e4a8f2a1052e36cbcca4d4b7e85fea5` |

A custom ray tracer rendered the frames using Python 3.14 and NumPy 2.5.5. The repository includes the video only. The renderer sampled each pixel on a 3×3 grid, followed reflections for four bounces, and sampled the sun six times for soft shadows. A slightly reflective floor fades into haze at the horizon. Frame `i` corresponds to time `i/144`, and every motion completes a whole number of cycles.

The original encode used FFmpeg 9.0.2 with x264 core 165 and the following command.

```sh
ffmpeg -framerate 24 -i frame-%04d.ppm -c:v libx264 -preset veryslow -crf 20 \
  -pix_fmt yuv420p -movflags +faststart -fflags +bitexact -flags:v +bitexact \
  -map_metadata -1 scene.mp4
```

The original video is part of vtium-demo and uses the repository’s [MIT License](../LICENSE). The guest’s license list identifies the frames as `vtium-demo-video` and points to this directory.

# assets

## scene.mp4

A six-second loop of ray-traced spheres on a checkered floor. A mirror sphere stands in the middle, three coloured spheres circle it and bounce twice a loop, and six small spheres stand further out. The camera circles the scene once a loop, so the last frame leads back into the first. The image's `vtium-demo-video` plays it in the terminal.

The video is vtium-demo's own work, under this repository's MIT licence (`LICENSE`). The image's licence list names its frames as the component `vtium-demo-video`, with this folder as their source.

| | |
|---|---|
| Size | 640x360 pixels, 144 frames at 24 frames a second, 965,546 bytes |
| Video | H.264 High profile, yuv420p, no sound |
| SHA-256 | `9c86706ebeb7b10fd8cf1d85223f9f4d3e4a8f2a1052e36cbcca4d4b7e85fea5` |

### How it was made

A small ray tracer written for this video renders each frame: about 200 lines of Python 3.14 and numpy 2.5.5, which this repository does not carry. It traces 9 rays a pixel on a 3x3 grid, follows reflections 4 bounces deep, and softens shadows with 6 rays spread over the sun's disc. The floor is a plane of alternating squares with a little reflection, the sky a gradient with a sun glow, and haze fades the floor toward the horizon. Frame `i` shows the loop at time `i/144`, and every motion repeats a whole number of times a loop.

ffmpeg 9.0.2 with x264 core 165 encoded the 144 frames:

```sh
ffmpeg -framerate 24 -i frame-%04d.ppm -c:v libx264 -preset veryslow -crf 20 \
  -pix_fmt yuv420p -movflags +faststart -fflags +bitexact -flags:v +bitexact \
  -map_metadata -1 scene.mp4
```

### How the image plays it

`build/frames.py` decodes the video with ffmpeg on the build machine, at 12 frames a second and 384x216 pixels, into 72 PNG files under `/usr/share/vtium-demo/video`, with an `info` file that gives the player the rate, size and count. The frames add about 5.8 MB to the compressed image. `vtium-demo-video` sends vtium each frame's path through the kitty graphics protocol, and vtium's image helper reads and decodes the file.

The image carries frames because a video player from Debian's packages costs too much. Each candidate below needs the libraries that ffmpeg's codecs load, and the smallest set of files that lets one start, the program and every library its ELF headers name and the image lacks, compresses to about 94 MB with gzip -9:

| Player | Packages its dependencies pull in | Their .deb files | The program and its libraries, gzip -9 |
|---|---|---|---|
| ffmpeg 5.1.9 | 223 | 124.3 MB | 93.6 MB |
| mpv 0.35.1 with `--vo=kitty` | 239 | 125.6 MB | 95.8 MB |
| timg 1.4.5 | 232 | 126.6 MB | 97.0 MB |

The figures come from Debian bookworm's arm64 packages in the snapshot that `build/pins.tsv` names.

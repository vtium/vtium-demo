"""The demo video's frames: assets/scene.mp4 turned into PNG files that the
image's vtium-demo-video sends to vtium through the kitty graphics
protocol.

The image carries no video player: the smallest one Debian's arm64
packages offer, with the libraries it loads, adds about 94 MB to the
compressed image (assets/README.md has the measurements). So ffmpeg on the
build machine decodes the video once and writes each frame as a PNG, and
vtium's image helper decodes the PNG in the guest.

ffmpeg runs with one thread and its bit-exact flags, so one machine's
ffmpeg writes the same bytes on every build, as make check requires. Another
ffmpeg version may write other bytes for the same frames.
"""

import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
VIDEO = os.path.join(REPO, "assets", "scene.mp4")
FOLDER = "usr/share/vtium-demo/video"

# The frames the image carries: the video's 6 s loop at FPS frames a
# second, scaled to WIDTH x HEIGHT pixels.
FPS = 12
WIDTH = 384
HEIGHT = 216


def ffmpeg_command(video, folder):
    """The ffmpeg command that writes the frames of video into folder as
    000.png, 001.png and on."""
    return [
        "ffmpeg", "-nostdin", "-loglevel", "error", "-threads", "1",
        "-i", video,
        "-vf", f"fps={FPS},scale={WIDTH}:{HEIGHT}:flags=lanczos+accurate_rnd+bitexact",
        "-pix_fmt", "rgb24", "-compression_level", "9", "-pred", "mixed",
        "-fflags", "+bitexact", "-flags", "+bitexact", "-threads", "1",
        "-start_number", "0", os.path.join(folder, "%03d.png"),
    ]


def write_frames(video, folder):
    """Writes the frames of video into folder, and returns their names in
    order."""
    if not shutil.which("ffmpeg"):
        sys.exit("demo: the video's frames need ffmpeg on this machine; install it, "
                 "for example with apt-get install ffmpeg")
    subprocess.run(ffmpeg_command(video, folder), check=True)
    names = sorted(os.listdir(folder))
    if not names or names != [f"{n:03d}.png" for n in range(len(names))]:
        sys.exit(f"demo: ffmpeg wrote {names[:3]}... into {folder}, not 000.png and on")
    return names


def info(frames):
    """The file vtium-demo-video reads: the frame rate, the size and the
    number of frames, as shell assignments."""
    return f"FPS={FPS}\nWIDTH={WIDTH}\nHEIGHT={HEIGHT}\nFRAMES={frames}\n".encode()


def stage_video(stage, classify):
    """Stages the frames and their info file in FOLDER. classify gives
    each path its component, from build/licences.tsv's rows."""
    with tempfile.TemporaryDirectory() as tmp:
        names = write_frames(VIDEO, tmp)
        for name in names:
            rel = f"{FOLDER}/{name}"
            stage.file(os.path.join(tmp, name), rel, classify(rel))
    rel = f"{FOLDER}/info"
    stage.data(rel, info(len(names)), classify(rel))

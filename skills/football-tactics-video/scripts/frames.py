#!/usr/bin/env python3
"""Sample a local clip into a timestamped JPEG contact sheet."""
import argparse
import math
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from project import probe, require


def grid(image):
    draw = ImageDraw.Draw(image, "RGBA")
    font = ImageFont.load_default(size=12)
    w, h = image.size
    for n in range(1, 10):
        x, y = round(n * w / 10), round(n * h / 10)
        draw.line((x, 0, x, h), fill=(255, 255, 255, 88))
        draw.line((0, y, w, y), fill=(255, 255, 255, 88))
        for point, anchor in [((x, 2), "mt"), ((3, y), "lm")]:
            draw.text(point, f".{n}", font=font, anchor=anchor, fill="white",
                      stroke_width=1, stroke_fill="black")


def sheet(clip, start, end, step, show_grid):
    width, height, _, duration = probe(clip)
    require(math.isfinite(step) and step >= .001, "Use a step of at least 0.001 s")
    if end is None:
        end = min(duration, start + 24 * step)
    require(0 <= start < end <= duration + .000001, f"Choose a range within 0–{duration:g} s")
    count = max(1, math.ceil((end - start) / step - 1e-9))
    require(count <= 24, "Limit to 24 frames per sheet. Increase --step or shorten the range.")
    scale = 544 / max(width, height)
    w, h = max(1, round(width * scale)), max(1, round(height * scale))
    cols = min(4, math.ceil(math.sqrt(count)))
    result = Image.new("RGB", (cols * (w + 8), math.ceil(count / cols) * (h + 32)), "#081722")
    draw = ImageDraw.Draw(result)
    font = ImageFont.load_default(size=16)

    # Keep the last frame at or before each requested time, including on variable-rate GIFs.
    skip = 0 if clip.suffix.lower() == ".gif" else max(0, start - 1)
    vf = (f"settb=AVTB,setpts=PTS-{start - skip:.6f}/TB,"
          f"fps=1/{step:.6f}:start_time=0:round=up,scale={w}:{h}:flags=lanczos")
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe"]
    if skip:
        cmd += ["-ss", str(skip)]
    cmd += ["-i", str(clip), "-map", "0:v:0", "-an", "-vf", vf, "-frames:v", str(count),
            "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        for i in range(count):
            raw = proc.stdout.read(w * h * 3)
            require(len(raw) == w * h * 3, f"Could not decode sample {i+1}")
            image = Image.frombytes("RGB", (w, h), raw)
            if show_grid:
                grid(image)
            x, y = (i % cols) * (w + 8) + 4, (i // cols) * (h + 32)
            draw.text((x, y + 4), f"{start + i * step:.3f} s", fill="#91FBE8", font=font)
            result.paste(image, (x, y + 28))
        require(proc.wait() == 0, "FFmpeg could not decode this clip")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clip", type=Path)
    parser.add_argument("output", type=Path, help="New .jpg file")
    parser.add_argument("--start", type=float, default=0, help="First sample time in clip seconds")
    parser.add_argument("--end", type=float, help="Exclusive end time, default up to 24 samples")
    parser.add_argument("--step", type=float, default=.25, help="Seconds per sample (default 0.25)")
    parser.add_argument("--grid", action="store_true", help="Mark tenths of image width and height")
    args = parser.parse_args()
    try:
        require(args.output.suffix.lower() in (".jpg", ".jpeg"), "Use .jpg or .jpeg")
        require(not args.output.exists(), "Choose a new output filename")
        result = sheet(args.clip.resolve(), args.start, args.end, args.step, args.grid)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("xb") as target:
            result.save(target, format="JPEG", quality=94)
        print(args.output)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        sys.exit(f"Frame inspection failed: {e}")


if __name__ == "__main__":
    main()

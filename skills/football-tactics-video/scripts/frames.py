#!/usr/bin/env python3
"""Sample a local clip into a timestamped JPEG contact sheet."""
import argparse
import math
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from project import probe, require


def grid(image, bounds=(0, 0, 1, 1)):
    draw = ImageDraw.Draw(image, "RGBA")
    font = ImageFont.load_default(size=12)
    w, h = image.size
    x0, y0, x1, y1 = bounds
    for n in range(1, 10):
        x, y = round(n * w / 10), round(n * h / 10)
        draw.line((x, 0, x, h), fill=(255, 255, 255, 88))
        draw.line((0, y, w, y), fill=(255, 255, 255, 88))
        for point, anchor, value in [((x, 2), "mt", x0+(x1-x0)*n/10),
                                     ((3, y), "lm", y0+(y1-y0)*n/10)]:
            draw.text(point, f"{value:.3f}".rstrip("0").lstrip("0"), font=font,
                      anchor=anchor, fill="white", stroke_width=1, stroke_fill="black")


def sheet(clip, start, end, step, show_grid, single=False, crop=None, size=None):
    width, height, _, duration = probe(clip)
    if single:
        require(0 <= start < duration, "Frame time outside clip")
        end = min(start + .001, duration)
    require(math.isfinite(step) and step >= .001, "Use a step of at least 0.001 s")
    if end is None:
        end = min(duration, start + 24 * step)
    require(0 <= start < end <= duration + .000001, f"Choose a range within 0–{duration:g} s")
    count = 1 if single else max(1, math.ceil((end - start) / step - 1e-9))
    require(count <= 24, "Limit to 24 frames per sheet. Increase --step or shorten the range.")
    bounds = crop or (0, 0, 1, 1)
    x0, y0, x1, y1 = bounds
    require(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1, "Expected x0 y0 x1 y1 in [0,1]")
    cw, ch = width * (x1 - x0), height * (y1 - y0)
    require(min(cw, ch) >= 2, "Crop is too small")
    if size is None:
        size = min(4096, max(width, height)) if single else 544
    require(128 <= size <= 4096, "Longest edge must be 128–4096 px")
    scale = size / max(cw, ch)
    w, h = max(1, round(cw * scale)), max(1, round(ch * scale))
    require(count*w*h <= 48000000, "Sheet too large. Reduce --size or number of samples.")
    cols = min(4, math.ceil(math.sqrt(count)))
    if not single:
        result = Image.new("RGB", (cols * (w + 8), math.ceil(count / cols) * (h + 32)), "#081722")
        draw = ImageDraw.Draw(result)
    font = ImageFont.load_default(size=16)

    # Keep the last frame at or before each requested time, including on variable-rate GIFs.
    skip = 0 if clip.suffix.lower() == ".gif" else max(0, start - 1)
    roi = f"crop=iw*{x1-x0}:ih*{y1-y0}:iw*{x0}:ih*{y0}:exact=1," if crop else ""
    vf = (f"settb=AVTB,setpts=PTS-{start - skip:.6f}/TB,"
          f"fps=1/{step:.6f}:start_time=0:round=up,{roi}scale={w}:{h}:flags=lanczos")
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
                grid(image, bounds)
            if single:
                result = image
                continue
            x, y = (i % cols) * (w + 8) + 4, (i // cols) * (h + 32)
            draw.text((x, y + 4), f"{start + i * step:.3f} s", fill="#91FBE8", font=font)
            result.paste(image, (x, y + 28))
        require(proc.wait() == 0, "FFmpeg could not decode this clip")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clip", type=Path)
    parser.add_argument("output", type=Path, help="New .jpg file")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--start", type=float, default=0, help="First sample time in clip seconds")
    choice.add_argument("--at", type=float, help="One frame at this second, without margins")
    parser.add_argument("--crop", type=float, nargs=4, metavar=("X0", "Y0", "X1", "Y1"),
                        help="Enlarge this normalized rectangle, keeping original grid coordinates")
    parser.add_argument("--size", type=int, help="Longest edge of each image (128–4096 pixels)")
    parser.add_argument("--end", type=float, help="Exclusive end time, default up to 24 samples")
    parser.add_argument("--step", type=float, default=.25, help="Seconds per sample (default 0.25)")
    parser.add_argument("--grid", action="store_true", help="Mark tenths of image width and height")
    args = parser.parse_args()
    try:
        require(args.output.suffix.lower() in (".jpg", ".jpeg"), "Use .jpg or .jpeg")
        require(not args.output.exists(), "Choose a new output filename")
        one = args.at is not None
        if one:
            require(args.end is None, "--at and --end cannot be combined")
            args.start = args.at
        result = sheet(args.clip.resolve(), args.start, args.end, args.step, args.grid,
                       one, args.crop, args.size)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("xb") as target:
            result.save(target, format="JPEG", quality=94)
        print(args.output)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        sys.exit(f"Frame inspection failed: {e}")


if __name__ == "__main__":
    main()

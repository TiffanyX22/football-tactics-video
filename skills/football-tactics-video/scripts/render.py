#!/usr/bin/env python3
"""Render a local football analysis edit with time remapping, chapters and sound."""
import argparse
import errno
import shutil
import math
import os
import subprocess as sp
import sys
import tempfile
from contextlib import closing
from pathlib import Path

import numpy as np
from PIL import Image

from cards import card_scenes, draw_card
from field import Field
from fonts import font_file
from narration import mix

from overlay import draw_frame, footer_height, needs_two_lines
from project import load, require


def source_at(line, at):
    for (a, u), (b, v) in zip(line, line[1:]):
        if at <= b:
            return u + (v - u) * (at - a) / (b - a)
    return line[-1][1]


def frame_index(seconds, rate):
    """Select the nearest source frame, breaking half-frame ties forward."""
    x = seconds * rate
    # Interpolation can produce 14.499999999999998 for an exact 14.5.
    return math.floor(x + 0.5 + 4 * math.ulp(x))


def layout(scene, width, height):
    """Transform normalized positions into the fitted rectangle if aspect ratios vary."""
    w, h = scene["_info"][:2]
    if scene.get("_action_crop"):
        # Decode the actual source field before cropping, avoiding resampling via
        # a tiny landscape insert. Never upscale the full decoder buffer.
        scale = min(1., 4096/max(w,h))
        sw, sh = max(2, round(w*scale)), max(2, round(h*scale))
        return (Field(scene, np.eye(3), width), f"scale={sw}:{sh}:flags=lanczos,setsar=1,format=rgb24",
                (sw, sh))
    scale = min(width / w, height / h)
    sw, sh = min(width, max(2, round(w * scale))), min(height, max(2, round(h * scale)))
    x, y = (width - sw) // 2, (height - sh) // 2
    fit = np.array([[sw/width, 0, x/width], [0, sh/height, y/height], [0, 0, 1]])
    return (Field(scene, fit), f"scale={sw}:{sh}:flags=lanczos,setsar=1,format=rgb24,"
            f"pad={width}:{height}:{x}:{y}:color=0x071522", (width, height))


def frames(scene, width, height, fps):
    """Decode only the selected section, retaining one frame during holds."""
    start = scene["timeline"][0][1]
    # Keep source indices independent of the output cadence, including 25 → 30.
    rate = scene["_info"][2]
    end = scene["timeline"][-1][1]
    # Seek on the source grid. GIFs do not always support seeking.
    first = 0 if scene["_input"].suffix.lower() == ".gif" else max(0, math.floor((start - .5) * rate))
    skip = first / rate
    adjusted, fit, image_size = layout(scene, width, height)
    final = source_at(scene["timeline"], (scene["_frames"] - 1) / fps)
    needed = frame_index(final, rate) - first + 1
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe",
           "-ss", str(skip), "-i", str(scene["_input"]), "-t", str(end - skip + 2 / rate),
           "-map", "0:v:0", "-frames:v", str(needed), "-an", "-vf", f"fps={rate:.9f}:round=near,{fit}",
           "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
    proc = sp.Popen(cmd, stdout=sp.PIPE)
    index, last = first - 1, None
    size = image_size[0] * image_size[1] * 3
    try:
        for i in range(scene["_frames"]):
            at = i / fps
            requested = source_at(scene["timeline"], at)
            target = frame_index(requested, rate)
            while index < target:
                raw = proc.stdout.read(size)
                if not raw:
                    if proc.wait() or last is None or target > index + 1:
                        raise ValueError(f"Decode ended early at {requested:.3f}s in {scene['_input'].name}")
                    break
                require(len(raw) == size, "Incomplete decoded video frame")
                last = raw
                index += 1
            raw_image = Image.frombytes("RGB", image_size, last)
            # Tracks follow the frame actually read, even on repeats or EOF.
            # Timed overlays still use the continuous edit clock (at).
            source = index / rate
            image, annotations = adjusted.frame(raw_image, at, source)
            yield image, annotations, at, source
    finally:
        if proc.poll() is None:
            proc.terminate()
        # Drain the decoder when rendering is interrupted or sections are trimmed.
        proc.communicate()


def metadata(data, path):
    def clean(s):
        return "".join(c if c not in "\\#;=\r\n" else " " for c in s)
    lines = [";FFMETADATA1", "title=" + clean(data.get("title", "Football Tactics"))]
    events, count = [], 0
    for i, s in enumerate(data["scenes"], 1):
        title = " ".join([s.get("minute", ""), s.get("title", "")]).strip() or f"Scene {i}"
        last_frame = (s["_frames"] - 1) / data["fps"]
        events.extend((count / data["fps"] + min(t, last_frame), tag)
                      for t, tag in s.get("events", []))
        lines.extend(["[CHAPTER]", f"TIMEBASE=1/{data['fps']}", f"START={count}",
                      f"END={count + s['_frames']}", "title=" + clean(title)])
        count += s["_frames"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return sorted(events)


def finish(source, target):
    """Publish without clobbering another render, including on exFAT."""
    try:
        os.link(source, target)
        return
    except FileExistsError:
        raise
    except OSError as exc:
        if exc.errno not in (errno.EPERM, errno.EACCES, errno.ENOTSUP, errno.EXDEV,
                             errno.ENOSYS, errno.EINVAL) and getattr(exc, "winerror", None) not in (1, 50):
            raise
    with source.open("rb") as src:
        dst = target.open("xb")
        try:
            with dst:
                shutil.copyfileobj(src, dst, length=1024*1024)
        except BaseException:
            target.unlink(missing_ok=True)
            raise


def sequence(data, font):
    """Plan the entire edit, including card and voice durations, before encoding."""
    width = data["width"]
    sw, sh = data["scenes"][0]["_info"][:2]
    height = max(2, 2 * round(width * sh / sw / 2))
    if data.get("format") == "portrait":
        height = min(height, 2*math.floor(width*16/9*.27))
    require(height <= 4320, "Output too tall. Reduce width or crop the first clip.")
    two = any(needs_two_lines(s, width, font) for s in data["scenes"])
    for s in data["scenes"]:
        s["_two_lines"] = two
    full = width*16//9 if data.get("format") == "portrait" else height + footer_height(width, two)
    intro, ratings = card_scenes(data)
    scenes = [s for s in [intro, *data["scenes"], ratings] if s is not None]
    return dict(data, scenes=scenes, _height=height, _full_height=full)


def render(data, out, font, work):
    fps, width = data["fps"], data["width"]
    height, full_height = data["_height"], data["_full_height"]
    count = sum(s["_frames"] for s in data["scenes"])
    duration = count / fps
    events = metadata(data, work / "chapters.txt")
    audio = data["audio"]
    if audio == "auto":
        from score import synthesize
        audio = work / "score.wav"
        synthesize(audio, duration, events)
    if any(s.get("narration") for s in data["scenes"]):
        audio = mix(data, None if audio == "silent" else audio, work)
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{width}x{full_height}", "-r", str(fps), "-i", "pipe:0",
           "-f", "ffmetadata", "-i", str(work / "chapters.txt")]
    if audio != "silent":
        cmd += ["-protocol_whitelist", "file,pipe", "-i", str(audio)]
    cmd += ["-map", "0:v:0"]
    if audio != "silent":
        cmd += ["-map", "2:a:0",
                "-af", "apad", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    cmd += ["-map_metadata", "1", "-map_chapters", "1", "-c:v", "libx264",
            "-pix_fmt", "yuv420p", "-crf", "17", "-preset", "fast", "-g", str(2 * fps),
            "-t", str(duration), "-movflags", "+faststart", str(work / "output.mp4")]
    step = 0
    with sp.Popen(cmd, stdin=sp.PIPE) as encoder:
        for idx, scene in enumerate(data["scenes"], 1):
            if "_card" in scene:
                for i in range(scene["_frames"]):
                    card = draw_card(scene, width, full_height, font, i/fps)
                    encoder.stdin.write(card.tobytes())
                    step += 1
                continue
            print(f"[{idx}/{len(data['scenes'])}] {scene['_input'].name}", flush=True)
            with closing(frames(scene, width, height, fps)) as stream:
                for image, adjusted, at, source in stream:
                    frame = draw_frame(image, adjusted, at, source, (step + 1) / count, font)
                    if data.get("format") == "portrait":
                        from portrait import portrait
                        frame = portrait(frame, adjusted, at, (step+1)/count,
                                         data.get("title", ""), full_height, font)
                    require(frame.size == (width, full_height) and frame.mode == "RGB", "Overlay shape changed")
                    encoder.stdin.write(frame.tobytes())
                    step += 1
        encoder.stdin.close()
        require(encoder.wait() == 0, "H.264 encoding failed")
    require(step == count, "Incorrect output length")
    require(not out.exists(), "Destination already exists")
    finish(work / "output.mp4", out)
    print(f"{out.name} · {width}×{full_height} · {duration:.2f}s · {step} frames")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("project", type=Path)
    ap.add_argument("output", type=Path, nargs="?")
    ap.add_argument("--check", action="store_true", help="Validate the edit without rendering")
    ap.add_argument("--font", type=Path, help="Chinese-capable font file")
    args = ap.parse_args()
    if not args.check and args.output is None:
        ap.error("supply a new .mp4 output or --check")
    try:
        data = load(args.project.resolve())
        font = font_file(args.font)
        data = sequence(data, font)
        if args.check:
            print(f"OK · {len(data['scenes'])} chapters · {sum(s['_frames'] for s in data['scenes']) / data['fps']:.2f}s")
            return
        out = args.output.absolute()
        require(out.suffix.lower() == ".mp4" and not os.path.lexists(out), "Choose a new .mp4 file")
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=out.parent) as temp:
            render(data, out, font, Path(temp))
    except (OSError, ValueError, TypeError, sp.SubprocessError) as e:
        sys.exit(f"Render failed: {e}")


if __name__ == "__main__":
    main()

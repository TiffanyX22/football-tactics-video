#!/usr/bin/env python3
"""Render a local football analysis edit with time remapping, chapters and sound."""
import argparse
import copy
import math
import os
import subprocess as sp
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from PIL import Image, ImageFont

from overlay import draw_frame
from project import load, require


def font_file(explicit):
    if explicit:
        ImageFont.truetype(str(explicit), 24)
        return str(explicit)
    for p in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
              "/System/Library/Fonts/PingFang.ttc", "C:/Windows/Fonts/msyhbd.ttc",
              "C:/Windows/Fonts/msyh.ttc"):
        if Path(p).is_file():
            return p
    raise ValueError("No Chinese font found. Supply --font PATH to a CJK .ttc, .otf or .ttf file.")


def source_at(line, at):
    for (a, u), (b, v) in zip(line, line[1:]):
        if at <= b:
            return u + (v - u) * (at - a) / (b - a)
    return line[-1][1]


def layout(scene, width, height):
    """Transform normalized positions into the fitted rectangle if aspect ratios vary."""
    w, h = scene["_info"][:2]
    scale = min(width / w, height / h)
    sw, sh = min(width, max(2, round(w * scale))), min(height, max(2, round(h * scale)))
    x, y = (width - sw) // 2, (height - sh) // 2
    sx, sy = sw / width, sh / height

    def point(px, py):
        return [x / width + sx * px, y / height + sy * py] if px is not None else [None, None]

    s = copy.deepcopy(scene)
    for tr in s.get("tracks", {}).values():
        tr["points"] = [[t, *point(a, b)] for t, a, b in tr["points"]]
        if "offset" in tr:
            dx, dy = tr["offset"]
            tr["offset"] = [dx * sx, dy * sy]
    for a in s.get("arrows", []):
        a["bend"] = a.get("bend", 0) * sy
        for key in ("from", "to"):
            if isinstance(a[key], list):
                a[key] = point(*a[key])
    return s, f"scale={sw}:{sh}:flags=lanczos,setsar=1,format=rgb24,pad={width}:{height}:{x}:{y}:color=0x071522"


def frames(scene, width, height, fps):
    """Decode only the selected section, retaining one frame during holds."""
    start = scene["timeline"][0][1]
    rate = max(fps, min(120, math.ceil(scene["_info"][2])))
    end = scene["timeline"][-1][1]
    # GIFs do not always support seeking. Decode from zero for that format.
    skip = 0 if scene["_input"].suffix.lower() == ".gif" else max(0, start - .5)
    adjusted, fit = layout(scene, width, height)
    final = source_at(scene["timeline"], (scene["_frames"] - 1) / fps)
    needed = round((final - skip) * rate) + 1
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe",
           "-ss", str(skip), "-i", str(scene["_input"]), "-t", str(end - skip + 2 / rate),
           "-map", "0:v:0", "-frames:v", str(needed), "-an", "-vf", f"fps={rate}:round=near,{fit}",
           "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
    proc = sp.Popen(cmd, stdout=sp.PIPE)
    index, last = -1, None
    size = width * height * 3
    try:
        for i in range(scene["_frames"]):
            at = i / fps
            source = source_at(scene["timeline"], at)
            target = round((source - skip) * rate)
            while index < target:
                raw = proc.stdout.read(size)
                if not raw:
                    if proc.wait() or last is None or target > index + 1:
                        raise ValueError(f"Decode ended early at {source:.3f}s in {scene['_input'].name}")
                    break
                require(len(raw) == size, "Incomplete decoded video frame")
                last = raw
                index += 1
            yield Image.frombytes("RGB", (width, height), last), adjusted, at, source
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


def render(data, out, font, work):
    fps, width = data["fps"], data["width"]
    sw, sh = data["scenes"][0]["_info"][:2]
    height = max(2, 2 * round(width * sh / sw / 2))
    require(height <= 4320, "Output too tall. Reduce width or crop the first clip.")
    full_height = height + 2 * round(width / 30)
    count = sum(s["_frames"] for s in data["scenes"])
    duration = count / fps
    events = metadata(data, work / "chapters.txt")
    audio = data["audio"]
    if audio == "auto":
        from score import synthesize
        audio = work / "score.wav"
        synthesize(audio, duration, events)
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
            print(f"[{idx}/{len(data['scenes'])}] {scene['_input'].name}", flush=True)
            with closing(frames(scene, width, height, fps)) as stream:
                for image, adjusted, at, source in stream:
                    frame = draw_frame(image, adjusted, at, source, (step + 1) / count, font)
                    require(frame.size == (width, full_height) and frame.mode == "RGB", "Overlay shape changed")
                    encoder.stdin.write(frame.tobytes())
                    step += 1
        encoder.stdin.close()
        require(encoder.wait() == 0, "H.264 encoding failed")
    require(step == count, "Incorrect output length")
    require(not out.exists(), "Destination already exists")
    os.link(work / "output.mp4", out)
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
        if args.check:
            print(f"OK · {len(data['scenes'])} scenes · {sum(s['_frames'] for s in data['scenes']) / data['fps']:.2f}s")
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

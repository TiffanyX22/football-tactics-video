"""Fit individual voice clips to freeze frames and duck the score under speech."""

import math
from pathlib import Path
import subprocess
import tempfile
import wave

import numpy as np

RATE = 48000
BLOCK = RATE  # one second of float32 audio per block


def _decode(path, channels=1, seconds=None):
    """Decode audio only. Count real samples, including resampling and codec delay."""
    cmd = ["ffmpeg", "-v", "error", "-xerror", "-nostdin", "-protocol_whitelist",
           "file,pipe", "-i", str(path), "-map", "0:a:0", "-vn", "-ac", str(channels),
           "-ar", str(RATE), "-f", "f32le"]
    if seconds is not None:
        cmd += ["-t", str(seconds)]
    with subprocess.Popen(cmd + ["pipe:1"], stdout=subprocess.PIPE) as proc:
        while raw := proc.stdout.read(4 * channels * BLOCK):
            yield np.frombuffer(raw, dtype="<f4")
        if proc.wait():
            raise ValueError(f"Could not decode audio in {path.name}")


def _extend(scene, cutoff, extra):
    """Insert time at the end of a hold. Never shift any source-clock coordinates."""
    def shift(row, key):
        if row[key] >= cutoff:
            row[key] = round(row[key] + extra, 9)

    for name in ("timeline", "captions", "events"):
        for row in scene.get(name, []):
            shift(row, 0)
    for name in ("arrows", "measurements", "zones"):
        for row in scene.get(name, []):
            shift(row, "start")
            shift(row, "end")
    for cue in scene["narration"]:
        shift(cue, "at")
    spans = [tr["show"] for tr in scene.get("tracks", {}).values() if "show" in tr]
    for span in spans + scene.get("focus", []):
        shift(span, 0)
        shift(span, 1)


def prepare(scene, base_dir, fps):
    """Validate a scene's local audio files and update its edited clock in place."""
    from project import file_at, numeric, require

    cues = scene.get("narration", [])
    require(isinstance(cues, list), "narration must be a list of {at, file, fit} cues")
    last = -1
    cache = {}
    for i, cue in enumerate(cues, 1):
        where = f"narration cue {i}"
        require(isinstance(cue, dict), f"{where} must be an object")
        at = cue.get("at")
        require(numeric(at) and 0 <= at < scene["timeline"][-1][0] and at > last,
                f"{where}: at must increase within the scene")
        require(isinstance(cue.get("fit", False), bool), f"{where}: fit must be boolean")
        last = at
        path = file_at(Path(base_dir), cue.get("file"))
        if path not in cache:
            count, peak = 0, 0
            for samples in _decode(path):
                count += samples.size
                peak = max(peak, float(np.max(np.abs(samples))))
            require(count > 0, f"No voice samples in {path.name}")
            cache[path] = count, min(6.0, 0.70 / max(peak, 0.001))
        cue["_file"] = path
        cue["_samples"], cue["_gain"] = cache[path]

    for i, cue in enumerate(cues):
        at = cue["at"]
        end = at + cue["_samples"] / RATE
        limit = scene["_frames"] / fps
        if i + 1 < len(cues):
            limit = min(limit, cues[i + 1]["at"])
        if cue.get("fit"):
            line = scene["timeline"]
            hold = next((b for (a, u), (b, v) in zip(line, line[1:])
                         if a <= at < b and u == v), None)
            require(hold is not None, f"narration at {at:g}s: fit requires a freeze frame")
            # If another spoken line starts within this hold, move it along with
            # its caption. Round extra time up to whole video frames.
            cutoff = min(hold, cues[i + 1]["at"]) if i + 1 < len(cues) else hold
            frames = math.ceil((end - min(limit, cutoff)) * fps - 1e-8)
            if frames > 0:
                _extend(scene, cutoff, frames / fps)
                scene["_frames"] += frames
        else:
            require(end <= limit + 1e-9, f"narration at {at:g}s overlaps the next cue or "
                    "scene boundary. Shorten the audio or use fit inside a freeze frame.")


def _write_voices(data, track):
    """Lay out mono clips on disk so memory usage stays independent of edit length."""
    spans, frame = [], 0
    for scene in data["scenes"]:
        for cue in scene.get("narration", []):
            start = round((frame / data["fps"] + cue["at"]) * RATE)
            track.seek(start * 4)
            count = 0
            for samples in _decode(cue["_file"]):
                # A 5 ms fade avoids clicks where narration starts and stops.
                pos = count + np.arange(samples.size)
                edge = np.minimum(pos, cue["_samples"] - 1 - pos)
                fade = np.clip(edge / (0.005 * RATE), 0, 1)
                track.write((samples * cue["_gain"] * fade).astype("<f4").tobytes())
                count += samples.size
            if count != cue["_samples"]:
                raise ValueError(f"Audio changed after preflight: {cue['_file'].name}")
            spans.append((start, start + count))
        frame += scene["_frames"]
    track.seek(0)
    return spans, round(frame * RATE / data["fps"])


def mix(data, background, work):
    """Return a stereo WAV. A None background produces a voice-only mix."""
    out = Path(work) / "narrated.wav"
    attack, release = round(.08 * RATE), round(.22 * RATE)
    with tempfile.TemporaryFile(dir=work) as track:
        spans, total = _write_voices(data, track)
        music = _decode(Path(background), 2, total / RATE) if background else iter(())
        with out.open("xb") as f, wave.open(f, "wb") as wav:
            wav.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
            for first in range(0, total, BLOCK):
                n = min(BLOCK, total - first)
                block = np.zeros((n, 2), dtype=np.float32)
                chunk = next(music, None)
                if chunk is not None:
                    stereo = chunk.reshape(-1, 2)[:n]
                    block[:len(stereo)] = stereo
                pos = first + np.arange(n)
                duck = np.zeros(n, np.float32)
                for start, stop in spans:
                    if start - attack >= first + n:
                        break
                    if stop + release <= first:
                        continue
                    edge = np.maximum((start - pos) / attack, (pos - stop) / release)
                    np.maximum(duck, np.clip(1 - edge, 0, 1), out=duck)
                block *= (1 - .78 * duck[:, None])
                voice = np.frombuffer(track.read(n * 4), dtype="<f4")
                block[:len(voice)] += voice[:, None]
                wav.writeframesraw((np.clip(block, -1, 1) * 32767).astype("<i2").tobytes())
        if next(music, None) is not None:
            raise ValueError("Unexpected background audio length")
    return out

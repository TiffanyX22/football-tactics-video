"""Original, sample-free sports score with simulated stadium sound.

synthesize(path, seconds, [(time, kind), ...]) writes stereo 48 kHz PCM16.
Times are on the edited video clock. No audio from a broadcast is used.
"""
import math
import wave
from functools import lru_cache

import numpy as np

RATE = 48_000
BAR = 2.0  # 120 BPM
KINDS = {"kick", "goal", "save", "whoosh", "whistle"}
# Bass, middle voices and top note, in MIDI semitones.
CHORDS = ((38, 53, 57, 64), (34, 53, 58, 62), (41, 53, 57, 60), (36, 52, 55, 62),
          (38, 53, 57, 65), (34, 53, 58, 65), (31, 50, 58, 62), (36, 52, 55, 64))


def _ramp(t, length):
    return np.sin(np.clip(t / length, 0, 1) * (np.pi / 2)) ** 2


def _noise(t, rng, rate):
    # A smooth noise band, interpolated on a coarse sample grid.
    grid = t * rate
    size = int(grid[-1]) + 2
    return np.interp(grid, np.arange(size), rng.standard_normal(size))


@lru_cache(maxsize=40)
def _note(midi, voice):
    """Cache the repeated notes only. Tails ring across block boundaries."""
    length = {"bow": 2.74, "bass": 2.2, "pluck": .85, "bell": 2.55}[voice]
    t = np.arange(round(RATE * length)) / RATE
    phase = math.tau * (440 * 2 ** ((midi - 69) / 12)) * t
    if voice == "bow":
        y = np.zeros_like(t)
        for detune in (-.004, .001, .005):
            p = phase * (1 + detune) + .065 * np.sin(33 * t + midi)
            y += np.sin(p) + .32 * np.sin(p * 2) + .22 * np.sin(p * 3.001)
        out = y * .38 * _ramp(t, .27) * _ramp(length - t, .85)
    elif voice == "bass":
        out = (np.sin(phase) + .41 * np.sin(phase * 2) + .19 * np.sin(phase * 3))
        out *= _ramp(t, .04) * _ramp(length - t, .4)
    else:
        p = phase - .45 * np.exp(-38 * t)
        y = np.sin(p) + .58 * np.sin(1.003 * p)
        y += (.65 * np.sin(2.002 * p) + .27 * np.sin(4.01 * p)) * np.exp(-8 * t)
        decay = 10.5 if voice == "pluck" else 2.3
        out = y * np.exp(-decay * t) * _ramp(t, .006) * _ramp(length - t, .12)
    return out.astype(np.float32)


@lru_cache(maxsize=12)
def _effect(kind):
    """Return an offset and a one-shot signal. Sweeps end on the event."""
    lengths = {"drum": .66, "hat": .12, "snare": .38, "kick": .39, "save": .46,
               "whistle": .86, "whoosh": .82, "goal": 1.5}
    t = np.arange(round(RATE * lengths[kind])) / RATE
    rng = np.random.default_rng(2026 + len(t))
    air = _noise(t, rng, 7900)
    body = _noise(t, rng, 1550)
    offset = 0.
    if kind in ("drum", "goal"):
        p = math.tau * (46 * t + 3.45 * (1 - np.exp(-31 * t)))
        y = np.sin(p) * np.exp(-7 * t) + .29 * body * np.exp(-27 * t)
        if kind == "goal":
            y += (.38 * air + .55 * body) * np.exp(-6 * t)
            y += .44 * np.sin(math.tau * 73.42 * t) * np.exp(-2.7 * t)
    elif kind == "hat":
        y = np.diff(air, prepend=0) * np.exp(-41 * t)
    elif kind == "snare":
        y = (air - .3 * body + .3 * np.sin(1170 * t)) * np.exp(-13 * t)
    elif kind in ("kick", "save"):
        p = math.tau * (106 * t + 1.24 * (1 - np.exp(-58 * t)))
        y = np.sin(p) * np.exp(-24 * t) + .78 * body * np.exp(-45 * t)
        y += .51 * air * np.exp(-82 * t)
        if kind == "save":
            y = .5 * y + air * np.exp(-25 * t)
            y += .54 * np.roll(y, round(.034 * RATE))
    elif kind == "whistle":
        p = math.tau * (2340 * t + .53 * np.sin(54 * t) + 38 * t**2)
        y = (np.sin(p) + .56 * np.sin(1.031 * p)) * (.8 + .2 * np.cos(262 * t))
        y *= _ramp(t, .045) * _ramp(.65 - t, .12)
    else:
        offset = -.53
        y = (body + .26 * air) * _ramp(t, .53) ** 2 * np.exp(-13 * np.maximum(t - .53, 0))
    return offset, (y * _ramp(t, .002) * _ramp(t[-1] - t, .045)).astype(np.float32)


def _bar(index):
    """Schedule two seconds of the cue, including decay into the next bar."""
    notes = CHORDS[index % len(CHORDS)]
    base = index * BAR
    yield base, _note(notes[0], "bass"), .106, 0
    for pitch, pan in zip(notes[1:], (-.58, .54, -.13)):
        yield base, _note(pitch, "bow"), .057, pan
    for k in range(8):
        pitch = notes[(1, 2, 3, 2, 1, 3, 2, 3)[k]]
        yield base + .25 * k, _note(pitch, "pluck"), .059 if k % 2 else .079, .31 * (-1)**k
        if k in (0, 3, 4) or (index % 4 == 3 and k == 7):
            yield base + .25 * k, _effect("drum")[1], .24 if k == 0 else .146, 0
        if k % 2:
            yield base + .25 * k, _effect("hat")[1], .05, .39
        elif k in (2, 6):
            yield base + .25 * k, _effect("snare")[1], .078, -.18
    if index % 4 != 2:
        for k, beat in enumerate((0., .75, 1.5)):
            pitch = notes[((3, 2, 1), (2, 3, 2), (1, 2, 3), (1, 3, 2))[index % 4][k]]
            yield base + beat, _note(pitch + 12, "bell"), .067, .24


def _place(buf, sample, signal, gain, pan=0.):
    start, stop = max(0, sample), min(len(buf), sample + len(signal))
    if stop <= start:
        return
    part = signal[start - sample:stop - sample] * gain
    buf[start:stop, 0] += part * math.sqrt(1 - pan)
    buf[start:stop, 1] += part * math.sqrt(1 + pan)


def synthesize(path, duration, events):
    """Write a deterministic soundtrack in fixed-size blocks for long clips."""
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Audio duration must be positive and finite")
    events = list(events)
    if any(kind not in KINDS or not 0 <= at <= duration for at, kind in events):
        raise ValueError("Unknown sound event or timestamp outside the edit")
    total = round(duration * RATE)
    block = round(BAR * RATE)
    rng = np.random.default_rng(719)
    levels = {"whoosh": .109, "kick": .46, "save": .34, "whistle": .063, "goal": .43}
    with wave.open(str(path), "wb") as out:
        out.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
        for first in range(0, total, block):
            size = min(block, total - first)
            audio = np.zeros((size, 2), np.float32)
            now = np.arange(size) / RATE
            t = now + first / RATE
            bar = first // block
            for previous in range(max(0, bar - 1), bar + 1):
                for at, wavelet, gain, pan in _bar(previous):
                    sample = round(at * RATE) - first
                    _place(audio, sample, wavelet, gain, pan)
                    _place(audio, sample + 7440, wavelet, .17 * gain, -pan)
            crowd = np.full(size, .026)
            duck = np.ones(size)
            effects = np.zeros_like(audio)
            for at, kind in events:
                if at < t[0] - 6 or at > t[-1] + 2:
                    continue
                offset, signal = _effect(kind)
                _place(effects, round((at + offset) * RATE) - first, signal, levels[kind])
                if kind in ("goal", "save"):
                    age = t - at
                    intensity = .141 if kind == "goal" else .071
                    crowd += intensity * _ramp(age + .08, .34) * np.exp(-np.maximum(0, age - .54) / 1.14)
                    duck *= 1 - .64 * _ramp(age + .91, .64) * _ramp(.13 - age, .24)
            # Each block has an independent noise grid. Taper only the crowd
            # at its edges so a loud cheer cannot click at the join.
            crowd *= _ramp(now, .001) * _ramp(BAR - now, .001)
            for channel in range(2):
                roar = _noise(now, rng, 930) + .45 * _noise(now, rng, 3100) + .16 * _noise(now, rng, 8900)
                effects[:, channel] += roar * crowd
            audio *= duck[:, None]
            audio += effects
            fade = _ramp(t, .04) * _ramp(duration - t, min(.88, duration / 4))
            master = .88 * np.tanh(1.62 * audio) * fade[:, None]
            out.writeframesraw(np.rint(master * 32767).astype("<i2").tobytes())

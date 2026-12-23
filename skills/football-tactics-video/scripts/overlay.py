"""Broadcast graphics for one frame. Coordinates refer to the footage, never the footer."""

from bisect import bisect_left
from functools import lru_cache
from math import ceil, floor, hypot, sin

import numpy as np
from PIL import Image, ImageDraw, ImageFont

MINT = "#82F9E4"
GOLD = "#FFDA68"
AMBER = "#FFBD6E"
INK = "#051424"
WHITE = "#F9FEFF"
ARROWS = {"run": MINT, "pass": GOLD, "shot": "#FF8750"}


def _clamp(value, lo=0.0, hi=1.0):
    return max(lo, min(hi, value))


def _point(points, t):
    """Interpolate in source seconds. Never bridge a cut, occlusion or track boundary."""
    i = bisect_left(points, t, key=lambda p: p[0])
    if i < len(points) and t == points[i][0]:
        return None if None in points[i][1:] else tuple(points[i][1:])
    if not 0 < i < len(points):
        return None
    a, b = points[i - 1], points[i]
    if None in a or None in b:
        return None
    f = (t - a[0]) / (b[0] - a[0])
    return tuple(x + f * (y - x) for x, y in zip(a[1:], b[1:]))


@lru_cache(maxsize=16)
def _face(path):
    # TTC face order varies between Noto, Source Han and system collections.
    if str(path).lower().endswith((".ttc", ".otc")):
        for index in range(32):
            try:
                family, _ = ImageFont.truetype(path, 16, index=index).getname()
            except OSError:
                break
            if family.endswith((" SC", " 简", "CN", "简体")):
                return index
    return 0


@lru_cache(maxsize=64)
def _font(path, size):
    return ImageFont.truetype(path, max(1, size), index=_face(path))


def _measure(text, path, size, limit):
    """Fit single-line labels and cap pathological inputs before calling FreeType."""
    text = " ".join(str(text).split())[:240]
    size = max(1, round(size))
    face = _font(path, size)
    if face.getlength(text) > limit:
        minimum = max(1, round(size * 0.6))
        face = _font(path, max(minimum, int(size * limit / face.getlength(text))))
        if face.getlength(text) > limit:
            while text and face.getlength(text + "…") > limit:
                text = text[:-1]
            text += "…"
    return text, face, ceil(face.getlength(text))


def _center(draw, xy, text, font, color):
    left, top, right, bottom = font.getbbox(text)
    x, y = xy
    draw.text((round(x - (left + right) / 2), round(y - (top + bottom) / 2)),
              text, fill=color, font=font)


@lru_cache(maxsize=32)
def _halo(radius, strength):
    y, x = np.ogrid[-radius:radius + 1, -radius:radius + 1]
    r2 = (x * x + y * y) / (radius * radius)
    return Image.fromarray((np.clip(1 - r2, 0, 1) ** 2 * strength).astype("uint8"))


def _spotlights(image, players, focus):
    if not players:
        return
    w, h = image.size
    # Paint light through a soft mask, leaving broadcast graphics at the top intact.
    mask = Image.new("L", image.size, round(29 + 70 * focus))
    draw = ImageDraw.Draw(mask)
    draw.rectangle((0, 0, w, h * 0.085), fill=0)
    radius = max(1, round(w * (0.091 + 0.043 * focus)))
    beam = _halo(radius, 255)
    glow = _halo(radius, round(23 + 20 * focus))
    for (_, (x, y), _) in players:
        left, top = round(x - radius), round(y - radius - 0.038 * h)
        mask.paste(0, (left, top, left + beam.width, top + beam.height), beam)
    image.paste(INK, (0, 0, w, h), mask)
    for _, (x, y), color in players:
        left, top = round(x - radius), round(y - radius - 0.038 * h)
        tint = "#B5FF76" if color == MINT else color
        image.paste(tint, (left, top, left + glow.width, top + glow.height), glow)


def _layer(image, box, paint):
    """Supersample just the stroke bounds for crisp moving diagonals."""
    x0, y0, x1, y1 = box
    x0, y0 = max(0, floor(x0)), max(0, floor(y0))
    width = min(image.width, ceil(x1)) - x0
    height = min(image.height, ceil(y1)) - y0
    if width < 1 or height < 1:
        return
    tile = Image.new("RGBA", (width * 2, height * 2))
    paint(ImageDraw.Draw(tile), lambda x, y: (round(2 * (x - x0)), round(2 * (y - y0))))
    tile = tile.resize((width, height), Image.Resampling.LANCZOS)
    image.paste(tile, (x0, y0), tile)


def _arrow(image, start, end, spec, at):
    """Animate a curved path by arc length. Positive bend bows rightward passes down."""
    dx, dy = np.subtract(end, start)
    length = hypot(dx, dy)
    unit = image.width / 1280
    if length < max(4, unit * 10):
        return
    t = np.linspace(0, 1, 81)[:, None]
    normal = np.array([-dy, dx]) / length
    bend = _clamp(spec.get("bend", 0), -1, 1) * image.height
    path = start + t * np.array([dx, dy]) + 4 * t * (1 - t) * bend * normal
    arc = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
    duration = spec["end"] - spec["start"]
    q = _clamp((at - spec["start"]) / min(0.55, duration * 0.55))
    distance = arc[-1] * (1 - (1 - q) ** 3)
    if distance < 3:
        return

    def along(d):
        return np.array([np.interp(d, arc, path[:, axis]) for axis in (0, 1)])

    kind = spec["kind"]
    alpha = _clamp((spec["end"] - at) / min(0.16, duration / 4))
    head = min(distance * 0.48, max(7, unit * 17))
    tip, root = along(distance), along(distance - head)
    vector = tip - root
    wing = np.array([-vector[1], vector[0]]) * 0.55
    neck = root + vector * 0.28
    stop = distance - head * 0.72
    lines = []
    stride = max(8, 19 * unit) if kind == "run" else distance
    for d in np.arange(0, stop, stride):
        last = min(stop, d + stride * 0.6) if kind == "run" else stop
        middle = path[(arc > d) & (arc < last)]
        lines.append([along(d), *middle, along(last)])
    width = max(2, round(unit * 8))

    def paint(draw, xy):
        for color, weight in ((INK + f"{round(155*alpha):02x}", width + 4),
                              (ARROWS[kind] + f"{round(255*alpha):02x}", width)):
            for line in lines:
                draw.line([xy(*p) for p in line], fill=color, width=weight, joint="curve")
            scale = 1.12 if weight > width else 1
            draw.polygon([xy(*p) for p in (tip, root + wing * scale, neck, root - wing * scale)],
                         fill=color)

    _layer(image, (*path.min(axis=0) - head, *path.max(axis=0) + head), paint)


def _marker(image, pos, color, ball=False, pulse=0.0):
    x, y = pos
    unit = image.width / 1280
    rx = max(4, unit * (13 if ball else 27 + 3 * pulse))
    ry = rx if ball else rx * 0.31
    thickness = max(2, round(5 * unit))

    def paint(draw, xy):
        rect = (*xy(x - rx, y - ry), *xy(x + rx, y + ry))
        draw.ellipse(rect, outline=INK + "B0", width=thickness + 3)
        draw.ellipse(rect, outline=color, width=thickness)
        draw.arc(rect, 8, 172, fill=WHITE, width=max(1, thickness // 2))
        if not ball and pulse > 0:
            outer = (*xy(x - rx * 1.17, y - ry * 1.4), *xy(x + rx * 1.17, y + ry * 1.4))
            draw.ellipse(outer, outline=color + "90", width=max(1, thickness // 2))

    _layer(image, (x - 1.3*rx, y - 1.7*ry, x + 1.3*rx, y + 1.7*ry), paint)


def _trail(image, track, source):
    points = track["points"]
    # Stop precisely at an occlusion even when it falls between sample times.
    i = bisect_left(points, source, key=lambda p: p[0])
    times = np.linspace(source, source - 0.30, 12)
    previous = None
    draw = ImageDraw.Draw(image, "RGBA")
    for index, t in enumerate(times):
        while i and points[i - 1][0] >= t:
            i -= 1
            if points[i][1] is None:
                return
        point = _point(points, t)
        if point is None:
            break
        p = (point[0] * image.width, point[1] * image.height)
        if previous is not None:
            a = 1 - index / len(times)
            draw.line([previous, p], fill=(255, 219, 96, round(220*a)),
                      width=max(1, round(4 * a * image.width / 1280)))
        previous = p


def _labels(image, players, font_path):
    w, h = image.size
    u = w / 1280
    draw = ImageDraw.Draw(image, "RGBA")
    occupied = [(x - 16*u, y - 38*u, x + 16*u, y + 7*u) for _, (x, y), _ in players]
    for track, (x, y), color in players:
        label, number = track.get("label", ""), str(track.get("number", ""))
        if not (label or number):
            continue
        label, face, tw = _measure(label, font_path, 25*u, w*0.28)
        number, digits, nw = _measure(number, font_path, 22*u, w*0.065)
        badge = max(29*u, nw + 7*u) if number else 0
        width, height = tw + badge + (21 if label else 8)*u, 39*u
        dx, dy = track.get("offset", [0, -0.14])
        offsets = [(dx*w, dy*h), (0, 65*u), (0, -94*u),
                   (width*0.7, -73*u), (-width*0.7, -73*u)]
        for sx, sy in offsets:
            left = _clamp(x + sx - width/2, 9*u, w - width - 9*u)
            top = _clamp(y + sy - height/2, h*0.09, h - height - 8*u)
            right, bottom = left + width, top + height
            if "offset" in track or not any(left < r and right > l and top < b and bottom > t
                                             for l, t, r, b in occupied):
                break
        occupied.append((left - 4*u, top - 3*u, right + 4*u, bottom + 3*u))
        cy, cx = top + height/2, left + width/2
        draw.line([(x, y + (14 if cy > y else -41)*u), (cx, cy)], color + "C0",
                  width=max(1, round(1.3*u)))
        draw.rounded_rectangle((left, top, right, bottom), 5*u, fill=INK + "E9")
        if number:
            draw.rounded_rectangle((left + 4*u, top + 4*u, left + badge + 4*u,
                                    bottom - 4*u), 3*u, fill=color)
            _center(draw, (left + 4*u + badge/2, cy), number, digits, INK)
        if label:
            _center(draw, (cx + badge/2, cy), label, face, WHITE)


def _footer(image, scene, at, progress, font_path):
    w, h = image.size
    u, extra = w/1280, 2*round(w/30)
    output = Image.new("RGB", (w, h + extra), INK)
    output.paste(image)
    draw = ImageDraw.Draw(output)
    draw.line((0, h, w, h), fill="#456477")
    cy, left = h + extra * 0.46, 31*u
    for key, size, color, limit in [("minute", 35, GOLD, .12), ("title", 28, WHITE, .24)]:
        if scene.get(key):
            text, font, width = _measure(scene[key], font_path, size*u, w*limit)
            _center(draw, (left + width/2, cy), text, font, color)
            left += width + 25*u
    if scene.get("minute") or scene.get("title"):
        draw.line((left, cy - 18*u, left, cy + 18*u), fill="#537385", width=max(1, round(2*u)))
        left += 27*u
    caption = next((s for start, s in reversed(scene.get("captions", [])) if at >= start), "")
    if caption:
        text, font, width = _measure(caption, font_path, 32*u, w - left - 25*u)
        _center(draw, (left + width/2, cy), text, font, WHITE)
    strip = output.height - max(2, round(u * 4))
    draw.rectangle((0, strip, w, output.height), "#324F60")
    if progress > 0:
        draw.rectangle((0, strip, round(w * _clamp(progress)), output.height), GOLD)
    return output


def draw_frame(image, scene, at, source, progress, font_path):
    """Render an RGB frame. at controls cues, source controls tracked positions."""
    image = image.convert("RGB")
    w, h = image.size
    players, balls, positions = [], [], {}
    for name, track in scene.get("tracks", {}).items():
        if "show" in track and not track["show"][0] <= at < track["show"][1]:
            continue
        point = _point(track["points"], source)
        if point is None:
            continue
        pos = positions[name] = (w * point[0], h * point[1])
        if track["kind"] == "ball":
            balls.append((track, pos))
        else:
            players.append((track, pos, AMBER if track.get("side") == "defend" else MINT))

    def resolve(endpoint):
        if isinstance(endpoint, str):
            return positions.get(endpoint)
        return w * endpoint[0], h * endpoint[1]

    focus = max((min(1, (at-a)/.22, (b-at)/.22) for a, b in scene.get("focus", [])
                 if a <= at < b), default=0)
    _spotlights(image, players, focus)
    for track, pos in balls:
        _trail(image, track, source)
    for spec in scene.get("arrows", []):
        if spec["start"] <= at < spec["end"]:
            start, end = resolve(spec["from"]), resolve(spec["to"])
            if start and end:
                _arrow(image, start, end, spec, at)
    for _, pos, color in players:
        _marker(image, pos, color, pulse=focus * (.8 + .2*sin(at*5)))
    for _, pos in balls:
        _marker(image, pos, GOLD, ball=True)
    _labels(image, players, font_path)
    return _footer(image, scene, at, progress, font_path)

"""Broadcast graphics for one frame. Coordinates refer to the footage, never the footer."""

from bisect import bisect_left
from functools import lru_cache
from math import ceil, floor, hypot, sin

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

MINT = "#82F9E4"
GOLD = "#FFDA68"
AMBER = "#FFBD6E"
INK = "#051424"
WHITE = "#F9FEFF"
ARROWS = {"run": MINT, "pass": GOLD, "shot": "#FF8750", "risk": "#FF675B", "option": "#82F369"}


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


def _measure(text, path, size, limit, floor_size=1):
    """Fit single-line labels and cap pathological inputs before calling FreeType."""
    text = " ".join(str(text).split())[:240]
    size = max(1, round(size))
    face = _font(path, size)
    if face.getlength(text) > limit:
        minimum = max(1, round(size * 0.6), floor_size)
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


@lru_cache(maxsize=8)
def _feather(w, h, radius):
    """Protect the scoreboard inside its box. Blend only the surrounding margin."""
    x = np.minimum(np.arange(w), np.arange(w)[::-1])
    y = np.minimum(np.arange(h), np.arange(h)[::-1])
    a = np.minimum(np.minimum(y[:, None], x) / radius, 1)
    return Image.fromarray((255 * a*a*(3-2*a)).astype("uint8"))


def _spotlights(image, players, focus, scoreboard=None):
    if not players:
        return
    w, h = image.size
    if scoreboard is not None:
        margin = max(3, round(w * .012))
        x1, y1, x2, y2 = scoreboard
        box = (floor(w*x1) - margin, floor(h*y1) - margin,
               ceil(w*x2) + margin, ceil(h*y2) + margin)
        original = image.crop(box)
    mask = Image.new("L", image.size, round(29 + 70 * focus))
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

    if scoreboard is not None:
        image.paste(original, box, _feather(*original.size, margin))


def _turf_alpha(crop):
    """Prefer green turf over kits and boots, falling back on non-grass views."""
    red, green, blue = np.asarray(crop.convert("RGB"), dtype=np.int16).transpose(2, 0, 1)
    excess = green - np.maximum(red, blue)
    if (excess > 10).mean() < .28:
        return None
    return Image.fromarray(np.clip((excess - 3) * 15, 0, 255).astype("uint8"))


def _layer(image, box, paint, turf=None):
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
    alpha = tile.getchannel("A")
    if turf is not None:
        grass = _turf_alpha(turf.crop((x0, y0, x0 + width, y0 + height)))
        if grass is not None:
            alpha = ImageChops.multiply(alpha, grass)
    image.paste(tile, (x0, y0), alpha)


def _arrow(image, start, end, spec, at, crop_scale=1.0):
    """Animate a curved path by arc length. Positive bend bows rightward passes down."""
    dx, dy = np.subtract(end, start)
    length = hypot(dx, dy)
    unit = image.width / 1280 * crop_scale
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
    dashed = kind in ("run", "risk", "option")
    stride = max(8, 19 * unit) if dashed else distance
    for d in np.arange(0, stop, stride):
        last = min(stop, d + stride * 0.6) if dashed else stop
        middle = path[(arc > d) & (arc < last)]
        lines.append([along(d), *middle, along(last)])
    width = max(2, round(unit * 8))

    def paint(draw, xy):
        for color, weight in ((INK + f"{round(155*alpha):02x}", width + round(4*crop_scale)),
                              (ARROWS[kind] + f"{round(255*alpha):02x}", width)):
            for line in lines:
                draw.line([xy(*p) for p in line], fill=color, width=weight, joint="curve")
            scale = 1.12 if weight > width else 1
            draw.polygon([xy(*p) for p in (tip, root + wing * scale, neck, root - wing * scale)],
                         fill=color)

    _layer(image, (*path.min(axis=0) - head, *path.max(axis=0) + head), paint)


def _marker(image, pos, color, ball=False, pulse=0.0, turf=None, crop_scale=1.0):
    x, y = pos
    unit = image.width / 1280 * crop_scale
    rx = max(4, unit * (13 if ball else 27 + 3 * pulse))
    ry = rx if ball else rx * 0.31
    thickness = max(2, round(5 * unit))

    def paint(draw, xy):
        rect = (*xy(x - rx, y - ry), *xy(x + rx, y + ry))
        draw.ellipse(rect, outline=INK + "B0", width=thickness + round(3*crop_scale))
        draw.ellipse(rect, outline=color, width=thickness)
        draw.arc(rect, 8, 172, fill=WHITE, width=max(1, thickness // 2))
        if not ball and pulse > 0:
            outer = (*xy(x - rx * 1.17, y - ry * 1.4), *xy(x + rx * 1.17, y + ry * 1.4))
            draw.ellipse(outer, outline=color + "90", width=max(1, thickness // 2))

    _layer(image, (x - 1.3*rx, y - 1.7*ry, x + 1.3*rx, y + 1.7*ry), paint, turf)


def _trail(image, track, source, crop_scale=1.0):
    points = track["points"]
    unit = image.width / 1280 * crop_scale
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
                      width=max(1, round(4 * a * unit)))
        previous = p


def _label_center(x, y, width, height, track, occupied, frame_size, previous, at):
    """Stick to the last clear slot. Shift offset gradually, preserving player motion."""
    w, h = frame_size
    u = w / 1280
    dx, dy = track.get("offset", [0, -.14])
    home = (dx*w, dy*h)
    slots = [home, (0, home[1] - 54*u), (0, home[1] + 54*u),
             (width*.75, -73*u), (-width*.75, -73*u), (0, 65*u)]
    indices = list(range(len(slots))) if "offset" not in track else [0]
    sticky = previous is not None and 0 <= at - previous[0] <= .2
    if sticky and previous[1] in indices:
        indices.remove(previous[1])
        indices.insert(0, previous[1])

    def fit(ax, ay):
        return (_clamp(x + ax, width/2 + 9*u, w - width/2 - 9*u),
                _clamp(y + ay, height/2 + 8*u, h - height/2 - 8*u))

    # Reserve a small buffer so offsets begin moving before the labels meet.
    for i in indices:
        cx, cy = fit(*slots[i])
        pad = 24*u if sticky and i == previous[1] else 30*u
        if not any(cx - width/2 - pad < r and cx + width/2 + pad > l and
                   cy - height/2 - 3*u < b and cy + height/2 + 3*u > t
                   for l, t, r, b in occupied):
            break
    else:
        i = indices[0]
    sx, sy = slots[i]
    if sticky:
        _, _, px, py = previous
        step = 300 * u * (at - previous[0])
        mix = min(1, step / max(.001, hypot(sx - px, sy - py)))
        sx, sy = px + (sx - px)*mix, py + (sy - py)*mix
    return fit(sx, sy), (at, i, sx, sy)


def _labels(image, players, font_path, state, at, scoreboard=None, reserved=(), portrait=False):
    w, h = image.size
    u = w / 1280
    draw = ImageDraw.Draw(image, "RGBA")
    occupied = [(x - 16*u, y - 38*u, x + 16*u, y + 7*u) for _, (x, y), _ in players]
    occupied.extend(reserved)
    badges = []
    if scoreboard is not None:
        occupied.append(tuple(v*s for v, s in zip(scoreboard, (w, h, w, h))))
    for track, (x, y), color in players:
        label, number = track.get("label", ""), str(track.get("number", ""))
        if not (label or number):
            continue
        # In a vertical composition truncate long names before shrinking below
        # the reading floor. Text is rasterized after all crop and zoom transforms.
        mobile = w/1080
        if portrait:
            minimum = ceil(32*mobile)
            label, face, tw = _measure(label, font_path, 36*mobile, w*.36, minimum)
            number, digits, nw = _measure(number, font_path, 32*mobile, w*.085, minimum)
            badge = max(42*mobile, nw + 10*mobile) if number else 0
            width, height = tw + badge + (26 if label else 8)*mobile, 54*mobile
        else:
            label, face, tw = _measure(label, font_path, 25*u, w*0.28)
            number, digits, nw = _measure(number, font_path, 22*u, w*0.065)
            badge = max(29*u, nw + 7*u) if number else 0
            width, height = tw + badge + (21 if label else 8)*u, 39*u
        name = track["_name"]
        (cx, cy), state[name] = _label_center(x, y, width, height, track, occupied,
                                               image.size, state.get(name), at)
        left, top = cx - width/2, cy - height/2
        right, bottom = left + width, top + height
        occupied.append((left - 4*u, top - 3*u, right + 4*u, bottom + 3*u))
        draw.line([(x, y + (14 if cy > y else -41)*u), (cx, cy)], color + "C0",
                  width=max(1, round(1.3*u)))
        badges.append((left, top, right, bottom, badge, color, label, face, number, digits))

    # Paint leader lines first so the back player's line never crosses another name.
    for left, top, right, bottom, badge, color, label, face, number, digits in badges:
        cx, cy = (left + right)/2, (top + bottom)/2
        draw.rounded_rectangle((left, top, right, bottom), 5*u, fill=INK + "E9")
        if number:
            draw.rounded_rectangle((left + 4*u, top + 4*u, left + badge + 4*u,
                                    bottom - 4*u), 3*u, fill=color)
            _center(draw, (left + 4*u + badge/2, cy), number, digits, INK)
        if label:
            _center(draw, (cx + badge/2, cy), label, face, WHITE)


def footer_height(width, two_lines=False):
    return 2*round(width/30) + (2*round(width/64) if two_lines else 0)


def _tags(scene, w, font_path):
    u, left = w/1280, 31*w/1280
    tags = []
    for key, size, color, limit in [("minute", 35, GOLD, .12), ("title", 28, WHITE, .24)]:
        if scene.get(key):
            text, font, width = _measure(scene[key], font_path, size*u, w*limit)
            tags.append((left + width/2, text, font, color))
            left += width + 25*u
    return tags, left + (27*u if tags else 0)


def needs_two_lines(scene, width, font_path):
    """Preflight all captions so a scene change cannot alter the output frame size."""
    _, left = _tags(scene, width, font_path)
    limit = width - left - 25*width/1280
    face = _font(font_path, round(32*width/1280))
    return any("\n" in text or face.getlength(text[:240]) > limit or len(text) > 240
               for _, text in scene.get("captions", []))


@lru_cache(maxsize=128)
def _caption_rows(text, path, w, limit, two_lines):
    """Keep manual line breaks. Prefer balanced phrases over splitting words."""
    u = w/1280
    parts = [" ".join(line.split()) for line in text[:240].splitlines() if line.strip()]
    text = " ".join(parts)
    large = round(32*u)
    face = _font(path, large)
    if len(text) < 2 or not two_lines or (len(parts) < 2 and face.getlength(text) <= limit):
        row, face, _ = _measure(text, path, large, limit)
        return (row,), face
    if len(parts) == 2:
        rows = tuple(parts)
    else:
        # Break near the typographic midpoint, with a bonus for phrase boundaries.
        widths = np.cumsum([face.getlength(c) for c in text])

        def badness(i):
            a, b = text[:i].rstrip()[-1], text[i:].lstrip()[0]
            split_word = a.isascii() and a.isalnum() and b.isascii() and b.isalnum() and not (
                text[i-1].isspace() or text[i].isspace())
            split_measure = (a == "约" and b.isdigit()) or (a.isdigit() and b in "米秒分码")
            penalty = (8 if b in "，。？！、：；,.!?）”" or a in "（“" else
                       6 if split_word or split_measure else
                       -4 if a in "。！？!?" else -1 if a in "，、；,:" else 0)
            longer = max(widths[i-1], widths[-1] - widths[i-1])
            return longer + large*penalty + 8*max(0, longer*.75 - limit)

        split = min(range(1, len(text)), key=badness)
        rows = (text[:split].rstrip(), text[split:].lstrip())
    minimum = max(1, round(24*u))
    while face.size > minimum and any(face.getlength(r) > limit for r in rows):
        face = _font(path, face.size - 1)
    # Very long copy should be split into separate cues at authoring time.
    fitted = []
    for row in rows:
        if face.getlength(row) > limit:
            while row and face.getlength(row + "…") > limit:
                row = row[:-1]
            row += "…"
        fitted.append(row)
    return tuple(fitted), face


def _footer(image, scene, at, progress, font_path):
    w, h = image.size
    two = scene.get("_two_lines", False)
    u, extra = w/1280, footer_height(w, two)
    output = Image.new("RGB", (w, h + extra), INK)
    output.paste(image)
    draw = ImageDraw.Draw(output)
    draw.line((0, h, w, h), fill="#456477")
    cy = h + extra * .46
    tags, left = _tags(scene, w, font_path)
    for x, text, face, color in tags:
        _center(draw, (x, cy), text, face, color)
    if tags:
        x = left - 27*u
        draw.line((x, cy - 18*u, x, cy + 18*u), fill="#537385", width=max(1, round(2*u)))
    caption = next((s for start, s in reversed(scene.get("captions", [])) if at >= start), "")
    if caption and caption.strip():
        rows, face = _caption_rows(caption, font_path, w, w - left - 25*u, two)
        for i, row in enumerate(rows):
            y = cy + (i - (len(rows)-1)/2) * 42*u
            _center(draw, (left + face.getlength(row)/2, y), row, face, WHITE)
    strip = output.height - max(2, round(u * 4))
    draw.rectangle((0, strip, w, output.height), "#324F60")
    if progress > 0:
        draw.rectangle((0, strip, round(w * _clamp(progress)), output.height), GOLD)
    return output


def draw_frame(image, scene, at, source, progress, font_path):
    """Render an RGB frame. at controls cues, source controls tracked positions."""
    raw = image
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
            players.append((dict(track, _name=name), pos, AMBER if track.get("side") == "defend" else MINT))

    def resolve(endpoint):
        if isinstance(endpoint, str):
            return positions.get(endpoint)
        return w * endpoint[0], h * endpoint[1]

    focus = max((min(1, (at-a)/.22, (b-at)/.22) for a, b in scene.get("focus", [])
                 if a <= at < b), default=0)
    scoreboard = scene.get("scoreboard")
    _spotlights(image, players, focus, scoreboard)
    # Stroke sizes follow the crop. Coordinates are already projected, and
    # typography, scoreboards and measurement labels stay in output pixels.
    crop_scale = scene.get("_crop_scale", 1.0)
    for track, pos in balls:
        _trail(image, track, source, crop_scale=crop_scale)
    for spec in scene.get("arrows", []):
        if spec["start"] <= at < spec["end"]:
            start, end = resolve(spec["from"]), resolve(spec["to"])
            if start and end:
                _arrow(image, start, end, spec, at, crop_scale=crop_scale)
    reserved = []
    if scene.get("_decorate"):
        reserved = scene["_decorate"](image, positions, at, source, font_path) or []
    for _, pos, color in players:
        _marker(image, pos, color, pulse=focus * (.8 + .2*sin(at*5)), turf=raw,
                crop_scale=crop_scale)
    for _, pos in balls:
        _marker(image, pos, GOLD, ball=True, crop_scale=crop_scale)
    _labels(image, players, font_path, scene.setdefault("_label_state", {}), at, scoreboard,
            reserved, scene.get("_portrait", False))
    return _footer(image, scene, at, progress, font_path)

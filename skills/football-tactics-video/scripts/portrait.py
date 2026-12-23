"""Portrait layout for a full view or a taller, pre-annotated action crop."""
from functools import lru_cache
from math import ceil

from PIL import Image, ImageDraw

from cards import _background
from overlay import GOLD, MINT, WHITE, _clamp, _font, _measure, footer_height


@lru_cache(maxsize=4)
def _canvas(w, h, action=False):
    """Chalk markings extend beyond the safe text area. No invented ball positions."""
    image = _background(w, h).copy()
    layer = Image.new("RGBA", (2*w, 2*h))
    d = ImageDraw.Draw(layer)
    pen = max(2, round(w*.004))

    def line(points, color="#80BACC38"):
        d.line([(round(2*x*w), round(2*y*h)) for x, y in points], fill=color, width=pen)

    # Off-centre halfway line and circle.
    cx, cy, r = round(1.74*w), round(.096*h), round(.38*w)
    d.ellipse((cx-r, cy-r, cx+r, cy+r), outline="#88D8CA38", width=pen)
    d.ellipse((cx-3*pen, cy-3*pen, cx+3*pen, cy+3*pen), fill="#88D8CA66")
    line([(.5, -.05), (1.08, .104)], "#88D8CA38")
    # Touchline perspective at the bottom, leaving space for platform controls.
    line([(-.05, .946), (1.04, .863)])
    line([(.24, 1.02), (.30, .92), (.77, .884), (.89, 1.02)])
    line([(.407, 1.02), (.43, .967), (.67, .947), (.72, 1.02)])
    points = []
    for i in range(41):
        t = i / 40
        x = .393 + t*.235
        points.append((x, .942 - x*.076 - .033*4*t*(1-t)))
    line(points)
    if action:
        # Clear the lower chalk lines behind subtitles on a tall action crop.
        d.rectangle((0, h, 2*w, 2*h), fill=(0, 0, 0, 0))
    image.paste(layer.resize((w, h), Image.Resampling.LANCZOS), (0, 0),
                layer.getchannel("A").resize((w, h), Image.Resampling.LANCZOS))
    return image


@lru_cache(maxsize=128)
def _typeset(text, font_path, span, size):
    """Balance up to three lines. Prefer sentence boundaries and retain manual breaks."""
    parts = [" ".join(chunk.split()) for chunk in text[:240].splitlines() if chunk.strip()]
    if len(parts) > 3:
        parts = [" ".join(parts)]
    minimum = max(1, round(size*.68))
    for px in range(size, minimum - 1, -1):
        face = _font(font_path, px)
        widths = [face.getlength(line) for line in parts]
        splits = [ceil(v / span) for v in widths]
        if sum(splits) > 3 and px != minimum:
            continue
        rows = []
        for line, count in zip(parts, splits):
            while count > 1 and len(rows) < 2:
                target = face.getlength(line) / count
                # Independent glyph widths provide fast candidate ranking.
                total, best, split = 0, float("inf"), 1
                for i, char in enumerate(line[:-1], 1):
                    total += face.getlength(char)
                    if total > span:
                        break
                    following = line[i]
                    cost = abs(total - target)
                    if following in "，。；！？、：,.!?" or char in "（“":
                        cost += 5*px
                    elif char in "。！？!?":
                        cost -= 3*px
                    elif char in "，；、：,." or char.isspace():
                        cost -= 1.4*px
                    elif char.isascii() and char.isalnum() and following.isascii() and following.isalnum():
                        cost += 3*px
                    if cost < best:
                        best, split = cost, i
                rows.append(line[:split].rstrip())
                line = line[split:].lstrip()
                count -= 1
            rows.append(line)
        if len(rows) <= 3 and all(face.getlength(r) <= span for r in rows):
            return rows, face
    rows = rows[:2] + [" ".join(rows[2:])] if len(rows) > 3 else rows
    for i, row in enumerate(rows):
        if face.getlength(row) > span:
            while row and face.getlength(row + "…") > span:
                row = row[:-1]
            rows[i] = row + "…"
    return rows, face


def portrait(frame, scene, at, progress, title, output_height, font_path):
    """Remove only the landscape footer. Fit all of the playing area to the canvas."""
    w, h = frame.width, output_height
    height = frame.height - footer_height(w, scene.get("_two_lines", False))
    field = frame.crop((0, 0, w, height))
    action = bool(scene.get("_action_crop"))
    # A 4:5 crop fills 1080×1350 of the 1080×1920 canvas at native pixel size.
    # Reserve extra space below it for up to three lines and mobile controls.
    max_height = round(1.25*w) if action else round(.54*h)
    if height > max_height:
        field.thumbnail((w, max_height), Image.Resampling.LANCZOS)
    top = round((h-field.height)*.36 if action else .447*h - field.height*.5)
    bottom = top + field.height
    image = _canvas(w, h, action).copy()
    image.paste(field, ((w-field.width)//2, top))
    draw = ImageDraw.Draw(image)
    left, right = round(.065*w), round(.935*w)
    span = right - left
    chapter = scene.get("title") or title or ""
    minute = scene.get("minute", "")
    eyebrow = title if title and title != chapter else ""
    u = w if action else min(w, top/.395)

    def label(x, y, msg, size, limit, color, align="l"):
        text, face, width = _measure(msg, font_path, size, limit)
        draw.text((round(x), round(y)), text, font=face, anchor=align+"m", fill=color)
        return width

    if eyebrow:
        y = top*.275 if action else top - .269*u
        for i, color in enumerate((GOLD, MINT)):
            x = left + i*.016*u
            draw.polygon([(x, y+.014*u), (x+.01*u, y-.014*u),
                          (x+.021*u, y-.014*u), (x+.011*u, y+.014*u)], fill=color)
        label(left+.053*u, y, eyebrow, (.038 if action else .041)*u, span-.053*u, MINT)

    y = top*(.665 if eyebrow else .5) if action else top - .143*u
    available = span
    if minute and minute not in chapter and minute not in eyebrow:
        used = label(right, y, minute, .057*u, span*.25, GOLD, "r")
        available -= used + .042*u
    if chapter:
        label(left, y, chapter, (.068 if action else .088)*u, available, WHITE)

    thickness = max(2, round(.006*w))
    draw.rectangle((0, bottom, w-1, bottom+thickness-1), "#265064")
    completed = round(_clamp(progress)*w)
    if completed:
        draw.rectangle((0, bottom, completed-1, bottom+thickness-1), GOLD)

    text = next((s for start, s in reversed(scene.get("captions", [])) if start <= at), "")
    if text.strip():
        rows, face = _typeset(text, font_path, span, round((.055 if action else .060)*w))
        first = bottom + (min(.114*w, .20*(h-bottom)) if action else .114*w)
        for i, row in enumerate(rows):
            y = first + i*face.size*1.45
            draw.text((left, round(y)), row, font=face, fill=WHITE, anchor="lm")
    return image

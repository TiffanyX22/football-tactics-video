"""Opening and player-rating graphics for landscape and vertical edits."""
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw

from overlay import GOLD, INK, MINT, WHITE, _measure

FIELD = ("attack", "passing", "movement", "defense", "tactics", "decisions")
KEEPER = ("stopping", "positioning", "handling", "passing", "decisions")
WEIGHTS = {"forward": (35, 15, 25, 5, 10, 10), "midfield": (15, 30, 20, 15, 10, 10),
           "defender": (5, 15, 10, 35, 25, 10), "keeper": (40, 20, 15, 15, 10)}
MUTED = "#A6C5CE"


def player_score(player):
    """Scores are editorial inputs. Never infer missing categories from highlights."""
    from project import numeric, require

    def rating(value):
        require(numeric(value) and 0 <= value <= 10, "Expected rating between 0 and 10")
        return Decimal(str(value))

    if "score" in player:
        require("components" not in player, "Use score or components, not both")
        result = rating(player["score"])
    else:
        role, values = player.get("position"), player.get("components")
        require(isinstance(role, str) and role in WEIGHTS, "Provide a score or a valid position")
        keys = KEEPER if role == "keeper" else FIELD
        require(isinstance(values, dict) and set(values) == set(keys),
                f"Expected {role} components: {', '.join(keys)}")
        result = sum(rating(values[k]) * w for k, w in zip(keys, WEIGHTS[role])) / 100
    return float(result.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def validate_cards(data):
    from project import numeric, require

    def text(row, key, optional=False):
        if optional and key not in row:
            return
        require(isinstance(row.get(key), str) and row[key].strip(), f"Expected nonempty {key}")

    for key, seconds in (("intro", 2), ("ratings", 5)):
        if key not in data:
            continue
        card = data[key]
        require(isinstance(card, dict), f"{key} must be an object")
        duration = card.get("duration", seconds)
        require(numeric(duration) and duration >= 1 / data.get("fps", 25),
                f"{key} duration must allow at least one frame")
        if key == "intro":
            text(card, "title")
            text(card, "kicker", True)
            text(card, "subtitle", True)
        else:
            text(card, "scope", True)
            text(card, "summary", True)
            players = card.get("players")
            require(isinstance(players, list) and 1 <= len(players) <= 6, "Expected 1–6 players")
            for p in players:
                require(isinstance(p, dict), "Each rating must be an object")
                text(p, "name")
                text(p, "reason")
                text(p, "badge", True)
                player_score(p)


def card_scenes(data):
    def scene(key, seconds):
        if key not in data:
            return None
        content = data[key]
        return {"title": content["title"] if key == "intro" else "球员评分",
                "_card": key, "_content": content,
                "_frames": round(content.get("duration", seconds) * data.get("fps", 25))}
    return scene("intro", 2), scene("ratings", 5)


@lru_cache(maxsize=3)
def _background(w, h):
    y, x = np.mgrid[0:1:144j, 0:1:224j]
    glow = np.exp(-3 * ((x - .93)**2 + (y - .27)**2))
    rgb = np.array([5, 16, 32]) + glow[..., None] * [4, 47, 42]
    return Image.fromarray(rgb.astype("uint8")).resize((w, h), Image.Resampling.BICUBIC)


@lru_cache(maxsize=2)
def _pitch(size):
    """Original chalkboard motif. Supersample thin oblique lines."""
    n = size * 2
    tile = Image.new("RGBA", (n, n))
    d = ImageDraw.Draw(tile)
    lw = max(2, round(.004 * n))

    def p(x, y):
        return round(n * (.26 + .72 * x - .22 * y)), round(n * (.04 + .71 * y + .14 * x))

    def line(points, color="#3A797C"):
        d.line([p(*point) for point in points], fill=color, width=lw)

    for i in range(0, 10, 2):
        a, b = i / 10, (i + 1) / 10
        d.polygon([p(0, a), p(1, a), p(1, b), p(0, b)], fill="#16434E")
    line([(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)])
    for x, y in ((.20, .32), (.36, .11), (.445, -.045)):
        line([(x, 0), (x, y), (1 - x, y), (1 - x, 0)])
    for a, b, r, cy in ((.22, .78, .165, .215), (1, 2, .16, 1)):
        angle = np.linspace(a * np.pi, b * np.pi, 48)
        line(zip(.5 + r * np.cos(angle), cy + r * np.sin(angle)))
    for x, y in ((.30, .44), (.58, .53), (.74, .29), (.50, .09)):
        u, v = p(x, y)
        r = n * .023
        d.ellipse((u-r, v-r, u+r, v+r), outline="#79A5AB", width=lw)
    route = [(.23, .84), (.76, .70), (.49, .33), (.54, .01)]
    line(route[:3], MINT)
    line(route[2:], GOLD)
    for i, (x, y) in enumerate(route):
        u, v = p(x, y)
        color = GOLD if i == 3 else MINT
        for r, fill in ((n*.035, INK), (n*.017, color)):
            d.ellipse((u-r, v-r, u+r, v+r), fill=fill, outline=color, width=lw)
    return tile.resize((size, size), Image.Resampling.LANCZOS)


def draw_card(scene, width, height, font_path, at):
    w, h, card = width, height, scene["_content"]
    tall = h > w
    image = _background(w, h).copy()
    d = ImageDraw.Draw(image)
    u = min(w, h * 1.55)
    left, right = round(w * .065), round(w * .935)
    line = max(1, round(.002 * u))
    progress = min(1, max(0, at / .48))
    rise = round(u * .024 * (1 - progress) ** 3)

    def text(x, y, msg, size, limit, color=WHITE, align="l"):
        if msg:
            label, face, _ = _measure(msg, font_path, size, limit)
            d.text((round(x), round(y)), label, font=face, anchor=align+"m", fill=color)

    def accent(x, y):
        for i, color in enumerate((GOLD, MINT)):
            a = x + i * u * .015
            d.polygon([(a, y+u*.012), (a+u*.009, y-u*.012),
                       (a+u*.018, y-u*.012), (a+u*.009, y+u*.012)], fill=color)

    if scene["_card"] == "intro":
        size = round(min(.81*w, .47*h) if tall else min(.47*w, .88*h))
        tile = _pitch(size)
        x, y = ((w-size)//2, round(h*.465)) if tall else (round(.51*w), (h-size)//2)
        image.paste(tile, (x + rise, y), tile)
        span = right-left if tall else .45*w
        y = h*(.16 if tall else .294) + rise
        accent(left, y)
        text(left+.049*u, y, card.get("kicker", "战术复盘"), u*(.039 if tall else .025),
             span - .055*u, MINT)
        text(left, y + u*.118, card["title"], u*(.113 if tall else .086), span)
        text(left, y + u*.215, card.get("subtitle"), u*(.049 if tall else .032), span, MUTED)
        y += u*.286
        d.line((left, y, left+span, y), fill="#345665", width=line)
        d.line((left, y, left+span*.31*progress, y), fill=GOLD, width=2*line)
        return image

    players = card["players"]
    y = h * (.094 if tall else .115)
    accent(left, y)
    text(left+.05*u, y, "球员评分", u*(.069 if tall else .048), .55*w)
    scope = card.get("scope", "仅据所选片段 · 主观评价")
    if tall:
        text(left, y+u*.092, scope, u*.035, right-left, MUTED)
    else:
        text(right, y, scope, u*.022, .53*w, MUTED, "r")
    y0, y1 = h * .19, h * (.835 if card.get("summary") else .89)
    row = min((y1-y0)/len(players), u*(.245 if tall else .125))
    top = (y0 + y1 - len(players)*row)/2
    d.line((left, top, right, top), fill="#49787D", width=line)
    for i, p in enumerate(players):
        dy = round(min(.12*row, rise * (1 + .06*i)))
        cy = top + row * (i + .5)
        end = round(cy + .5*row)
        score = player_score(p)
        badge = p.get("badge", "")
        color = GOLD if badge else MINT if score >= 7 else "#FFAD87"
        if badge:
            d.rectangle((left, top+i*row+line, right, end), fill="#163D48")
            d.rectangle((left, top+i*row+line, left+.004*u, end), fill=color)
        a = left + .016*u
        fs = min(.046*u, row*.24) if tall else min(.032*u, row*.45)
        ty = cy - .18*row if tall else cy
        if tall:
            text(a, ty+dy, p["name"], fs, .43*w if badge else .63*w)
            text(w*.675, ty+dy, badge, fs*.70, .15*w, GOLD, "r")
            text(right-.016*u, ty+dy, f"{score:.1f}", fs*1.24, .16*w, color, "r")
            text(a, cy+.19*row+dy, p["reason"], .78*fs, right-a-.02*w, "#C7DDE1")
        else:
            text(a, ty+dy, p["name"], fs, .145*w if badge else .225*w)
            text(.303*w, ty+dy, badge, fs*.68, .073*w, GOLD, "r")
            text(.405*w, ty+dy, f"{score:.1f}", fs*1.19, .09*w, color, "r")
            text(.44*w, ty+dy, p["reason"], .79*fs, .477*w, "#C7DDE1")
        d.line((left, end, right, end), fill="#345867", width=line)
    text(left, .901*h, card.get("summary"), u*(.039 if tall else .025), right-left, GOLD)
    return image

"""Load a local match edit. All track points are in source seconds."""
import json
import math
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path


def require(ok, message):
    if not ok:
        raise ValueError(message)


def numeric(v):
    return type(v) in (int, float) and math.isfinite(v)


def file_at(base, value):
    require(isinstance(value, str) and value, "Expected a local filename")
    path = (base / value).resolve()
    require(path.is_file(), f"Missing local file: {path}")
    return path


def probe(path):
    """Return the displayed dimensions, source frame rate and duration."""
    data = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
        "-select_streams", "v:0", "-show_entries",
        "stream=width,height,avg_frame_rate,r_frame_rate,duration,sample_aspect_ratio:"
        "stream_side_data=rotation:format=duration", "-of", "json", str(path)
    ]))
    require(data.get("streams"), f"No video track in {path.name}")
    s = data["streams"][0]
    w, h = s["width"], s["height"]
    sar = s.get("sample_aspect_ratio", "1:1").replace(":", "/")
    if sar not in ("N/A", "0/1", "0/0"):
        w = round(w * float(Fraction(sar)))
    if any(int(v.get("rotation", 0)) % 180 for v in s.get("side_data_list", [])):
        w, h = h, w
    fps = 25
    for rate in (s.get("avg_frame_rate"), s.get("r_frame_rate")):
        if rate and rate not in ("N/A", "0/0", "0/1"):
            fps = float(Fraction(rate))
            break
    length = s.get("duration", "N/A")
    if length == "N/A":
        length = data.get("format", {}).get("duration", "N/A")
    require(length != "N/A" and float(length) > 0, f"Unknown duration for {path.name}")
    return w, h, fps, float(length)


def coord(p, where, limit=1.0, low=0):
    require(isinstance(p, list) and len(p) == 2 and
            all(numeric(x) and low <= x <= limit for x in p), f"{where}: expected [x,y] in [{low}, {limit}]")


def interval(p, end, where):
    coord(p, where, end)
    require(p[0] < p[1], f"{where}: start must precede end")


def timed(items, where, cols, stop):
    require(isinstance(items, list), f"{where}: expected a list")
    prev = -1
    for row in items:
        require(isinstance(row, list) and len(row) == cols, f"{where}: expected {cols} fields")
        t = row[0]
        require(numeric(t) and 0 <= t <= stop and t > prev, f"{where}: times must increase within 0–{stop:g}")
        prev = t
        yield row


def validate_scene(scene, length, fps, where):
    line = scene.get("timeline")
    require(isinstance(line, list) and len(line) > 1, f"{where}: missing timeline")
    prev = -1
    for _, source in timed(line, where + ".timeline", 2, math.inf):
        require(numeric(source) and 0 <= source <= length + .001 and source >= prev,
                f"{where}: source seconds must be nondecreasing in 0–{length:g}")
        prev = source
    end = line[-1][0]
    require(line[0][0] == 0 and end >= 1 / fps, f"{where}: start the edit at 0 and include at least one frame")
    for k in ("minute", "title"):
        require(isinstance(scene.get(k, ""), str), f"{where}: {k} must be text")
    for _, text in timed(scene.get("captions", []), where + ".captions", 2, end):
        require(isinstance(text, str), f"{where}: expected caption text")
    for k in ("focus", "arrows", "measurements", "zones"):
        require(isinstance(scene.get(k, []), list), f"{where}: {k} must be a list")
    for item in scene.get("focus", []):
        interval(item, end, where + ".focus")
    tracks = scene.get("tracks", {})
    require(isinstance(tracks, dict), f"{where}: tracks must be keyed by ID")
    for key, tr in tracks.items():
        p = where + ".tracks." + key
        require(isinstance(tr, dict) and tr.get("kind") in ("player", "ball"), f"{p}: unknown kind")
        require(tr.get("side", "attack") in ("attack", "defend"), f"{p}: invalid side")
        require(isinstance(tr.get("label", ""), str), f"{p}: label must be text")
        if "number" in tr:
            require(isinstance(tr["number"], (str, int)), f"{p}: invalid shirt number")
            tr["number"] = str(tr["number"])
        if "show" in tr:
            interval(tr["show"], end, p + ".show")
        if "offset" in tr:
            coord(tr["offset"], p + ".offset", 1, -1)
        require(tr.get("points"), f"{p}: missing points")
        for _, x, y in timed(tr["points"], p + ".points", 3, length + .001):
            if x is not None or y is not None:
                coord([x, y], p + ".points")
    for a in scene.get("arrows", []):
        require(isinstance(a, dict) and a.get("kind") in ("run", "pass", "shot", "risk", "option"),
                f"{where}: unknown arrow")
        require(numeric(a.get("bend", 0)) and -1 <= a.get("bend", 0) <= 1, f"{where}: invalid bend")
    if "calibration" in scene:
        from field import calibration
        scene["_pitch"] = calibration(scene["calibration"])
    for a in scene.get("measurements", []):
        require("calibration" in scene, f"{where}: measurements require calibration landmarks")
        require(isinstance(a, dict) and a.get("style", "ruler") in ("ruler", "label"),
                f"{where}: choose ruler or label")
        require(numeric(a.get("fraction", .5)) and 0 <= a.get("fraction", .5) <= 1 and
                numeric(a.get("offset", 0)) and abs(a.get("offset", 0)) <= 1, f"{where}: label placement")
    for a in scene.get("arrows", []) + scene.get("measurements", []):
        interval([a.get("start"), a.get("end")], end, where + ".annotation")
        for k in ("from", "to"):
            point = a.get(k)
            if isinstance(point, str):
                require(point in tracks, f"{where}: missing track {point!r}")
            else:
                coord(point, where + ".annotation." + k)
    if "scoreboard" in scene:
        box = scene["scoreboard"]
        require(isinstance(box, list) and len(box) == 4, "scoreboard expects [x0,y0,x1,y1]")
        interval(box[::2], 1, "scoreboard x")
        interval(box[1::2], 1, "scoreboard y")
    if "zoom" in scene:
        z = scene["zoom"]
        require(isinstance(z, dict) and numeric(z.get("scale")) and 1 <= z["scale"] <= 2,
                f"{where}: zoom scale must be in [1,2]")
        coord(z.get("center", [.5,.5]), where + ".zoom.center")
    for zone in scene.get("zones", []):
        require(isinstance(zone, dict) and zone.get("kind", "risk") in ("risk", "option"),
                f"{where}: use risk or option for a zone")
        interval([zone.get("start"), zone.get("end")], end, where + ".zones")
        require(isinstance(zone.get("points"), list) and len(zone["points"]) >= 3,
                f"{where}: zone needs three or more points")
        for p in zone["points"]:
            coord(p, where + ".zones.points")
    events = scene.get("events", [])
    require(isinstance(events, list), f"{where}: events should be a list")
    for event in events:
        require(isinstance(event, list) and len(event) == 2 and numeric(event[0])
                and 0 <= event[0] <= end and event[1] in ("kick", "goal", "save", "whistle", "whoosh"),
                f"{where}: invalid sound cue {event!r}")
    return round(end * fps)


def load(path):
    for binary in ("ffmpeg", "ffprobe"):
        require(shutil.which(binary), f"Install {binary} and put it on PATH")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    require(isinstance(data, dict), "Project must be an object")
    width, fps = data.setdefault("width", 1280), data.setdefault("fps", 25)
    require(type(width) is int and 480 <= width <= 3840 and width % 2 == 0, "Expected even width from 480 to 3840")
    require(type(fps) is int and 1 <= fps <= 60, "Expected integer fps from 1 to 60")
    require(isinstance(data.get("title", ""), str), "title must be text")
    require(data.get("format", "original") in ("original", "portrait"), "Use original or portrait")
    if data.get("format") == "portrait":
        require(width % 18 == 0 and width <= 2430, "Use an even 9:16 size, e.g. width 720 or 1080")
    from cards import validate_cards
    from narration import prepare
    from motion import validate_camera
    validate_cards(data)
    scenes = data.get("scenes")
    require(isinstance(scenes, list) and scenes, "Add at least one scene")
    cache = {}
    for idx, scene in enumerate(scenes, 1):
        require(isinstance(scene, dict), f"Scene {idx} must be an object")
        require(not any(k.startswith("_") for k in scene), "Private scene fields are reserved")
        clip = file_at(path.parent, scene.get("clip"))
        if clip not in cache:
            cache[clip] = probe(clip)
        w, h, rate, length = cache[clip]
        scene["_frames"] = validate_scene(scene, length, fps, f"Scene {idx}")
        scene["_input"] = clip
        scene["_info"] = (w, h, rate, length)
        if "camera" in scene:
            if isinstance(scene["camera"], str):
                file = file_at(path.parent, scene["camera"])
                scene["camera"] = json.loads(file.read_text(encoding="utf-8-sig"))
            validate_camera(scene["camera"], length)
        prepare(scene, path.parent, fps)
    audio = data.setdefault("audio", "auto")
    if audio not in ("auto", "silent"):
        data["audio"] = file_at(path.parent, audio)
    return data

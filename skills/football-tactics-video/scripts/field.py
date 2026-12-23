"""Pitch registration, camera-aware annotation and ground-plane measurements."""
from bisect import bisect_left, bisect_right
import math

import numpy as np
from PIL import Image, ImageDraw

from motion import apply_matrix, matrix_at
from overlay import GOLD, INK, _center, _font, _point


def calibration(points):
    """Fit a homography from normalized reference positions to pitch metres."""
    if not isinstance(points, list) or not 4 <= len(points) <= 100:
        raise ValueError("calibration needs at least four corresponding landmarks")
    rows = []
    for index, p in enumerate(points, 1):
        if not (isinstance(p, list) and len(p) == 4 and
                all(type(v) in (float, int) and math.isfinite(v) for v in p)):
            raise ValueError(f"Landmark #{index} must be [x,y,X_metres,Y_metres]")
        x, y, u, v = p
        if not (0 <= x <= 1 and 0 <= y <= 1):
            raise ValueError(f"Landmark #{index} ({x:g}, {y:g}) must be normalized to the reference image")
        rows.extend(([x,y,1,0,0,0,-u*x,-u*y,-u], [0,0,0,x,y,1,-v*x,-v*y,-v]))
    _, sv, vt = np.linalg.svd(rows, full_matrices=len(points) == 4)
    H = vt[-1].reshape(3, 3)
    if sv[7] < 1e-8*sv[0] or np.linalg.cond(H) > 1e8:
        raise ValueError("Degenerate pitch calibration. Spread landmarks across both axes.")
    horizon = [H[2] @ [x,y,1] for x,y,_,_ in points]
    if min(map(abs, horizon)) < 1e-9:
        i = int(np.argmin(np.abs(horizon)))
        raise ValueError(f"Landmark #{i+1} at {points[i][:2]} projects to infinity. Check coordinates.")
    projected = [apply_matrix(H, p[:2]) for p in points]
    errors = [math.dist(xy, p[2:]) for xy, p in zip(projected, points)]
    if max(errors) > .75 or min(horizon) <= 0 <= max(horizon):
        i = int(np.argmax(errors))
        x, y, u, v = points[i]
        a, b = projected[i]
        reason = "Inconsistent orientation" if min(horizon) <= 0 <= max(horizon) else "Poor calibration"
        raise ValueError(f"{reason}. Largest residual at landmark #{i+1} "
                         f"(calibration[{i}], image [{x:g}, {y:g}]): {errors[i]:.2f} m. "
                         f"Expected [{u:g}, {v:g}] m, projected [{a:.2f}, {b:.2f}] m.")
    return H / np.sign(horizon[0])


def metres(H, a, b):
    """Never report a pitch distance for a point across the camera horizon."""
    if min(H[2] @ [*p, 1] for p in (a, b)) <= 1e-8:
        return None
    distance = math.dist(apply_matrix(H, a), apply_matrix(H, b))
    return distance if 0 < distance <= 150 else None


def _ruler(image, a, b, length, font_path, spec, portrait=False):
    w, h = image.size
    scale = w / 1280
    draw = ImageDraw.Draw(image, "RGBA")
    dx, dy = b[0]-a[0], b[1]-a[1]
    size = math.hypot(dx, dy)
    if size < 10*scale:
        return
    nx, ny = -dy/size, dx/size
    def along(t, shift=0):
        return (a[0]+dx*t+nx*shift, a[1]+dy*t+ny*shift)
    if spec.get("style") != "label":
        for d in range(0, int(size), max(4, round(12*scale))):
            draw.line([along(d/size), along(min(1, (d+5*scale)/size))],
                      GOLD, max(1, round(3*scale)))
        for t in (0, 1):
            draw.line([along(t, -10*scale), along(t, 10*scale)], GOLD, max(1, round(3*scale)))
    label = f"约 {length:.0f} m" if length >= 1 else "< 1 m"
    if portrait:
        font = _font(font_path, round(36*w/1080))
        rw, rh = font.getlength(label)/2+18*w/1080, 28*w/1080
    else:
        font = _font(font_path, round(25*scale))
        rw, rh = font.getlength(label)/2+14*scale, 20*scale
    cx, cy = along(spec.get("fraction", .5), spec.get("offset", 0)*h)
    cx, cy = np.clip(cx, rw+3, w-rw-3), np.clip(cy, rh+3, h-rh-3)
    draw.rounded_rectangle((cx-rw, cy-rh, cx+rw, cy+rh), rh, fill=GOLD,
                           outline=INK, width=max(1, round(2*scale)))
    _center(draw, (cx, cy), label, font, INK)
    return cx-rw, cy-rh, cx+rw, cy+rh


class Field:
    """Interpolate player positions in a stabilized view, then project into each frame."""

    def __init__(self, scene, fit, output_width=None):
        self.scene = scene
        self.fit = fit
        self.camera = scene.get("camera")
        self.keys = {}
        for name, track in scene.get("tracks", {}).items():
            stabilized = []
            for t, x, y in track["points"]:
                xy = [x, y]
                if x is not None and self.camera:
                    xy = apply_matrix(np.linalg.inv(matrix_at(self.camera, t)), xy)
                stabilized.append([t, *xy])
            self.keys[name] = stabilized
        self.output = dict(scene, tracks={}, _label_state={})
        self.output["_decorate"] = self.decorate
        self.crop = None
        if scene.get("_action_crop"):
            from framing import ActionCrop
            self.crop = ActionCrop(scene, self.keys, output_width)

    def push_in(self, image, at, camera):
        zoom = self.scene.get("zoom")
        if zoom:
            for (start, a), (end, b) in zip(self.scene["timeline"], self.scene["timeline"][1:]):
                if a != b or not start < at < end:
                    continue
                # Ease in and out within the hold to keep adjacent live frames continuous.
                edge = min(1, 3*(at-start)/(end-start), 3*(end-at)/(end-start))
                ratio = 1 + (zoom["scale"]-1)*edge*edge*(3-2*edge)
                cx, cy = apply_matrix(self.fit @ camera, zoom.get("center", [.5,.5]))
                left, top = [min(1-1/ratio, max(0, p-.5/ratio)) for p in (cx, cy)]
                w, h = image.size
                box = (left*w, top*h, (left+1/ratio)*w, (top+1/ratio)*h)
                view = np.array([[ratio,0,-left*ratio],[0,ratio,-top*ratio],[0,0,1]])
                return image.resize((w,h), Image.Resampling.BICUBIC, box=box), view @ self.fit
        return image, self.fit

    def frame(self, image, at, source):
        camera = matrix_at(self.camera, source)
        if self.crop:
            image, screen = self.crop.apply(image, at, camera)
        else:
            image, screen = self.push_in(image, at, camera)
        self.view = screen @ camera
        target = self.output
        if self.crop:
            # Reciprocal of the visible source width, including both crop zoom
            # and the current freeze push-in. Camera registration only moves points.
            target["_crop_scale"] = float(screen[0, 0])
        if self.scene.get("scoreboard"):
            box = self.scene["scoreboard"]
            p = apply_matrix(screen, box[:2])+apply_matrix(screen, box[2:])
            target["scoreboard"] = np.clip(p, 0, 1).tolist() if (
                p[0] < 1 and p[1] < 1 and p[2] > 0 and p[3] > 0) else None
        target["tracks"] = {}
        for name, track in self.scene.get("tracks", {}).items():
            keys = self.keys[name]
            now = _point(keys, source)
            if now is None:
                continue
            x, y = apply_matrix(self.view, now)
            if not (0 <= x <= 1 and 0 <= y <= 1):
                continue
            points = []
            if track["kind"] == "ball":
                # Draw the recent tail in the current camera pose, even through fast pans.
                lo = max(0, bisect_right(keys, source-.30, key=lambda k:k[0])-1)
                hi = bisect_left(keys, source, key=lambda k:k[0])
                for time, u, v in keys[lo:hi]:
                    xy = apply_matrix(self.view, [u,v]) if u is not None else [None,None]
                    points.append([time, *xy])
            points.append([source, x, y])
            result = dict(track, points=points)
            if "offset" in track:
                result["offset"] = [track["offset"][k]*self.fit[k,k] for k in range(2)]
            target["tracks"][name] = result
        target["arrows"] = []
        for spec in self.scene.get("arrows", []):
            if not spec["start"] <= at < spec["end"]:
                continue
            arrow = dict(spec, bend=spec.get("bend", 0)*screen[1,1])
            for k in ("from", "to"):
                if isinstance(spec[k], list):
                    arrow[k] = apply_matrix(self.view, spec[k])
            target["arrows"].append(arrow)
        self._zones(image, at)
        return image, target

    def _zones(self, image, at):
        for spec in self.scene.get("zones", []):
            if not spec["start"] <= at < spec["end"]:
                continue
            path = [tuple(np.asarray(apply_matrix(self.view, p))*image.size) for p in spec["points"]]
            color = "#FF655A" if spec.get("kind", "risk") == "risk" else "#8CFF9E"
            draw = ImageDraw.Draw(image, "RGBA")
            draw.polygon(path, fill=color+"40")
            draw.line(path+[path[0]], fill=color+"D0", width=max(1, image.width//500))

    def decorate(self, image, positions, at, source, font_path):
        reserved = []
        for spec in self.scene.get("measurements", []):
            if not spec["start"] <= at < spec["end"]:
                continue
            pair = [spec["from"], spec["to"]]
            if any(isinstance(p, str) and p not in positions for p in pair):
                continue
            coords = [_point(self.keys[p], source) if isinstance(p, str) else p for p in pair]
            length = metres(self.scene["_pitch"], *coords)
            xy = [apply_matrix(self.view, p) for p in coords]
            if length is not None and all(0 <= v <= 1 for p in xy for v in p):
                a, b = [np.asarray(p)*image.size for p in xy]
                bounds = _ruler(image, a, b, length, font_path, spec,
                                portrait=self.scene.get("_portrait", False))
                if bounds:
                    reserved.append(bounds)
        return reserved

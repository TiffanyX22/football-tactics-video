"""Plan a smooth action crop in the source image before drawing any graphics."""
import math
import numpy as np
from PIL import Image

from motion import apply_matrix, matrix_at
from overlay import _point


class ActionCrop:
    """A moving viewport. All centres and extents use original frame fractions."""

    def __init__(self, scene, keys, output_width):
        self.options = scene["_action_crop"]
        self.scene, self.keys = scene, keys
        aspect = .8 if self.options["aspect"] == "4:5" else 1.
        self.size = (output_width, round(output_width / aspect))
        sw, sh = scene["_info"][:2]
        ratio = aspect * sh / sw
        self.extent = np.array([min(1, ratio), min(1, 1/ratio)]) / self.options.get("zoom", 1)
        self.holds = [(a, b) for (a, u), (b, v) in zip(scene["timeline"], scene["timeline"][1:])
                      if u == v]
        if "center" in self.options:
            # A fixed pitch mark should track the current camera exactly, even
            # when a pan stops abruptly. Only smooth automatically targeted views.
            return
        # Include upcoming annotation endpoints for the whole hold, so a new arrow
        # does not jerk the camera away from a stationary player.
        line = np.asarray(scene["timeline"])
        length = line[-1, 0]
        rate = 20
        times = np.linspace(0, length, math.ceil(length*rate)+1)
        targets, last = [], [.5, .5]
        for at, source in zip(times, np.interp(times, line[:, 0], line[:, 1])):
            aim = self._aim(at, source)
            if aim is not None:
                if not targets:
                    targets.extend([aim]*int(np.searchsorted(times, at)))
                last = aim
            if aim is not None or targets:
                targets.append(last)
        if not targets:
            targets = [last]*len(times)
        radius = 8
        window = np.exp(-.5*(np.arange(-radius, radius+1)/3.3)**2)
        smooth = np.array([np.convolve(np.pad(axis, radius, mode="edge"), window/window.sum(),
                                       mode="valid") for axis in np.asarray(targets).T])
        self.times, self.centres = times, smooth

    def _aim(self, at, source):
        cam = matrix_at(self.scene.get("camera"), source)
        start, end = next(((a, b) for a,b in self.holds if a <= at < b), (at, at+1e-8))
        visible, ball = {}, []
        for name, keys in self.keys.items():
            tr = self.scene["tracks"][name]
            if "show" in tr and (tr["show"][1] <= start or tr["show"][0] >= end):
                continue
            xy = _point(keys, source)
            if xy is not None:
                visible[name] = apply_matrix(cam, xy)
                if tr["kind"] == "ball":
                    ball.append(visible[name])
        follow = self.options.get("follow", "auto")
        if follow != "auto":
            return visible.get(follow)
        focus = []
        for k in ("measurements", "arrows", "zones"):
            for spec in self.scene.get(k, []):
                if spec["start"] >= end or spec["end"] <= start:
                    continue
                pts = spec["points"] if k == "zones" else [spec["from"], spec["to"]]
                for xy in pts:
                    if isinstance(xy, str):
                        if xy in visible:
                            focus.append(visible[xy])
                    else:
                        focus.append(apply_matrix(cam, xy))
        pts = focus + list(visible.values())
        if not pts:
            return None
        # Prefer some breathing room, but keep both ends of a tight pass in frame
        # whenever possible. Only abandon the receiver if the span cannot fit.
        for subset, margin in ((pts, .85), (focus+ball, .85), (pts, 1),
                               (focus+ball, 1), (ball, 1)):
            if subset:
                lo, hi = np.min(subset, axis=0), np.max(subset, axis=0)
                target = (lo+hi) / 2
                if np.all(hi-lo <= self.extent*margin):
                    break
        return target

    def apply(self, image, at, camera):
        if "center" in self.options:
            center = np.array(apply_matrix(camera, self.options["center"]))
        else:
            center = np.array([np.interp(at, self.times, c) for c in self.centres])
        scale = 1.
        if "zoom" in self.scene:
            for a, b in self.holds:
                if a < at < b:
                    t = min(1, 3*(at-a)/(b-a), 3*(b-at)/(b-a))
                    ease = t*t*(3-2*t)
                    zoom = self.scene["zoom"]
                    scale += (zoom["scale"]-1)*ease
                    if "center" in zoom and zoom["scale"] > 1:
                        target = np.array(apply_matrix(camera, zoom["center"]))
                        center += (target-center)*ease
                    break
        extent = self.extent / scale
        origin = np.clip(center - extent/2, 0., 1.-extent)
        box = (*np.maximum(0, origin*image.size),
               *np.minimum(image.size, (origin+extent)*image.size))
        cropped = image.resize(self.size, Image.Resampling.LANCZOS, box=box)
        view = np.eye(3)
        view[0,0], view[1,1] = 1/extent
        view[:2,2] = -origin/extent
        return cropped, view

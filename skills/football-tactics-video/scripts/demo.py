"""Create an offline example clip and its matching football tactics project."""

import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import numpy as np
from PIL import Image, ImageDraw

W, H, FPS = 1280, 720, 25
END = 5.6
# Screen coordinates in the source. Rightward attack, roughly 26 pixels/metre.
MOVES = {
    "eight": [(0, 154, 482), (.8, 247, 442), (2.4, 411, 435), (END, 661, 463)],
    "ten": [(0, 300, 234), (1.4, 416, 277), (2.64, 540, 292),
            (3.6, 633, 261), (END, 893, 190)],
    "seven": [(0, 352, 606), (1.8, 516, 568), (2.64, 661, 517),
              (3.56, 856, 431), (4.28, 934, 416), (END, 1000, 345)],
    "wide": [(0, 490, 65), (2.64, 598, 78), (END, 994, 126)],
    "cover": [(0, 154, 113), (END, 442, 167)],
    "press": [(0, 542, 140), (2.64, 604, 231), (END, 827, 282)],
    "centre": [(0, 613, 371), (2.64, 681, 398), (END, 994, 311)],
    "back": [(0, 578, 588), (2.64, 620, 584), (END, 993, 485)],
    "mid": [(0, 92, 389), (2.64, 293, 381), (END, 520, 393)],
    "keeper": [(0, 1117, 358), (2.64, 1087, 345), (4.28, 1048, 416),
               (4.68, 1043, 346), (5.08, 1038, 312), (END, 1040, 315)],
    "ball": [(0, 179, 478), (.36, 231, 462), (.8, 268, 434), (1.4, 433, 292),
             (1.8, 489, 281), (2.12, 509, 287), (2.64, 565, 300),
             (3.56, 879, 425), (3.88, 931, 429), (4.28, 955, 412),
             (4.68, 1164, 298), (4.76, 1200, 291), (4.92, 1182, 305),
             (5.24, 1174, 334), (END, 1173, 345)],
}


def position(name, t):
    points = MOVES[name]
    for (start, x, y), (end, u, v) in zip(points, points[1:]):
        if t <= end:
            f = max(0, (t - start) / (end - start))
            return x + f * (u - x), y + f * (v - y)
    return points[-1][1:]


def normalized(point):
    x, y = point
    return [round(x / W, 6), round(y / H, 6)]


def pitch():
    """Paint the grass, penalty area, goal line and net once at double size."""
    y, x = np.mgrid[:H * 2, :W * 2].astype(np.float32) / 2
    light = 1.09 - .27 * ((x / W - .52) ** 2 + (y / H - .46) ** 2)
    light += .062 * ((x // 121) % 2) + .009 * np.sin(.17 * x + .4 * y)
    light += np.random.default_rng(31).normal(0, .054, x.shape)
    turf = light[..., None] * np.array([28, 115, 76], dtype=np.float32)
    turf[x > 1164] *= .71
    image = Image.fromarray(turf.astype('uint8'))
    draw = ImageDraw.Draw(image, 'RGBA')
    line = (233, 249, 231, 210)
    draw.line((2328, 0, 2328, 1440), line, 6)
    draw.line((1470, 0, 1470, 1440), line, 6)
    draw.line((2328, 244, 2042, 244, 2042, 1196, 2328, 1196), line, 6)
    draw.arc((1280, 244, 2232, 1196), 127, 233, line, 6)
    draw.ellipse((1747, 711, 1765, 729), fill=line)
    draw.rectangle((2328, 530, 2430, 910), fill=(1, 27, 33, 88))
    for i in range(2328, 2431, 13):
        draw.line((i, 530, i, 910), (234, 255, 255, 99), 2)
    for i in range(530, 911, 13):
        draw.line((2328, i, 2430, i), (234, 255, 255, 100), 2)
    draw.line((2328, 530, 2430, 530, 2430, 910, 2328, 910), line, 6)
    for post in (530, 910):
        draw.ellipse((2319, post - 9, 2337, post + 9), fill='white')
    return image


def player(draw, name, t, phase):
    """Draw a small overhead figure with alternating footfalls and arm swing."""
    x, y = position(name, t)
    dx, dy = position(name, t + .08)
    angle = math.atan2(dy - y, dx - x)
    home = name in ('eight', 'ten', 'seven', 'wide', 'cover')
    shirt, shorts = ('#f8fcff', '#c3d4e8') if home else ('#f35155', '#1d2946')
    if name == 'keeper':
        shirt, shorts, angle = '#57edfc', '#11516f', math.pi
    vx, vy = math.cos(angle), math.sin(angle)

    def point(u, v):
        return round(2 * (x + vx*u - vy*v)), round(2 * (y + vy*u + vx*v))

    def disk(p, radius, color):
        a, b = p
        draw.ellipse((a-radius, b-radius, a+radius, b+radius), fill=color)

    swing = math.sin(phase + 13 * t)
    skin = ('#d4936a', '#995b41', '#ecb78d')[phase % 3]
    disk(point(-4, 4), 32, (3, 21, 32, 62))
    for side in (-1, 1):
        foot = point(15 * swing * side, 6 * side)
        draw.line([point(-4, 3 * side), foot], shorts, 14)
        disk(foot, 7, '#152332')
        hand = point(-9 * swing * side, 17 * side)
        draw.line([point(0, 9 * side), hand], skin, 10)
        disk(hand, 5, skin)
    draw.line([point(0, -11), point(0, 11)], shirt, 29)
    for side in (-1, 1):
        disk(point(0, side * 11), 12, shirt)
    disk(point(4, 0), 15, skin)
    disk(point(2, 0), 14, '#251d22')


def frame(field, t):
    image = field.copy()
    draw = ImageDraw.Draw(image, 'RGBA')
    for i, name in enumerate(MOVES):
        if name != 'ball':
            player(draw, name, t, i)
    x, y = position('ball', t)
    for dx, dy, r, color in [(3, 4, 9, (0, 20, 16, 125)), (0, 0, 8, '#453915'),
                             (0, 0, 7, '#ffdb18'), (-2, -2, 3, '#fffabb')]:
        a, b = 2 * (x + dx), 2 * (y + dy)
        draw.ellipse((a-2*r, b-2*r, a+2*r, b+2*r), fill=color)
    return image.resize((W, H), Image.Resampling.BILINEAR)


def project(analysis=False, portrait=False, action_crop=None):
    portrait = portrait or bool(action_crop)
    tracks = {}
    for name, number, label, show, offset in [
        ('eight', '8', '中场', [0, 1.6], [0, -.10]),
        ('ten', '10', '前腰', [.44, 5.68], [0, -.10]),
        ('seven', '7', '前锋', [1.4, 9.2], [0, .09]),
        ('keeper', '1', '门将', [5.84, 9.56], [0, -.10]),
    ]:
        tracks[name] = dict(kind='player', label=label, number=number, show=show,
                            side='defend' if name == 'keeper' else 'attack', offset=offset)
    tracks['ball'] = dict(kind='ball')
    for name, track in tracks.items():
        track['points'] = [[t, *normalized((x, y))] for t, x, y in MOVES[name]]

    scene = {
        'clip': 'drill.mp4', 'minute': '示范', 'title': '直塞破门',
        'timeline': [[0, 0], [2.48, 2.48], [4.48, 2.48], [5.6, 3.6],
                     [6.56, 4.08], [7.92, 4.08], [9.12, 4.68], [10, 5.56]],
        'captions': [[0, '中场向前送球，前腰转身接应'],
                     [2.28, '看右肋，前锋在直塞前已经加速'],
                     [4.6, '传到后卫身后的空当，迎着跑动接球'],
                     [6.4, '门将向前封堵，远角露出空当'],
                     [8.36, '前锋推射远角，球进了']],
        'tracks': tracks,
        'focus': [[2.32, 4.8], [6.44, 8.16]],
        'arrows': [
            {'kind': 'run', 'start': 2.48, 'end': 4.68, 'from': 'seven',
             'to': normalized((856, 431)), 'bend': .04},
            {'kind': 'pass', 'start': 3.04, 'end': 4.6, 'from': 'ball',
             'to': normalized((879, 425)), 'bend': -.035},
            {'kind': 'shot', 'start': 6.56, 'end': 8.32, 'from': 'ball',
             'to': normalized((1164, 298)), 'bend': 0}],
        'events': [[.8, 'kick'], [4.64, 'kick'], [8.32, 'kick'], [9.12, 'goal']],
    }
    data = {'title': '右肋直塞 · 训练示范', 'width': W, 'fps': FPS,
            'audio': 'auto', 'scenes': [scene]}
    if analysis or portrait:
        # Original drill, 26 px/m. Centre of goal line = (0,0).
        scene['calibration'] = [
            [*normalized((x, y)), (1164-x)/26, (y-360)/26]
            for x, y in [(1164, 122), (1164, 598), (1021, 122), (1021, 598),
                         (878, 360), (735, 360)]]
        scene['zoom'] = {'center': [.635, .54], 'scale': 1.13}
        tracks['keeper']['offset'] = [0, .105]
        scene['zones'] = [
            {'kind': 'option', 'start': 2.48, 'end': 4.48,
             'points': [normalized(p) for p in [(776,385), (954,377), (945,485), (804,498)]]}]
        scene['measurements'] = [
            {'start': 2.48, 'end': 3.25, 'from': 'ten', 'to': 'seven', 'fraction': .62},
            {'start': 3.4, 'end': 4.48, 'from': 'ball', 'to': normalized((879, 425)),
             'style': 'label', 'fraction': .58, 'offset': -.048},
            {'start': 7.08, 'end': 7.92, 'from': 'ball', 'to': normalized((1164, 298)),
             'style': 'label', 'fraction': .51, 'offset': -.062}]
        scene['captions'][1][1] = '前锋先斜插，甩开身后的盯防。\n前腰再把球送到他的跑动路线上。'
        scene['captions'][3][1] = '门将向近门柱移动，前锋瞄准远角。'
        scene['say'] = [
            {'at': 2.48, 'text': '看前锋，跑在传球之前。', 'fit': True},
            {'at': 6.56, 'text': '门将封住近角，远角有机会。', 'fit': True}]
        data['intro'] = {'duration': 2, 'kicker': '训练示范   /   01',
                         'title': '直塞之前', 'subtitle': '看前锋如何跑出接球空间'}
        data['ratings'] = {'duration': 4, 'scope': '原创训练示范 · 仅评本次进攻',
            'players': [
                {'name': '7 号前锋', 'badge': 'MVP', 'position': 'forward',
                 'components': dict(attack=9, passing=8, movement=10, defense=7, tactics=9, decisions=9),
                 'reason': '提前斜插，推射远角得分'},
                {'name': '10 号前腰', 'score': 8.5, 'reason': '把直塞送到前锋身前'},
                {'name': '8 号中场', 'score': 7.5, 'reason': '向前传球，找到转身的前腰'}],
            'summary': '跑位先于传球，接球时已摆脱盯防。'}
    if portrait:
        data.update(format='portrait', width=720)
    if action_crop:
        scene["zoom"].pop("center", None)  # Each hold follows its own passing or shooting lane.
        data.update(width=1080, action_crop={'aspect': action_crop, 'follow': 'auto'})
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output_dir', type=Path)
    parser.add_argument('--analysis', action='store_true', help='Show calibrated distances and ratings')
    parser.add_argument('--portrait', action='store_true', help='9:16 with the analysis features')
    parser.add_argument('--action-crop', choices=['4:5', '1:1'],
                        help='1080x1920 portrait with a moving action window')
    args = parser.parse_args()
    target = args.output_dir
    target.mkdir(parents=True, exist_ok=True)
    files = ['drill.mp4', 'project.json']
    if any(os.path.lexists(target / name) for name in files):
        parser.error('Choose a new output directory. Demo files already exist.')
    if not shutil.which('ffmpeg'):
        parser.error('ffmpeg is required on PATH.')
    with tempfile.TemporaryDirectory(dir=target) as work:
        temp = Path(work)
        field = pitch()
        cmd = ['ffmpeg', '-v', 'error', '-n', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
               '-s', f'{W}x{H}', '-r', str(FPS), '-i', 'pipe:0', '-an',
               '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-preset', 'veryfast',
               '-crf', '17', '-movflags', '+faststart', str(temp / files[0])]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as encoder:
            for i in range(round(END * FPS)):
                encoder.stdin.write(frame(field, i / FPS).tobytes())
        if encoder.returncode:
            raise SystemExit('ffmpeg could not encode the drill.')
        (temp / files[1]).write_text(json.dumps(project(args.analysis, args.portrait, args.action_crop),
                                                ensure_ascii=False, indent=2)
                                    + '\n', encoding='utf-8')
        for name in files:
            with (temp / name).open('rb') as src, (target / name).open('xb') as dst:
                shutil.copyfileobj(src, dst)
    print(target / 'project.json')


if __name__ == '__main__':
    main()

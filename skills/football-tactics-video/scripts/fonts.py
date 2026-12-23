"""Resolve Chinese fonts without depending on a particular OS font layout."""
from pathlib import Path
import os
import shutil
import subprocess

from PIL import ImageFont


def candidates():
    if os.getenv("CJK_FONT"):
        yield Path(os.environ["CJK_FONT"]).expanduser()
    for name in ("NotoSansCJK-Bold.ttc", "NotoSansCJK-Regular.ttc"):
        yield Path("/usr/share/fonts/opentype/noto") / name
    for folder in (Path("/System/Library/Fonts"), Path("/System/Library/Fonts/Supplemental"),
                   Path("/Library/Fonts"), Path.home() / "Library/Fonts",
                   Path.home() / ".local/share/fonts", Path.home() / ".fonts"):
        for name in ("PingFang.ttc", "Hiragino Sans GB.ttc", "STHeiti Medium.ttc",
                     "Songti.ttc", "NotoSansCJKsc-Bold.otf", "NotoSansSC-Regular.ttf",
                     "SourceHanSansSC-Bold.otf"):
            yield folder / name
    for folder in (Path("/System/Library/AssetsV2"), Path("/System/Library/Assets")):
        yield from folder.glob("com_apple_MobileAsset_Font*/*.asset/AssetData/PingFang*.ttc")
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for name in ("msyhbd.ttc", "msyh.ttc", "simhei.ttf", "simsun.ttc"):
        yield windows / name
    if shutil.which("fc-match"):
        try:
            match = subprocess.check_output(["fc-match", "-f", "%{file}", "sans-serif:lang=zh-cn"],
                                            text=True, timeout=3)
            if match:
                yield Path(match)
        except (OSError, subprocess.SubprocessError):
            pass


def font_file(explicit=None):
    paths = (Path(explicit).expanduser(),) if explicit else candidates()
    for path in paths:
        try:
            if not path.is_file():
                continue
            face = ImageFont.truetype(str(path), 24)
            # Fonts without CJK tend to render both characters as the same missing-glyph box.
            if bytes(face.getmask("球")) != bytes(face.getmask("传")):
                return str(path)
        except (OSError, ValueError):
            continue
    raise ValueError("未找到可用的中文字体。请安装或下载 Noto Sans SC "
                     "(https://fonts.google.com/noto/specimen/Noto+Sans+SC)，"
                     "再用 --font /path/to/font.ttf 或 CJK_FONT 指定 .ttf/.ttc/.otf 文件。")

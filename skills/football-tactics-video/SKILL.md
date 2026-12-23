---
name: football-tactics-video
description: "Turn real football or soccer highlights into a Chinese tactical analysis MP4 with player spotlights, ball trails, run/pass/shot arrows, freeze frames and slow motion. Use for 足球战术讲解、比赛录像标注、进球复盘、传控跑位分析、定位球分析 or requests to apply the same tactical overlay template to another match."
---

# 足球战术视频

在原片上讲清楚一次进攻为什么奏效。默认保留可见的真人、球场、比分和转播标识。只在用户要求演示时使用训练示例。

## 选择镜头

1. 优先读用户提供的本地录像。只有场次或链接时，核准日期、赛事、两队、比分与进球顺序，查找可用且获准处理的集锦。不要绕过登录或播放限制。只拿到文字、缩略图或无法解码的链接时，请用户上传视频或录屏。
2. 观看进球前的推进、传球接应、无球牵制和终结。先记录能在画面确认的事实，再提出战术解释。能核实才写姓名、号码和比赛分钟，否则用“前锋”“近侧中卫”等称呼。没有场地标定与可靠数据时，不写精确距离、球速或越位结论。
3. 每个连续镜头一个场景。回放换机位要重建标注，避免把同一粒进球重复计数。定位球按开球前站位、第一落点、第二点和射门拆解。

## 定位与剪辑

用 Python 3.10+、FFmpeg（含 ffprobe、libx264）和中文字体。在工作目录保存素材与产物。用 `S` 指向本文件旁边的 `scripts` 目录。依赖缺失时在隔离环境安装 `python3 -m pip install -r "$S/requirements.txt"`。

```sh
python3 "$S/frames.py" clip.mp4 sheet.jpg --start 0 --end 4 --step 0.25 --grid
```

- 打开联系表逐格读图，触球、快速移动和遮挡处缩小取样步长。按[工程格式](references/project.md)写 `project.json`。给人物脚底和球心设关键帧，坐标归一化到原画面。渲染器在相邻位置之间插值，球员身份和关键帧需要看画面判断。
- 默认每次只突出一至三人。先正常速度给观众方向感，在关键出球前定格约 1–2 秒。用薄荷色虚线画无球跑动、金色实线画传球、橙色画射门。定格时让跑位先于传球出现。随后用半速看接球或起脚，放完进球结果。不要用假想路线冒充实际轨迹。
- 每条中文字幕只讲一个可观察的动作和它带来的空间变化。保留底部独立字幕区。默认配合成音乐和触球、进球音效，关闭原声。需要旁白时另行制作并对齐整条音轨，说明音乐与现场音的来源。

## 输出与复核

```sh
python3 "$S/render.py" project.json --check
python3 "$S/render.py" project.json analysis.mp4
ffprobe -v error -show_streams -show_chapters analysis.mp4
ffmpeg -v error -i analysis.mp4 -f null -
```

找不到字体时在两条渲染命令中加 `--font /path/to/cjk.ttc`。输出使用新文件名。抽查定格前后、出脚、球入网和镜头切换，检查圈位、标注重叠、球的拖尾、字幕截断和音效同步。漂移时补关键帧，遮挡时隐藏，重渲染后再交付 MP4。注明推断与素材缺口，按需给出可编辑工程及来源。公开分享模板时排除用户录像、比赛转播、私有路径和凭据。

离线演示可运行 `python3 "$S/demo.py" demo`，再渲染 `demo/project.json`。明确这是原创训练示范。

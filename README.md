# Football Tactics Video · 足球战术视频

在比赛原画上标出持球人、接应者和足球。在直塞前停一拍，先让观众看到前锋往哪跑，再画出传球路线，最后慢放射门。

**[查看 Skill](skills/football-tactics-video/SKILL.md) · [标注格式](skills/football-tactics-video/references/project.md) · [渲染脚本](skills/football-tactics-video/scripts/render.py)**

![原创训练示范，前锋斜插接直塞后推射远角](docs/preview.webp)

*10 秒原创训练演示，动图无声。用下面的命令可以生成带配乐和触球音效的 MP4。换成比赛视频后，标注直接叠在原片上。*

## 交给智能体

将 [football-tactics-video](skills/football-tactics-video) 整个目录放进支持 `SKILL.md` 的客户端技能目录，再附上可处理的录像。支持以名称调用的客户端可以这样提问。

> 用 $football-tactics-video 复盘这段国家德比。保留真人画面，先圈出持球人和前插的队友，在出球前定格。画出跑位和传球路线，慢放最后一脚。配中文字幕和球场音效，导出 MP4。

智能体查看录像、判断战术和标注关键帧。脚本负责位置插值、绘制、变速、混音和导出。换镜头、遮挡和快速摇镜时要重新核对位置。程序不会自动识别球员身份、测量米数或判定越位。

## 在本地试一次

需要 Python 3.10+、带 `libx264` 的 FFmpeg、ffprobe 和中文字体。以下命令适用于 macOS 或 Linux 的 Bash 环境。安装依赖后，示范和渲染都在本地运行。

```bash
git clone https://github.com/TiffanyX22/football-tactics-video.git
cd football-tactics-video
python3 -m venv .venv
source .venv/bin/activate
S=skills/football-tactics-video/scripts
python -m pip install -r "$S/requirements.txt"

python "$S/demo.py" work/demo
python "$S/render.py" work/demo/project.json --check
python "$S/render.py" work/demo/project.json work/analysis.mp4
```

打开 `work/analysis.mp4`。演示工程 `work/demo/project.json` 包含两次定格、一次直塞和一次射门。找不到中文字体时，给两条渲染命令都追加 `--font /path/to/font.ttc`。再次运行前请另选输出名，脚本会保留已有文件。

## 换成你的比赛录像

1. 将可用的原片放到 `work/clip.mp4`。先选一个连续镜头，运行下面的抽帧命令。
2. 打开 `work/sheet.jpg`，按网格读取人物脚底和球心。参照[完整示例](skills/football-tactics-video/references/project.md)写 `work/project.json`，设置 `"clip": "clip.mp4"`。每个镜头单独标注，示范坐标只适用于示范片段。
3. 检查并渲染。特别复看第一脚触球、定格、遮挡和入网时刻。标记漂移时，在相邻位置之间增加关键帧。

```bash
python "$S/frames.py" work/clip.mp4 work/sheet.jpg --start 0 --end 4 --step 0.25 --grid
python "$S/render.py" work/project.json --check
python "$S/render.py" work/project.json work/match.mp4
```

| 画面标记 | 含义 |
| --- | --- |
| 脚下光圈、姓名与背号 | 重点球员，攻守两方分色 |
| 金色小圈与短拖尾 | 画面中能确认的球路 |
| 薄荷色虚线 | 无球跑位 |
| 金色实线 | 传球线路 |
| 橙色箭头 | 射门方向 |

输出为 H.264 MP4，每段一个章节，底部新增独立字幕区。默认使用合成音乐和模拟看台声，原片静音。可改为静音或指定整条音轨，例如事先录制的中文解说。软件包不含语音合成模型、比赛转播素材或用户录像。

## 验证

```bash
python -m unittest discover -s tests -v
```

测试使用临时生成的素材，覆盖定格、混合比例、MP4 与 GIF 混剪、字幕和图层、章节、音频以及错误输入。如需指定字体，可设置环境变量 `CJK_FONT`。

自己的录像、工程和成片请留在 `work/` 下。公开分享前确认拥有相应素材的使用权限。

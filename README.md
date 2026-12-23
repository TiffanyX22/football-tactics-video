# Football Tactics Video · 足球战术视频

在比赛原画上标出持球人、接应者和足球。在直塞前停一拍，先让观众看到前锋往哪跑，再画出传球路线，最后慢放射门。

**[查看 Skill](skills/football-tactics-video/SKILL.md) · [标注格式](skills/football-tactics-video/references/project.md) · [场地校准与评分](skills/football-tactics-video/references/analysis.md) · [渲染脚本](skills/football-tactics-video/scripts/render.py)**

![原创训练示范，前锋斜插接直塞后推射远角](docs/preview.webp)

*16 秒原创训练演示，动图无声。用下面的命令可以生成带配乐和触球音效的 MP4。换成比赛视频后，标注直接叠在原片上。*

## 新版亮点

- **随镜头移动**。匹配草皮纹理与球场线，用完整的 3×3 单应矩阵补偿透视变化。纹理不足时回退到简单变换。球员急转、遮挡、切镜仍需手工核对。
- **用米数讲清楚空间**。至少四个已知地面点可标定球员间距或落点距离。拟合误差超限时列出偏差最大的点。显示距离的定格距参考帧超过 0.5 秒会提醒复核。
- **把结论放回画面**。场景支持危险区域、备选线路和定格推近。逐句语音可延长定格，片尾支持带理由的片段评分与分位置加权。
- **竖版 9:16**。保留横向全景，或选 4:5 和 1:1 动作窗口跟随球与关键球员。1080 宽时，姓名和距离字号至少 32 px。
- **画面修复**。聚光避开手动框选的比分牌，姓名标签在交叉时平滑避让，光圈根据草皮颜色避开脚部。绿色球衣、白色场线或非绿草地仍需目检。

## 交给智能体

将 [football-tactics-video](skills/football-tactics-video) 整个目录放进支持 `SKILL.md` 的客户端技能目录，再附上可处理的录像。支持以名称调用的客户端可以这样提问。

> 用 $football-tactics-video 复盘这段国家德比。保留真人画面，先圈出持球人和前插的队友，在出球前定格。画出跑位和传球路线，慢放最后一脚。能校准时标出后卫之间的距离，最后给关键球员打分并说明原因。导出带中文字幕的竖版 MP4。

智能体查看录像、判断战术和标注关键帧。脚本负责位置插值、绘制、变速、混音和导出。换镜头、遮挡和快速摇镜时要重新核对位置。程序不会自动识别球员身份或判定越位。球员评分由编辑提供证据与分值，只看集锦时请标明样本范围。

## 在本地试一次

需要 Python 3.10+、带 `libx264` 的 FFmpeg、ffprobe 和中文字体。以下命令适用于 macOS 或 Linux 的 Bash 环境。安装依赖后，示范和渲染都在本地运行。

```bash
git clone https://github.com/TiffanyX22/football-tactics-video.git
cd football-tactics-video
python3 -m venv .venv
source .venv/bin/activate
S=skills/football-tactics-video/scripts
python -m pip install -r "$S/requirements.txt"

python "$S/demo.py" work/demo --analysis
python "$S/render.py" work/demo/project.json --check
python "$S/render.py" work/demo/project.json work/analysis.mp4
```

打开 `work/analysis.mp4`。演示工程 `work/demo/project.json` 包含片头、定格标尺、跑位、直塞、射门和片尾评分。找不到中文字体时，给两条渲染命令都追加 `--font /path/to/font.ttc`。再次运行前请另选输出名，脚本会保留已有文件。

### 竖屏跟拍

<img src="docs/action.webp" width="270" alt="4:5 动作窗口跟随中场出球、前锋插上和射门，底部保留解说字幕">

将动作画面放大到 1080×1350，嵌入 1080×1920 成片。脚下光圈、球圈、拖尾和箭头线宽会跟随裁切和定格推近同步放大。把下面的 `--action-crop 4:5` 换成 `--portrait` 可生成全景竖版。已有工程可设置 `"format":"portrait", "width":1080, "action_crop":"4:5"`。

```bash
python "$S/demo.py" work/mobile --action-crop 4:5
python "$S/render.py" work/mobile/project.json work/mobile.mp4
```

### 用 Mac 逐句配音（可选）

确认系统已安装 Tingting 中文声音。示范工程预设两句定格讲解，[旁白脚本](skills/football-tactics-video/scripts/say.py) 为每句生成一个 AIFF，另存有声工程。未写 `say` 的场景默认逐条朗读非空字幕。先用 `--dry-run` 检查讲稿，无需 Mac。

```bash
python "$S/say.py" work/mobile/project.json work/mobile/voiced.json --dry-run
python "$S/say.py" work/mobile/project.json work/mobile/voiced.json --voice Tingting
python "$S/render.py" work/mobile/voiced.json work/mobile-voiced.mp4
```

Mac 也会检查系统字体资源目录、补充字体与用户字体。缺字体时可以下载 [Noto Sans SC](https://fonts.google.com/noto/specimen/Noto+Sans+SC)，再设置 `CJK_FONT`。移动硬盘不支持硬链接时，导出自动回退到防覆盖复制。

## 换成你的比赛录像

1. 将可用的原片放到 `work/clip.mp4`。先选一个连续镜头，运行下面的抽帧命令。
2. 打开 `work/sheet.jpg`，按网格读取人物脚底和球心。参照[完整示例](skills/football-tactics-video/references/project.md)写 `work/project.json`，设置 `"clip": "clip.mp4"`。每个镜头单独标注，示范坐标只适用于示范片段。
3. 若片段有摇镜，把下方生成的 `camera.json` 填入场景的 `camera` 字段。以参考帧取固定端点，按每帧原始位置标人物。读[进阶参数](skills/football-tactics-video/references/analysis.md)了解地面标定、逐句旁白、竖版与评分。
4. 检查并渲染。特别复看第一脚触球、定格、遮挡和入网时刻。标记漂移时，在相邻位置之间增加关键帧。

```bash
python "$S/frames.py" work/clip.mp4 work/sheet.jpg --start 0 --end 4 --step 0.25 --grid
python "$S/frames.py" work/clip.mp4 work/detail.jpg --at 2.4 --crop .3 .25 .6 .7 --size 1600 --grid
python "$S/motion.py" work/clip.mp4 work/camera.json --start 0 --end 4 --step 0.1 --reference 2.4 --with-reference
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
| 红色虚线或区域 | 风险路线或空当 |
| 绿色虚线或区域 | 可选路线或接应空间 |
| 金色双端标尺 | 校准后的地面直线距离估算 |

输出为 H.264 MP4，每段一个章节，底部新增独立字幕区。默认使用合成音乐和模拟看台声，原片静音。可静音、替换整条音轨或混入逐句录制的中文解说。软件包不含语音合成模型、比赛转播素材或用户录像。

## 验证

```bash
python -m unittest discover -s tests -v
```

测试使用临时生成的素材，覆盖定格、混合比例、MP4 与 GIF 混剪、字幕和图层、章节、音频以及错误输入。如需指定字体，可设置环境变量 `CJK_FONT`。

自己的录像、工程和成片请留在 `work/` 下。公开分享前确认拥有相应素材的使用权限。

## 许可证

代码以 MIT 许可证发布。许可证不包含任何比赛录像、转播画面或球队标识，使用者需自行取得相应素材的授权。

[查看 MIT 许可证全文](LICENSE)

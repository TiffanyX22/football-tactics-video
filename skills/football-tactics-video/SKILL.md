---
name: football-tactics-video
description: "Turn football or soccer highlights into tactical analysis videos with stabilized pitch annotations, measured distances, narration cues and player ratings. Use for 足球战术讲解、原片跑位标注、进球复盘、定位球、球员评分、传球距离、镜头跟随 or 小红书竖版足球视频."
---

# 足球战术视频

用比赛原画讲清楚一次进攻为什么奏效。保留真人、球场和转播标识。只有用户明确要看演示时才用训练示例。

## 阅读比赛

1. 优先用用户提供的素材。只有场次或链接时，核准日期、赛事、球队和比分，寻找可用且允许处理的录像。不要绕过登录或播放限制。只有文字或打不开的视频时，请用户上传录像。
2. 逐个镜头观察进球前的传控、无球牵制、防线移动、最后一脚与结果。定位球看开球前站位、第一落点、第二点和射门。反复出现的漏洞可按分钟串成章节，避免把一次进攻的多角度回放当作多次失误。
3. 区分事实和战术判断。姓名、号码、分钟、射门统计及 xG 都需有依据。同一场比赛使用一致的数据来源、队伍顺序和统计口径。证据不足时改用角色称呼，省略未核实的数值。

## 取点和校准

用 Python 3.10+、FFmpeg（含 ffprobe、libx264）、中文字体。在独立工作目录保存原片和工程。将 `S` 指向此文件旁的 `scripts` 目录。必要时在隔离环境运行 `python3 -m pip install -r "$S/requirements.txt"`。按[工程格式](references/project.md)编写 `project.json`。

```sh
python3 "$S/frames.py" clip.mp4 sheet.jpg --start 0 --end 4 --step .25 --grid
python3 "$S/frames.py" clip.mp4 detail.jpg --at 2.4 --crop .2 .2 .7 .8 --size 1500 --grid
python3 "$S/motion.py" clip.mp4 camera.json --start 0 --end 4 --step 0.1 --reference 2.4 --with-reference
```

- 每个连续镜头独立处理。打开抽帧图，给脚下和球心设原片时间关键帧，急转或出脚处加密，遮挡时用空点。镜头运动时把生成文件接到该场景的 `camera`。核对首、中、末帧的草皮线交点，匹配弱或漂移时拆短镜头或手动修正。
- 透视补偿保持 `--step 0.1`，调小步长会累积误差。参考帧优先选要量距的定格。出现超过 0.5 秒的提示时，复核该帧地标。标定误差超限时先检查报错指出的最大偏差点。
- 按[场地与剪辑参数](references/analysis.md)在参考帧标定至少四个分散的已知地面点。优先用额外已知点复核。挑能说明战术的距离，例如出球时两名中卫的间隙。证据不足就去掉米数。避免把空中球投影、整段折线路程或未经校准的像素距离当作地面直线距离。

## 剪辑与评分

- 完整复盘先用短片头点出问题。每次突出一至三人，先正常速度交代球权，出球前定格约 1–2 秒，先画跑位再画传球，半速展示接球或起脚，放完进球结果。可在定格轻推镜头，复核裁切范围。风险路线用红色，备选路线用绿色并用字幕注明假设。
- 每条字幕讲一个动作及其影响。需要配音时将简短口语旁白逐句录制或用获准的语音工具生成，绑定 `narration`，需要等语音说完的定格设 `fit: true`。默认关闭原声并配合成音乐和触球音效。没有语音文件时明确说明仅有字幕。
- 完整复盘默认用片尾评分收束。选择证据充足的 1–6 人，每人附一个可追溯的动作和理由，注明样本范围和主观性。只有集锦时只评所选片段，观察不到的分项不要补分。可在 `summary` 写有来源的关键统计或战术结论。用户只要求原片标注时保留简洁版本。
- 竖版用 `"format":"portrait","width":1080`。小范围传切可用 `"action_crop":"4:5"` 自动跟拍。检查球和接球人能否同时入画，横跨全场的镜头可单独设为 `false` 恢复全景。查看画面与字幕安全区，避免平台控件遮挡。
- 在装有 Tingting 中文声音的 Mac 上，可用 `python3 "$S/say.py" project.json voiced.json --voice Tingting` 逐句配音，随后改用 `voiced.json` 检查和渲染。先加 `--dry-run` 核对定格时间和讲稿。音轨与配音设置见[剪辑参数](references/analysis.md)。

## 交付前

```sh
python3 "$S/render.py" project.json --check
python3 "$S/render.py" project.json analysis.mp4
ffprobe -v error -show_streams -show_chapters analysis.mp4
ffmpeg -v error -i analysis.mp4 -f null -
```

缺字体时两条渲染命令都加 `--font /path/to/font.ttc`。使用新文件名。检查人名交叉、光圈遮挡、定格推近、标尺、拖尾、字幕、语音与片尾评分，必要时补点后重渲染。交付 MP4，注明推断和遗漏。不要把私有录像、工程路径或凭据放进公开仓库。

测试用 `python3 "$S/demo.py" demo --analysis`，也可将参数换成 `--portrait` 或 `--action-crop 4:5`，再按上述方法渲染 `demo/project.json`。

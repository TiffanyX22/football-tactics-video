# 镜头、距离、旁白与评分

先读[基础工程](project.md)。从 `demo.py work/demo --analysis` 生成的完整 JSON 开始最方便。老工程不加这些字段也可运行。

## 镜头补偿和取点

以下命令假设已进入脚本目录，录像的前 4 秒是同一机位。`--at` 读取单帧，省略 `--crop` 可查看整帧。`--crop` 依次为原片左、上、右、下边界（0–1）。裁切后网格标签仍然指向原片坐标。`--size` 指最长边像素数。

```sh
python3 frames.py clip.mp4 ref.jpg --at 2.4 --grid
python3 frames.py clip.mp4 detail.jpg --at 2.4 --crop .3 .25 .6 .7 --size 1600 --grid
python3 motion.py clip.mp4 camera.json --start 0 --end 4 --step 0.1 --reference 2.4 --with-reference
```

把 `"camera":"camera.json"` 加到对应场景。脚本匹配分散在场地上的纹理块，用 RANSAC 剔除异常匹配，再拟合包含透视项的 3×3 单应矩阵。透视证据不足时使用平移、旋转和等比缩放。没有足够匹配时保留前一次变换并提示，整段都无法匹配时停止。

**建议保持 `motion.py --step 0.1`。** 每次匹配都有微小误差，调小步长会增加相邻变换连乘的次数，使误差逐步累积。要提高标尺精度，先把参考帧选在需要量距的定格处，再核对首、中、末帧的场地线。长镜头漂移时分段标定。球员急转时加密人物轨迹点即可，不用改变镜头步长。抽帧工具 `frames.py --step` 独立控制缩略图的间隔。

| 坐标 | 取点依据 |
| --- | --- |
| `tracks.*.points` | 在每个关键帧的实际原画面取点。程序反投影到参考帧后再插值。 |
| 固定箭头端点、区域、标尺端点、标定点、推近中心 | 在 `--reference` 指定的参考帧取点，默认镜头起点。 |
| `scoreboard` | 相对视频画面的矩形，不跟随球场移动。 |

`camera` 也可直接写成 `[[原片秒,3×3矩阵], ...]`。矩阵将归一化参考坐标映射到同尺度的当前画面，右下元素为 1。参考帧应是单位矩阵。首尾之外沿用最近一帧的矩阵。为整段和相关轨迹提供足够覆盖。

`--with-reference` 把原片参考秒和矩阵序列一起保存为 `{"reference":2.4,"camera":[...]}`。旧格式默认取第一个单位矩阵的时间，找不到时取首个关键帧。静止镜头可能有多个单位矩阵，可在场景中写 `"reference":2.4` 明确指定。若与文件中的参考时间冲突，请核对当前镜头。

当定格期间有 `measurements` 显示，且定格帧与参考帧在**原片**中的时间差大于 0.5 秒时，检查和渲染会提示场景、时间及差值。刚好 0.5 秒不提示，旁白延长定格也不改变这个差值。出现提示时复核地标，必要时以定格帧为新参考，重新估计镜头并重新取固定点、标定点。

## 实际距离

`calibration` 中每行填 `[参考帧x,参考帧y,场地X,场地Y]`，后两项单位为米。至少四个分散的地面对应点，避免共线。可用小禁区、大禁区角点或点球点。场地尺寸参考 [IFAB Law 1](https://www.theifab.com/laws/latest/the-field-of-play/)。在以球门线中点为原点、朝场内为 X 正方向的局部坐标系中，点球点为 `(11,0)`，大禁区前沿的 X 为 16.5。侧向正负方向保持一致。

下例是虚拟画面中的四个禁区角点和点球点。将字段放进场景，替换成当前镜头的坐标、轨迹 ID 和时间。

```json
{
  "calibration": [
    [0.12,0.24,0,-20.16], [0.12,0.76,0,20.16],
    [0.45,0.24,16.5,-20.16], [0.45,0.76,16.5,20.16],
    [0.34,0.50,11,0]
  ],
  "measurements": [
    {"start":1.0,"end":2.4,"from":"defender1","to":"defender2","fraction":0.5},
    {"start":2.4,"end":3.5,"from":"passer","to":[0.32,0.64],"style":"label","offset":-0.05}
  ]
}
```

脚本拟合地面单应矩阵，取两端点的直线距离，显示为约数。四点本身不能验证精度，尽量提供更多对应点，并留一个未参与拟合的地标作独立检查。切镜要重新标定。缺少可靠参照时移除 `measurements` 和 `calibration`。

最大拟合偏差超过 0.75 米时，程序列出场景、偏差最大的地标、画面坐标、期望和投影位置以及误差米数。例如 `landmark #5 (calibration[4])` 指第 5 行。先检查这一行，再核对其他点的顺序与轴向，最大偏差也可能由其他点填错引起。若点共线而无法求解，需重新选取分布更广的点。0.75 米仅是输入筛查阈值。

默认画双端标尺。`style: "label"` 只显示数字，适合已有传球箭头。`fraction` 控制标签沿线位置（0–1），`offset` 沿法线移动，单位为画面高度。移动目标使用轨迹 ID，遮挡时标尺随目标消失。传球距离应使用出脚与落点在同一参考系下的地面投影，不要拿传球瞬间两人间距代替。

## 画面和旁白

场景示例中 `timeline` 在成片第 1 至 2 秒定格。`zones` 表示可选战术区域，`kind` 可为红色 `risk` 或绿色 `option`。这两种颜色也可用于箭头。`scoreboard` 可选，仅保护指定区域免受聚光压暗。`zoom` 在定格时平滑推进再回到全景，`scale` 范围 1–2。字幕中的换行用 `\n`。

```json
{
  "clip": "clip.mp4",
  "timeline": [[0,0],[1,1],[2,1],[4,3]],
  "scoreboard": [0.04,0.03,0.22,0.11],
  "zoom": {"center":[0.54,0.47],"scale":1.12},
  "zones": [{"start":1,"end":2,"points":[[0.4,0.3],[0.6,0.4],[0.5,0.6]],"kind":"risk"}],
  "captions": [[0,"看中卫"],[1,"两名中卫拉开。\n前锋从中间插上。"],[2,"直塞穿过防线"]],
  "narration": [{"at":1,"file":"voice/one.wav","fit":true},{"at":2,"file":"voice/two.wav"}]
}
```

将每句配音录制或生成成单独的本地音频。`at` 用段内成片秒，按时间递增排列。`fit: true` 只能从已有定格内起播。语音超长时按整帧延长定格，同步顺延后面的字幕、箭头、标尺、区域、音效和旁白，原片取点时间不变。普通旁白可延伸到运动画面，不能覆盖下一句或超出本段。混音时自动压低背景声。`audio: "silent"` 配合旁白只保留人声。脚本不包含语音合成模型。

### macOS 逐句合成（可选）

用 `say -v '?'` 查看可用声音。默认使用 `/usr/bin/say -v Tingting`，也可用 `--voice` 指定已安装的声音，或用 `--rate 200` 调整语速。下列第一条命令在 Linux 上也能预览讲稿，不写文件。

```sh
python3 say.py work/project.json work/voiced.json --dry-run
python3 say.py work/project.json work/voiced.json --voice Tingting
python3 render.py work/voiced.json work/voiced.mp4
```

没有 `narration` 时，脚本默认逐条朗读非空字幕。想让解说与字幕不同，可在场景中写 `"say":[{"at":1,"text":"看前锋，他已经启动了。","fit":true}]`。省略 `fit` 时，仅定格内的句子自动延长定格。用 `"say":[]` 跳过该段。已有旁白的场景会保留原配音，不要在同一场景再写 `say`。脚本将每句存入新的 `work/voiced-voice/` 目录，另存工程并检查衔接，原工程不变。若运动画面上的语音重叠，缩短讲稿或调整开始时间。

## 片头、评分和竖版

以下字段放在工程顶层，与 `scenes` 同级。`format` 默认为 `original`，`portrait` 使用 9:16，默认保留完整横向视野，宽度选 720 或 1080。横版字幕最多两行，竖版最多三行。片头和评分卡时长分别默认为 2 和 5 秒，各有独立章节。

### 按动作区域裁切

用 `python3 demo.py work/mobile --action-crop 4:5` 生成示例。下列设置将 1080×1350 的动作画面放到 1080×1920 的成片内。先裁切原画再绘制标注，距离仍按原有场地标定计算。竖版宽 1080 时姓名通常为 36 px，长名缩至 32 px 后省略末尾，距离字号为 36 px。

```json
{
  "format": "portrait",
  "width": 1080,
  "action_crop": {"aspect":"4:5", "follow":"auto", "zoom":1}
}
```

- 简写为 `"action_crop":"4:5"` 或 `"action_crop":"1:1"`。可在每个场景单独覆盖，`false` 恢复全景。大范围转移球或必须保留边角比分牌时建议用全景。
- 自动模式根据已标注的球、人物、箭头、区域和标尺平滑取景。范围过大时优先跟球。用 `"follow":"runner"` 跟随指定轨迹，或删去 `follow` 换成 `"center":[0.6,0.45]` 锁定参考帧上的场地区域。所有取点仍以未裁切画面为准。
- `action_crop.zoom` 控制整段额外放大倍数（1–3）。场景的 `zoom.scale` 仅用于定格推近，省略 `zoom.center` 可沿用自动取景，指定后会平滑移向该点。检查推近时能否同时看到标尺两端，必要时降低倍数。

### 评分卡示例

```json
{
  "format":"portrait", "width":720,
  "intro":{"title":"直塞之前","subtitle":"前锋什么时候启动？","duration":2},
  "ratings":{
    "scope":"训练示范 · 仅评片段","duration":5,
    "players":[
      {"name":"前锋","score":8.5,"badge":"MVP","reason":"斜插到中卫身后，推射远角"},
      {"name":"中场","position":"midfield","reason":"转身后第一脚向前送球",
       "components":{"attack":7,"passing":9,"movement":8,"defense":7,"tactics":8,"decisions":9}}
    ],
    "summary":"先有跑动，直塞才有空间。"
  }
}
```

选择 1–6 人。输入 `score` 或整组 `position` 和 `components`，各项均为 0–10 分。仅根据有证据的动作评判，如缺乏防守样本，可直接写片段分并说明局限。输出保留一位小数。分值由编辑提供，下表是可复现的示范权重，不代表官方评价。

| 位置 | attack | passing | movement | defense | tactics | decisions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| forward | 35 | 15 | 25 | 5 | 10 | 10 |
| midfield | 15 | 30 | 20 | 15 | 10 | 10 |
| defender | 5 | 15 | 10 | 35 | 25 | 10 |

门将 `keeper` 的权重为 `stopping` 40%、`positioning` 20%、`handling` 15%、`passing` 15% 和 `decisions` 10%。

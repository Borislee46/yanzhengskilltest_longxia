---
name: slider-captcha-solver
description: 验证码自动化参考实现。包含滑块拖动与 Geetest 大图顺序点击两个 demo，用于打样、样本分析和已授权场景下的自动化参考；真实站点差异通常更复杂，不承诺通用破解，多次失败应降级到 human-login-gate。
---

# Skill: slider-captcha-solver

## 定位

这是一个**验证码自动化参考 skill**，更适合：

- demo 打样
- 样本采集与调参
- 已授权场景下的自动化测试
- 给其它登录编排器提供可复用的起步方案

不要把它写成“通用验证码破解器”。真实站点里常见问题包括：

- DOM 结构和选择器不同
- 坐标系偏移
- 成功/失败信号不稳定
- 图片资源被压缩、裁切、混淆
- 风控同时看轨迹、停顿、网络指纹、历史行为

所以这里的实现应视为**参考基线**，不是保证可直接套用的成品。

## 运行约定

- 在仓库根执行
- Python 使用 `C:\Users\%USERNAME%\.openclaw\workspace\.venv\Scripts\python.exe`
- 仅用于用户明确授权的目标
- 连续失败时不要硬重试，应尽快降级到 `human-login-gate`

## 何时用

- 页面出现滑块拖块、滑轨、激活按钮，需要先过验证码再继续流程
- 页面出现 Geetest 一类“按顺序点击图中目标”的点选验证码
- 需要快速验证某套 selector、成功判定、轨迹参数或采集样本

## 脚本

- 滑块：`skills/slider-captcha-solver/scripts/slider_solver.py`
- 大图顺序点击：`skills/slider-captcha-solver/scripts/geetest_click_bigimage_test.py`
- 纯 CV 流水线封装：`skills/slider-captcha-solver/scripts/geetest_click_pipeline.py`

## 使用要点

### 滑块

- `--slider-selector` / `--track-selector`：必填
- `--activate-selector`：有激活按钮时传
- `--mode ratio`：经验位移，适合 demo 或弱校验场景
- `--mode opencv`：按背景图估距；需要 `--captcha-selector`
- `--piece-selector`：强烈建议传，能走拼图块模板匹配主路径
- `--piece-offset-x`：图像定位到真实拖动距离的校准量
- `--success-url-contains` 或 `--success-selector`：至少给一个
- `--debug-dir`：建议调试时开启，会落截图和视频

补充：

- `slider_solver.py` 默认有头
- 多次失败通常说明 selector、校准量或成功判定需要重配，不一定是算法本身问题

### 大图顺序点击

- `--tip-selector` / `--big-item-selector` / `--commit-selector`：核心选择器
- `--tip-vector-mode`：提示方向提取策略，默认 `hull_diameter`
- `--icon-pool-max`：候选池上限
- `--jitter-px`、`--human-mouse`：控制点击轨迹
- `--visual`：调试时很有用，会展示中间结果和点击计划
- `--sample-base-dir` + `--sample-policy`：用于攒样本
- `--success-selector`、`--failure-text-substrings`、`--verify-text-scope-selector`：建议按站点显式配置

补充：

- `geetest_click_bigimage_test.py` 默认无头
- 当前成功判定不只是看 success selector，还会结合面板是否消失与连续轮询确认

## 退出码

- `0`：成功
- `1`：尝试耗尽仍未通过
- `2`：参数错误、依赖缺失或启动失败

## 依赖

```bash
pip install -r skills/slider-captcha-solver/scripts/requirements.txt
playwright install chromium
```

补充依赖：

- 滑块 OpenCV 模式：`opencv-python` 或 `opencv-python-headless`、`numpy`
- 大图点选：`transparent-background`、`Pillow`

## 参考文档

- 滑块方法说明：`skills/slider-captcha-solver/docs/ADVANCED_METHODOLOGY.md`
- 大图点选说明：`skills/slider-captcha-solver/docs/ADVANCED_METHODOLOGY_CLICK_BIGIMAGE.md`

## 示例

### 滑块

```bash
C:\Users\%USERNAME%\.openclaw\workspace\.venv\Scripts\python.exe skills\slider-captcha-solver\scripts\slider_solver.py ^
  --url "https://demos.geetest.com/slide-en.html" ^
  --activate-selector ".geetest_radar_tip" ^
  --activate-wait-ms 2000 ^
  --slider-selector ".geetest_slider_button" ^
  --track-selector ".geetest_slider_track" ^
  --captcha-selector ".geetest_canvas_bg" ^
  --piece-selector ".geetest_canvas_slice" ^
  --mode opencv ^
  --success-selector ".geetest_success_radar_tip, .geetest_success" ^
  --debug-dir "data\captcha_test\geetest_debug"
```

### 大图顺序点击

```bash
C:\Users\%USERNAME%\.openclaw\workspace\.venv\Scripts\python.exe skills\slider-captcha-solver\scripts\geetest_click_bigimage_test.py ^
  --url "https://demos.geetest.com/click-popup-en.html" ^
  --activate-selector ".geetest_radar_tip" ^
  --tip-selector ".geetest_tip_img" ^
  --big-item-selector ".geetest_big_item" ^
  --commit-selector ".geetest_commit" ^
  --success-selector ".geetest_success_radar_tip, .geetest_success, [aria-label=""Verification Success""]" ^
  --visual
```

## 联动技能

- `smart-login-orchestrator`：外层负责登录编排与失败后续流程
- `login-detector`：判断是否已登录或是否被拦在登录/验证页
- `human-login-gate`：自动化失败后的人工接管

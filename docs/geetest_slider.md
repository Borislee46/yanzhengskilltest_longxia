# 滑块类验证码：视觉估距与拟人拖动（`slider_solver`）

**Takeaway**

当前 `scripts/slider_solver.py` 把滑块题拆成两层：

1. 先估计目标水平位移 `total_dx`
2. 再生成带过冲、回拉、抖动和停顿的拖动轨迹

实现上不是“匀速拖过去”这么简单，而是把视觉定位和行为伪装分开处理。下文按当前代码整理；若源码更新，以代码为准。

---

## 运行模式

- `--mode ratio`：不看图，只按轨道宽度、滑块宽度和 `--slide-ratio` 估算位移。公式是 `max(track.width - slider.width, 1.0) * slide_ratio`。
- `--mode opencv`：从验证码背景图中估计缺口位置。要求提供 `--captcha-selector`；若再提供 `--piece-selector`，优先走拼图块模板匹配，否则直接走轮廓回退。

`run_attempt()` 的执行顺序是：

1. 点击 `--activate-selector` 打开验证码
2. 等待 `--track-selector` 和 `--slider-selector`
3. 计算 `total_dx`
4. 调 `human_drag()` 执行拖动
5. 用 `check_success()` 轮询成功信号

---

## 视觉层（`--mode opencv`）

### 1. 图像获取

`get_element_image_bgr()` 会按元素类型分两路取图：

- 目标元素是 `canvas`：在页面里直接执行 `toDataURL("image/png")`，再解码成 OpenCV 图像。
- 其他元素：调用 Playwright `screenshot(type="png")`，再解码。

当 `keep_alpha=True` 时保留透明通道，用于拼图块裁剪。

### 2. 主路径：拼图块边缘模板匹配

当存在 `--piece-selector` 时，`compute_slide_distance_opencv()` 会先尝试更稳定的模板匹配。

#### 2.1 拼图块裁剪

- 若拼图图像是 4 通道 RGBA，取 Alpha 通道非零区域。
- 用 `cv2.boundingRect()` 取出最小外接矩形。
- 裁出拼图块的 BGR 子图，并记录其在原拼图画布里的横向起点 `piece_x_start`。

这样做的目的，是把透明边缘裁掉，减少模板匹配时的空白噪声。

#### 2.2 边缘域匹配

- 背景图和彩块图都先转灰度。
- 两边都做 `cv2.Canny(..., 100, 200)`。
- 在边缘图上执行 `cv2.matchTemplate(..., cv2.TM_CCOEFF_NORMED)`。

若最大相关分数 `max_val > 0.15`，则认为命中有效：

- `gap_x = max_loc[0] - piece_x_start`
- `raw = gap_x - piece_offset_x`
- 再按轨道可移动范围 `max_dx = track.width - slider.width` 做夹紧
- 最终返回 `max(1.0, min(max_dx, raw))`

这里的 `--piece-offset-x` 不是图像内部裁剪偏移，而是业务层校准量，用来修正“看到的缺口左缘”和“真正应拖动距离”之间的差。

### 3. 回退路径：背景轮廓扫描

模板匹配失败，或者根本没传 `--piece-selector` 时，会退回 `gap_x_from_bgr()`。

这一路的逻辑更简单：

- 背景图转灰度
- 高斯模糊
- `Canny(50, 150)` 提边
- `findContours()` 找外轮廓
- 按面积、宽高做启发式过滤
- 把候选按 `x` 从小到大排序，取最左候选的 `x` 作为 `gap_x`

这不是高精度几何识别，更像保底方案。优点是依赖少；缺点是容易受背景纹理和 UI 边框影响。

### 4. 调试输出

当存在进度面板或 `--debug-dir` 时，OpenCV 阶段会额外落一些中间产物：

- 模板匹配预览图
- 轮廓候选预览图
- 失败时整页截图 `fail_page_<attempt>.png`
- `--debug-dir/videos/` 下的视频录制

如果 `--debug-dir` 已设置，脚本还会在进入尝试前保存一次 `captcha_before.png`。

---

## 行为层（`human_drag`）

`human_drag()` 不是一次 `mouse.move()`，而是明确分成两个阶段。

### 1. 起手

- 先在起点附近 `±1px` 微移一次
- 等待 `80~220ms`
- `mouse.down()`
- 再等 `50~140ms`

### 2. 第一阶段：过冲

- 过冲量 `overshoot` 随机取 `8~20px`
- 第一阶段目标是 `total_dx + overshoot`
- 步数约占总步数的 `75%`
- 横向扰动约 `±3.5px`
- 纵向扰动约 `±3px`
- 位移插值使用 `ease_out_cubic()`
- 中间段更快，靠近两端更慢

### 3. 中间停顿

过冲后暂停 `120~250ms`，模拟人看到“拉过头了”的反应间隔。

### 4. 第二阶段：回拉修正

- 从过冲终点回拉到真实目标
- 剩余步数全部用于回拉
- 横向扰动约 `±1.5px`
- 纵向扰动约 `±2px`
- 每步等待 `40~90ms`

### 5. 释放

- 最后再等 `60~150ms`
- `mouse.up()`

这套轨迹的核心不是绝对拟真，而是打破“理想直线 + 匀速 + 无停顿”的强自动化特征。

---

## 成功判定

`check_success()` 的逻辑很直接：

- 若 `--success-url-contains` 非空，且当前 URL 包含该子串，判成功
- 若 `--success-selector` 非空，且 `page.query_selector(selector)` 能找到元素，判成功
- 每 `200ms` 轮询一次，直到 `--success-wait-ms` 超时

注意两点：

- 这里检查的是“元素是否能查到”，不是 `is_visible()`
- 因此 `--success-selector` 最好传稳定、只会在成功后出现在 DOM 里的选择器

脚本启动时还会强校验：`--success-url-contains` 和 `--success-selector` 至少给一个，否则直接退出。

---

## 关键参数

- `--activate-selector`：触发验证码出现的入口，比如 Geetest 雷达按钮
- `--activate-wait-ms`：点击入口后的额外等待
- `--slider-selector`：滑块按钮
- `--track-selector`：滑轨区域
- `--captcha-selector`：OpenCV 模式下的背景图或背景 canvas
- `--piece-selector`：可选，拼图块图层；有它时优先模板匹配
- `--piece-offset-x`：图像定位到拖动距离的校准量
- `--slide-ratio`：`ratio` 模式下的经验比例
- `--steps`：总拖动步数
- `--attempts`：失败后重试次数
- `--state`：Playwright `storage_state` JSON
- `--headless`：带参布尔；默认 `False`，也就是默认有头
- `--debug-dir`：调试截图和视频目录
- `--no-window`：关闭 OpenClaw 进度/面板钩子

---

## 测试指令

在仓库根目录执行：

```text
cd C:\Users\%USERNAME%\.openclaw\workspace
.\.venv\Scripts\python.exe skills\slider-captcha-solver\scripts\slider_solver.py --url "https://demos.geetest.com/slide-en.html" --activate-selector ".geetest_radar_tip" --activate-wait-ms 2000 --slider-selector ".geetest_slider_button" --track-selector ".geetest_slider_track" --captcha-selector ".geetest_canvas_bg" --piece-selector ".geetest_canvas_slice" --mode opencv --steps 32 --attempts 3 --captcha-timeout 25000 --success-selector ".geetest_success_radar_tip, .geetest_success, .geetest_success_box" --success-wait-ms 15000 --headless false --debug-dir "data\captcha_test\geetest_debug"
```

补充说明：

- 这个脚本的 `--headless` 不是 `BooleanOptionalAction`，而是手写解析 `true/false/yes/1`
- 缺省值是 `False`，所以默认就是有界面
- 若 `--debug-dir` 开启，会同时录视频

---

## 结论

当前 `slider_solver` 的核心方法论是：

- 视觉层用“拼图块边缘模板匹配优先，背景轮廓扫描兜底”估出 `total_dx`
- 行为层用“过冲 + 停顿 + 回拉 + 微扰”把拖动轨迹做得不那么机械

它更适合自动化测试、样本分析和策略研究，不保证对所有站点、所有风控版本都稳定生效。

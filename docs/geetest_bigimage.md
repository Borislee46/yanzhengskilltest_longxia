# 大图顺序点选验证码：实现方法与代码对照（Geetest Click / `geetest_click_bigimage`）

**Takeaway**

这类题没有“滑多远”这个单一目标，当前实现真正做的是：

1. 从提示条里提取一个按从左到右排列的方向序列
2. 从大图里提取若干候选图标及其几何主轴角
3. 在候选池中做全局最优顺序指派
4. 再把结果映射回真实页面点击

因此它不是逐步贪心地“看一个提示找一个同方向图标”，而是一次性解完整个顺序问题。并且当前版本已经从“全排列暴力枚举”升级成“代价矩阵 + 线性分配”，同时把验证/重试逻辑做成了结构化状态机。下文按当前 `scripts/geetest_click_bigimage_test.py` 与 `scripts/geetest_click_bigimage/` 包内实现整理。

---

## 总体执行流程

`geetest_click_bigimage_test.py` 的主循环是：

1. 解析参数并归一化 `--headless false`
2. 启动 Playwright Chromium
3. 可选启用 `apply_page_stealth()`
4. 进入 `run_once()`
5. 在 `run_once()` 中完成：
   - 激活验证码面板
   - 截图提示条和大图
   - 执行 `run_cv_pipeline()`
   - 按规划点击
   - 点击确认按钮
   - 轮询成功或失败反馈

外层重试现在不是“失败就整页 reload”，而是分两层：

1. 优先按 `RunOnceResult.retry_scope` 决定是否**同页重试**
2. 只有在需要重置页面状态时才消耗一次 `page.reload()`

也就是说，`--attempts` 现在更接近“总预算”，而不是“每次失败都刷新页面的次数”。

---

## 视觉流水线（三步）

`pipeline.run_cv_pipeline()` 固定是三步：

1. `step_tip_arrows`
2. `step_big_icons`
3. `step_match`

输入图像来自 Playwright：

- `--tip-selector` 对应元素 `screenshot(type="png")`
- `--big-item-selector` 对应元素 `screenshot(type="png")`

点击时再取 `big_item_selector` 的 `bounding_box()`，把 CV 中的大图相对坐标映射回页面绝对坐标。

### 1. 提示条方向提取：`extract_arrow_dirs8_tip`

这一步的目标是从提示条图像中得到 `arrow_dirs: list[int]`。

处理过程：

- BGR 转灰度
- `GaussianBlur((3, 3))`
- 先尝试 `THRESH_BINARY_INV + OTSU`，再尝试 `THRESH_BINARY + OTSU`
- `findContours()` 找外轮廓
- 通过面积阈值过滤无关小块和超大块

对每个轮廓，按 `--tip-vector-mode` 求方向向量：

- `hull_diameter`：凸包最远两点方向，默认值
- `hull_far`：轮廓质心到凸包最远点方向
- `pca`：轮廓点集 SVD 主轴

随后还会做一次极性修正：

- 在轮廓 ROI 上做 `Canny(34, 100)`
- 闭运算连接边缘
- 比较向量前后半平面的边缘像素数量
- 若“后半边”显著更多，则翻转向量

最后再通过 `dir8_from_unit_vec()` 映射到 8 个固定方向之一，得到 `dir8 in [0, 7]`。

顺序是按轮廓质心 `cx` 从小到大排序，也就是提示条从左到右的点击顺序。

如果两种 Otsu 二值化都提不出有效轮廓，流水线失败阶段是 `no_arrows`。

补充一点：返回对象上还会挂 `pca_axes`，但当前匹配阶段并没有用它。

### 2. 大图候选提取：`extract_icon_regions`

这一阶段不是传统颜色阈值分割，而是先做前景抠图。

核心流程：

- 调 `transparent_background.Remover(mode="fast")`
- 得到显著图 `type="map"`
- 取 `mask > 32` 作为前景掩码
- 对掩码做一次闭运算
- 连通域分析
- 对质心距离 `< 15px` 的邻近连通域画粗线桥接，防止单个图标碎成多块
- 再重新做一次连通域分析

这里有两个工程化细节：

1. `Remover` 做了**进程内缓存**
   - 同一次脚本里的第 2 次及后续尝试不会重新初始化模型
   - 所以验证码失败后的同页重试，CV 冷启动成本会明显下降
2. 当前改成了 `type="map"` 而不是 `type="rgba"`
   - 因为这里只需要前景掩码，不需要完整 matting 后处理
   - 这样更适合在线推理场景

每个候选图标会提这些特征：

- `center`：连通域质心，后续真实点击就基于它
- `bbox`
- `area`
- `mask`
- `pca_ang`：PCA 主轴角，范围折叠到 `0~180`
- `aniso`：各向异性

虽然字典里也保留了 `dir8`、`dir_conf`、`vec` 这些字段，但当前实现里它们基本是兼容旧接口的占位：

- `dir8` 固定写 `0`
- `dir_conf` 固定 `1.0`
- `vec` 固定 `[1.0, 0.0]`

真正参与匹配的是 `pca_ang`。

候选不再只按面积排序，而是做了一个**保守排序**：

- 优先看 `aniso`
- 再看 `area`

原因是：

- `aniso` 高，通常代表主轴更稳定，更适合拿来做 PCA 轴角匹配
- `area` 大，通常更像真实图标而不是碎噪声

但这里没有做激进阈值过滤，只是排序后截断，因为：

- 真目标也可能被分割得不够“细长”
- 过早强过滤容易把真目标删掉

截断时也不再机械地取 `icon_pool_max`，而是内部按 `expect_n` 留一部分 buffer，再与 `icon_pool_max` 共同限制。若最终候选数仍小于提示步数，失败阶段是 `icons_lt_arrows`。

### 3. 顺序匹配：`match_icons_by_dir8_sequence`

虽然函数名里有 `dir8`，但真实代价函数不是“方向编号是否相同”，而是提示方向轴和图标 PCA 主轴之间的角度差。

具体做法：

- 把每个提示方向 `d` 转成目标轴角 `target = (d * 45) % 180`
- 这个角度是无向轴角，所以周期按 180 度算
- 额外枚举全局偏移 `delta in {0, 90}`
- 对每个 `delta`，构造一个 `m x n` 的代价矩阵
- 用 `scipy.optimize.linear_sum_assignment()` 做最小权匹配
- 目标是最小化：

`sum_k angle_dist((target_k + delta) % 180, icons[perm[k]].pca_ang)`

其中 `angle_dist()` 会把差值折叠到 `0~90`。

输出包括：

- `centers`：每一步应点击的大图相对坐标
- `match_scores`：按角度差粗略换算出的 0~1 分数，不是概率
- `match_icon_idx`：命中的候选下标
- `match_modes`：`pca_axis_d0` 或 `pca_axis_d90`

所以当前版本没有“dir8 模式 vs 点积模式”的双分支；匹配本质上是“无向轴角 + 全局 0/90 偏移 + 线性分配”。

这次改造的关键意义是：

- 旧版是全排列暴力枚举，候选池一大就会组合爆炸
- 现在保留同样的目标函数，但把复杂度降到了工程可用的范围

---

## 行为层与页面交互

### 1. 激活与截图

`run_once()` 会先：

- 如果大图面板已经打开，则直接复用
- 否则等待并点击 `--activate-selector`
- 用短轮询检查 `tip` 和 `big` 是否都已经达到“可截图尺寸”
- 再用短轮询观察 `--loading-selector`
- 若 loading 长时间不消失，但题面已经稳定可截图，则提前 fallback
- 最后只做一个很短的 settle 等待

之后才去截图提示条和大图。

这里的设计重点是：

- 目标不是“等到页面完全安静”，而是“尽快拿到稳定可截图的题面”
- 因为真实页面里经常会出现 spinner 还在，但图其实已经能用了
- 如果继续机械地等 `loading hidden`，就会把整轮延迟白白拖长

### 2. 点击执行

CV 得到的大图相对坐标 `(rx, ry)` 会映射成页面坐标：

- `px = box.x + rx + uniform(-jitter_px, jitter_px)`
- `py = box.y + ry + uniform(-jitter_px, jitter_px)`

也就是 `--jitter-px` 直接加在最终点击点上。

默认 `--human-mouse` 开启，此时每一步点击不是瞬移，而是：

- 用 `mouse_bezier_move_to()` 走二次贝塞尔轨迹
- 中途带高斯抖动
- 末尾加 `mouse.down()` / `mouse.up()` 间隔

两次点击之间还会等待 `--click-delay-min-ms ~ --click-delay-max-ms` 的随机时间。

### 3. 提交按钮

完成所有图标点击后，脚本会：

- 先等 `400ms`
- 尝试等待 `--commit-selector` 对应按钮不再带 `geetest_disable`
- 若能拿到按钮 `bounding_box()`，就用同样的拟人鼠标移动过去点
- 否则退回 `commit.click()`

如果按钮始终不可点击，当前不会静默吞掉，而是把状态记成 `commit_not_ready`，交给外层决定是同页重试还是整页刷新。

### 4. 隐身与视觉调试

- `--stealth` 默认开启：先注入 `navigator.webdriver = undefined`
- 若本机装了 `playwright-stealth`，再额外调用 `stealth_sync(page)`
- 导入失败会静默跳过，不会中断流程

`--visual` 打开后会发生几件事：

- 强制 `headless = False`
- 若 `--slow-mo` 没显式给值，则默认设为 `40`
- CV 中间结果会通过 `inject_fade_image_overlay()` 在页面右侧 sidecar 预览
- 执行前会用 `inject_click_plan_overlay()` 在大图上叠加序号和折线

`--visual-mouse-smooth` 则控制可视化时鼠标移动是否更平滑。

---

## 验证逻辑

这一部分是当前代码里比较容易被旧文档漏掉的地方。

点击确认后，`run_once()` 不是简单看一次成功选择器，而是循环轮询，并且会返回结构化状态而不是裸布尔值。

### 成功条件

最终成功仍然要求“成功信号稳定”，但实现细节已经比旧版更稳：

1. 历史上见过原始成功信号
   - `--success-url-contains` 命中当前 URL，或
   - `--success-selector` 里任一选择器对应元素可见
2. 历史上见过大图验证码面板消失
   - `--big-item-selector` 查不到，或元素已不可见
3. 以上状态连续命中 `SUCCESS_STREAK_POLLS = 3` 次

也就是说：

- success DOM 和 panel 消失不要求一定在同一拍出现
- 但必须都曾经出现过
- 最后还要经过连续 3 次确认，避免瞬时抖动误判

### 失败条件

若在 `--verify-text-scope-selector` 指定容器里看到了 `--failure-text-substrings` 中任意文本（默认包括 `Please try again`、`请重试` 等），则直接判失败，失败阶段记为 `try_again_feedback`。

此外，当前实现还会检测**题面是否在验证阶段自动换新**：

- 在轮询过程中定期重新截取 `tip + big`
- 若其 hash 和本轮点击前的题面 hash 不同
- 则记为 `new_challenge_spawned`

这个状态非常重要，因为它意味着：

- 当前题已经无效
- 但页面本身往往仍然可用
- 外层更适合做“同页重试”，而不是立刻整页 reload

### 轮询节奏

- 轮询间隔由 `--verify-poll-ms` 控制，默认 `80ms`
- 总超时由 `--success-wait-ms` 控制
- 若既没看到明确失败，也没稳定成功：
  - 完全没有成功迹象时记为 `verify_timeout`
  - 已经出现过部分信号但始终没闭环时记为 `ambiguous_verify_state`

---

## 样本与调试产物

当前点击大图脚本支持把原始样本和结构化元数据一起落盘。

相关参数：

- `--sample-base-dir`
- `--sample-policy`
- `--sample-success-keep-fraction`
- `--sample-no-raw-subdir`
- `--sample-jsonl`
- `--debug-dir`

样本落盘时会写：

- `_tip.png`
- `_big.png`
- `_tip_arrows.png`
- `_icons.png`
- 对应 `.json`
- 可选 `samples.jsonl`

JSON 里会保存：

- `arrow_dirs`
- `pool_candidates`
- `click_centers_big`
- `match_icon_idx`
- `match_modes`
- `match_scores`
- `icons_summary`
- `failure_stage`
- `tip_vector_mode`

现在 `icons_summary` 里记录的是更贴近真实决策的特征：

- `center`
- `pca_ang`
- `aniso`

而不是旧版那种遗留的 `dir8/dir_conf/vec` 占位字段。

成功样本是否保留，取决于 `--sample-policy` 和 `--sample-success-keep-fraction`。

---

## 关键参数

- `--tip-selector`：提示条截图源
- `--big-item-selector`：大图截图源，也是点击坐标的映射基准
- `--loading-selector`：大图加载遮罩
- `--commit-selector`：确认按钮
- `--tip-vector-mode`：提示方向提取策略
- `--icon-pool-max`：候选池上限
- `--seg-device`：前景分割模型设备选择，`auto` 会优先 CUDA
- `--jitter-px`：点击扰动半径
- `--human-mouse`：是否走贝塞尔拟人鼠标
- `--stealth`：是否做 webdriver 隐身
- `--visual`：是否展示中间结果和点击规划叠层
- `--print-alignment`：打印每步匹配结果，默认开
- `--verbose-match`：额外打印候选图标 profile
- `--in-page-retries`：同页重试上限
- `--page-reloads`：整页 reload 上限
- `--headless`：默认 `True`
- `--no-headless`：显式有头

这里和 `slider_solver` 不同：这个脚本默认是无头。

---

## 测试指令

在仓库根目录执行：

```text
cd C:\Users\%USERNAME%\.openclaw\workspace
.\.venv\Scripts\python.exe skills\slider-captcha-solver\scripts\geetest_click_bigimage_test.py --url "https://demos.geetest.com/click-popup-en.html" --activate-selector ".geetest_radar_tip" --activate-wait-ms 2500 --tip-selector ".geetest_tip_img" --big-item-selector ".geetest_big_item" --loading-selector ".geetest_item_loading" --commit-selector ".geetest_commit" --captcha-timeout 25000 --attempts 2 --success-wait-ms 12000 --headless false --jitter-px 6 --click-delay-min-ms 500 --click-delay-max-ms 1200 --tip-vector-mode hull_diameter
```

补充说明：

- `--headless false`、`--headless 0`、`--headless no` 会先被脚本归一成 `--no-headless`
- 若你只是想直接开可视化，传 `--visual` 即可，它会自动切到有头模式

依赖包括：

- `opencv-python` / `opencv-python-headless`
- `numpy`
- `transparent-background`
- `Pillow`
- `playwright`

如果要进一步攒训练样本，可结合 `GEETEST_RAW_SAMPLES.md`。

---

## 工程设计说明

这一版实现真正想解决的，不只是“能不能点对”，而是下面四个工程问题：

### 1. 不要让纯等待拖垮整轮延迟

验证码这种流程里，页面状态经常不是严格同步的：

- DOM 已经可见
- spinner 还没消失
- 题面已经稳定
- 成功信号和面板收起也可能错开

所以工程上更重要的是“用短轮询识别可用态”，而不是迷信某一个单点信号。

### 2. 不要把所有失败都混成一种失败

`try_again_feedback`、`new_challenge_spawned`、`commit_not_ready`、`missing_dom` 看起来都是“没过”，但后续动作完全不同：

- 有些应该同页重试
- 有些应该整页 reload
- 有些说明 CV 不稳定
- 有些说明页面状态坏了

这就是为什么 `run_once()` 要返回结构化结果，而不是 `True/False`。

### 3. 不要让匹配阶段组合爆炸

只要候选数一大，全排列就会很快不可用。这里把问题重新表述为最小权匹配之后，复杂度和可维护性都更合理。

### 4. 日志必须反映真实决策特征

当前点击决策真正依赖的是：

- `tip_dir8`
- `icon.pca_ang`
- `icon.aniso`
- `match_score`
- `match_mode`

所以日志和样本也应该围绕这些特征展开。否则后面调参时，很容易被旧字段误导。

---

## 结论

当前 `geetest_click_bigimage` 的核心不是分类器式“识别每个图标是什么”，而是：

- 提示条给出一个离散方向序列
- 大图给出一组候选连通域及其 PCA 主轴角
- 全局匹配阶段用线性分配最小化顺序角误差
- 行为层再把这组中心点映射回真实页面执行
- 验证层把结果区分成可观测状态，再由外层决定同页重试还是 reload

如果以后更换候选检测方式，比如换成目标检测模型，最可能替换的是 `extract_icon_regions()`；而 `tip -> big -> match` 这条主流水线接口可以继续复用。

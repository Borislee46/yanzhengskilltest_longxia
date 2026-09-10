# slider-captcha-solver

> 免责声明：本项目仅供学习、研究及已授权场景下的自动化测试使用。未经授权对第三方站点进行自动化操作可能违反其服务条款，使用者自行承担相关责任。
> 思路：https://juejin.cn/post/7637801278518968335

## Demo

| | 预览（GIF） | 全流程（MP4） |
|:--|:------------|:----------------------------------|
| **滑块** | ![slider demo](docs/slider.gif) | [docs/slider.mp4](docs/slider.mp4) |
| **大图点箭头** | ![bigimage demo](docs/bigimage.gif) | [docs/bigimage.mp4](docs/bigimage.mp4) |

## 架构

```mermaid
%%{init: {'theme': 'neutral', 'look': 'handDrawn'}}%%
flowchart TB
  subgraph B["浏览器层 · Playwright"]
    A1["面板就绪 / 截图"]
    A2["人类化指针移动"]
    A3["点击或拖拽"]
    A4["轮询校验 · 失败则重试"]
  end

  subgraph S["滑块 · slider_solver.py"]
    S1["灰度 · Canny · 轮廓"]
    S2["拼图模板匹配 或 左缘轮廓兜底"]
    S3["缺口 x + 过冲/回拉轨迹"]
  end

  subgraph G["大图点箭头 · geetest_click_bigimage"]
    G1["提示条：Otsu · 轮廓 · 箭头方向"]
    G2["大图：transparent-background 抠图 · PCA 朝向"]
    G3["匈牙利指派 · 0°/90° 二义性择优"]
  end

  A1 --> S1
  A1 --> G1
  S1 --> S2 --> S3 --> A2
  G1 --> G2 --> G3 --> A2
  A2 --> A3 --> A4
```

---

## 背景

在日常自动化运维、数据查询等场景中，验证码是常见的自动化障碍。本项目并非追求"通杀全网"的通用方案——不同站点的 DOM 结构、坐标体系、图片压缩方式、轨迹风控策略各不相同，难以一套代码覆盖所有情况。本项目定位为**可运行的参考实现**，实际接入时通常需要根据目标站点调整选择器和校准参数。自动化失败时应及时降级至人工操作，避免无效重试。

---

## 1. 滑块验证码（单次 attempt 成功率约 100%）

脚本：`scripts/slider_solver.py`，依赖 OpenCV + Playwright。

核心思路基于边缘检测：

- **优先路径（拼图块模板匹配）**：传入 `--piece-selector` 后，对背景图和拼图块分别提取 Canny 边缘，在边缘域做 `cv2.matchTemplate` 归一化相关系数匹配。匹配分数高于阈值（0.15）则采纳，再减去 `--piece-offset-x` 校准偏移。
- **兜底路径（轮廓扫描）**：模板匹配不可用时，对背景图 Canny 边缘做轮廓检测，按面积筛选后取最左侧候选作为缺口位置。
- **比例模式（`--mode ratio`）**：完全不依赖图像分析，按轨道宽度比例滑动，适用于 demo 或弱校验场景。

拖动轨迹采用过冲 + 停顿 + 回拉的两阶段策略，期间叠加随机微抖动模拟人类操作。详细参数参考 `docs/geetest_slider.md`。

---

## 2. 大图按顺序点击（单轮 3 attempts 成功率约 90%+）

脚本：`scripts/geetest_click_bigimage_test.py`，核心算法位于 `geetest_click_bigimage/cv.py`。

此类验证码要求从大图中按提示顺序点击对应方向的图标。任务可分解为三个子问题：识别提示方向、提取大图图标、将两者建立对应关系。

### 2.1 提示条方向提取

灰度化 → 高斯滤波 → Otsu 自适应二值化 → 轮廓提取。对每个轮廓计算凸包、最远点对或 PCA 主方向，得到方向向量。随后通过 `refine_vector_polarity` 利用 Canny 边缘在方向正负半区的分布密度校准箭头头尾，避免方向取反。

### 2.2 大图图标分割与特征提取

使用 InSPyReNet（`transparent-background`）进行前景分割生成 alpha 掩码，经形态学闭运算后做连通域分析。对每个候选区域计算 PCA 主轴角和各向异性，按 `(aniso, area)` 排序后截断候选池（默认上限 16）。

### 2.3 全局最优匹配

将提示方向量化为 8 个离散方向（0°~315°，每 45° 一档），候选图标取 PCA 主轴角。构建角度差代价矩阵，以匈牙利算法（`scipy.optimize.linear_sum_assignment`）求解全局最优指派。考虑到图标与提示之间可能存在整体 90° 旋转偏差，分别计算 0° 和 90° 两种全局偏置下的总误差，取较小者。

验证阶段轮询 success selector + 面板消失 + 连续多拍确认，同时监测题面 hash 变化以识别自动换题。

详细说明参考 `docs/geetest_bigimage.md`。

---

## 依赖安装

```bash
pip install -r scripts/requirements.txt
playwright install chromium
```

核心依赖：`playwright`、`numpy`、`opencv-python-headless`、`playwright-stealth`、`transparent-background`。

---

## 其他文档

- 参数说明、示例命令、退出码、与其他 skill 的协作方式：`SKILL.md`
- 滑块方法论详解：`docs/geetest_slider.md`
- 大图点选方法论详解：`docs/geetest_bigimage.md`

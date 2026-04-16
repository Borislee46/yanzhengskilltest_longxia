# slider-captcha-solver

> 免责声明：**我自己拿来测着玩的，别拿这个去搞别人网站！！！** 未经授权扫站、撞库、绕过风控那种事别做，出了事。。。自行负责吧。vibe越来越多了，请尊重古法安全风控和爬（hei）虫（ke）程序猿互相间的君子协议和业界微妙的平衡，感激不尽！

## Demo

|  | 预览（GIF） | 全流程（MP4，从出现验证码到结束） |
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

## 我为啥写这玩意

搞自动化登录、专家账号查点东西，验证码迟早挡路。我也没想把它做成「通杀全网」的神器——真实页面 DOM、坐标、压缩图、轨迹风控全都不一样，这仓库就是个**能跑通的参考**，卡死了就老老实实 `human-login-gate` 上人（自己做的简单的login弹窗提醒的skill），别跟它死磕。

---

## 1）滑块（单 attempt 几乎100%，稳如老狗）

脚本：`scripts/slider_solver.py`，要 OpenCV + Playwright。

这块我觉得还算好想：懂点 CV 的，基本都会往**边缘**上靠。

- **有拼图块的话（`--piece-selector`）**：背景 + 拼图截出来，RGBA 就按 alpha 把透明边裁掉，然后灰度、**Canny**，在**边缘图**上做模板匹配。分数够就认为找到缺口水平位置，再扣掉 `--piece-offset-x` 这种业务校准。
- **匹配挂了或者压根没拼图元素**：就退回**瞎蒙型**——背景同样 Canny 找轮廓，按面积筛一筛，取最左边那一坨当缺口。能凑合用，但背景花的时候也会翻车。
- 另外还有 `--mode ratio`：完全不看图，按轨道宽度比例滑，demo 或特别水的站够用。

拖动那边是过冲、回拉、抖两下假装人类，和算距离分开的。细节懒得打字了看 `docs/geetest_slider.md`。

---

## 2）大图按顺序点箭头那类（一轮 3 attempts 90%+，非常稳，效率高不吃性能）

脚本：`scripts/geetest_click_bigimage_test.py`，核心在 `geetest_click_bigimage/cv.py`。

老实讲，第一反应很多人或者AI会推 **YOLO**。我也思考过，但一细想：自己要标一版训练集的图，还要搭一套训练流水线，就为了 openclaw 里一个小 skill、用量还不高——**真的值得吗？** 我懒，算了。

后来蹲 geetest 官网想了想：人家反爬也不是抽象数学课，多半是针对**烂大街的脚本**下菜的。我这边也就是**固定业务、自己登录查数**，case by case 能搞定就行，人家也是case by case做针对性的方案，yolo显然是针对弱结构，高泛用的视觉问题解法，人机验证（至少从geetest官网呈现角度）反倒是强结构，至于泛用不泛用，反正能拦截大部分的就够用。

想通之后反而简单了：**本质就是几何题。** 八个方向里抽三个、从左到右点一遍——只要大图里图标能**抠**出来，后面就是「谁对应谁」的问题。我用 WPS 抠图试了下，现在抠图真的猛（谢谢各位 CV 前辈），代码里就用了 **`transparent-background`**，底下是 **InSPyReNet**，相当于自动抠。

具体咋做的（和代码一致，随口记一笔）：

- **提示条**：灰度、Otsu、找轮廓，方向用凸包直径之类算一个向量，再用小区域里 **Canny 两边的边缘多少** 把箭头**头尾翻对**（不然会指反）。
- **大图**：InSPyReNet 出 mask，连通域抠出一堆候选，每个算个 **PCA 主轴角**。
- **对齐**：不是贪心一个一个凑，而是建代价矩阵，**匈牙利算法**一次性指派。一开始我还想过「反正有多次 attempt 暴力试」——不对，组合一多就爆炸了，还是全局最优省事。另外图标和提示之间可能差 **整体转 90°** 这种二义性，代码里就 **`0°` 和 `90°` 两种解释各算一遍**，哪个总误差小用哪个。

更啰嗦的见 `docs/geetest_bigimage.md`。

---

## 依赖（很多ui是给老板看的，缓解AI焦虑，emmm自行删吧）

```bash
pip install -r scripts/requirements.txt
playwright install chromium
```

Windows 我习惯 `.\.venv\Scripts\python.exe` 跑（哎，需求方都是windows）。

---

## 别的文档

参数、示例命令、退出码、跟别的 skill 怎么配合：看同目录 **`SKILL.md`**。  
想和源码一行一行对：看 **`docs/geetest_slider.md`**、**`docs/geetest_bigimage.md`**。

抠图稳了，题就变成「平面几何 + 分配」——我反正是这么说服自己的，这仓库也就是把这条路落成了能跑的代码，完。

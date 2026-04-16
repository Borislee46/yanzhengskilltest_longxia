import math

import numpy as np
from scipy.optimize import linear_sum_assignment

DIR8_RIGHT = 0
DIR8_DOWN_RIGHT = 1
DIR8_DOWN = 2
DIR8_DOWN_LEFT = 3
DIR8_LEFT = 4
DIR8_UP_LEFT = 5
DIR8_UP = 6
DIR8_UP_RIGHT = 7


def dir8_unit_matrix() -> np.ndarray:
    inv_sqrt2 = 1.0 / math.sqrt(2.0)
    return np.array(
        [
            [1.0, 0.0],
            [inv_sqrt2, inv_sqrt2],
            [0.0, 1.0],
            [-inv_sqrt2, inv_sqrt2],
            [-1.0, 0.0],
            [-inv_sqrt2, -inv_sqrt2],
            [0.0, -1.0],
            [inv_sqrt2, -inv_sqrt2],
        ],
        dtype=np.float64,
    )


_U8 = dir8_unit_matrix()
_MASK_ALPHA_THRESHOLD = 32
_REMOVER_CACHE: dict[tuple[str, str], object] = {}
_MATCH_POOL_PAD = 4


def dir8_from_unit_vec(v: np.ndarray) -> tuple[int, float]:
    n = float(np.linalg.norm(v))
    if n < 1e-9:
        return DIR8_RIGHT, 0.0
    u = (v / n).astype(np.float64)
    dots = _U8 @ u
    k = int(np.argmax(dots))
    return k, float(dots[k])


def bgr_from_png_bytes(png: bytes):
    import cv2

    arr = np.frombuffer(png, dtype=np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def _resolve_seg_device(seg_device: str) -> str:
    if seg_device == "cpu":
        return "cpu"
    if seg_device == "cuda":
        return "cuda:0"
    if seg_device == "mps":
        return "mps:0"
    try:
        import torch
    except ImportError:
        return "cpu"
    if torch.cuda.is_available():
        return "cuda:0"
    if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
        return "mps:0"
    return "cpu"


def _get_remover(*, mode: str, seg_device: str):
    try:
        from transparent_background import Remover
    except ImportError:
        raise ImportError("transparent_background is required for the new InSPyReNet-based icon extraction. pip install transparent-background")
    device = _resolve_seg_device(seg_device)
    key = (mode, device)
    cached = _REMOVER_CACHE.get(key)
    if cached is not None:
        return cached, device, True
    # 模型初始化是整条链里最贵的冷启动之一，做进程内缓存能显著降低
    # 同一次脚本里的第 2 次及后续尝试延迟，尤其适合验证码失败后的同页重试。
    rem = Remover(mode=mode, device=device)
    _REMOVER_CACHE[key] = rem
    return rem, device, False


def pca_unit_from_points(pts: np.ndarray) -> np.ndarray:
    pts = pts.astype(np.float64)
    mean = pts.mean(axis=0)
    c = pts - mean
    if c.shape[0] < 2:
        return np.array([1.0, 0.0], dtype=np.float64)
    _, _, vt = np.linalg.svd(c, full_matrices=False)
    v = vt[0].copy()
    n = float(np.linalg.norm(v))
    if n < 1e-9:
        return np.array([1.0, 0.0], dtype=np.float64)
    return v / n


def _unit_xy(dx: float, dy: float) -> np.ndarray:
    n = math.hypot(dx, dy)
    if n < 1e-6:
        return np.array([1.0, 0.0], dtype=np.float64)
    return np.array([dx / n, dy / n], dtype=np.float64)


def tip_dir_vec_hull_far(cnt: np.ndarray, cx: float, cy: float) -> np.ndarray:
    import cv2

    hull = cv2.convexHull(cnt, returnPoints=True)
    hp = hull.reshape(-1, 2).astype(np.float64)
    c = np.array([cx, cy], dtype=np.float64)
    d2 = np.sum((hp - c) ** 2, axis=1)
    i = int(np.argmax(d2))
    v = hp[i] - c
    return _unit_xy(float(v[0]), float(v[1]))


def tip_dir_vec_hull_diameter(cnt: np.ndarray) -> np.ndarray:
    import cv2

    hull = cv2.convexHull(cnt, returnPoints=True)
    hp = hull.reshape(-1, 2).astype(np.float64)
    n = len(hp)
    if n < 2:
        return np.array([1.0, 0.0], dtype=np.float64)
    best = -1.0
    pi = pj = 0
    for i in range(n):
        for j in range(i + 1, n):
            d2 = float(np.sum((hp[i] - hp[j]) ** 2))
            if d2 > best:
                best = d2
                pi, pj = i, j
    v = hp[pj] - hp[pi]
    return _unit_xy(float(v[0]), float(v[1]))


def refine_vector_polarity(bf: np.ndarray, v: np.ndarray) -> np.ndarray:
    import cv2

    hh, ww = bf.shape[:2]
    ed = cv2.Canny(bf, 34, 100)
    ed = cv2.morphologyEx(ed, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    if np.count_nonzero(ed) < 10:
        return v
    cx = 0.5 * (ww - 1)
    cy = 0.5 * (hh - 1)
    vx, vy = float(v[0]), float(v[1])
    ys, xs = np.mgrid[0:hh, 0:ww]
    proj = (xs.astype(np.float64) - cx) * vx + (ys.astype(np.float64) - cy) * vy
    front = proj > 0
    back = ~front
    nf = int(np.count_nonzero(np.logical_and(ed > 0, front)))
    nb = int(np.count_nonzero(np.logical_and(ed > 0, back)))
    tot = nf + nb
    if tot < 8:
        return v
    if nb > nf * 1.06 or (nb > nf and (nb - nf) > max(6, int(0.05 * tot))):
        return -v
    return v


def get_pca_angle_and_aniso(mask):
    ys, xs = np.where(mask > 0)
    if len(ys) == 0: return 0.0, 1.0
    pts = np.column_stack([xs, ys]).astype(np.float64)
    mu = pts.mean(axis=0)
    cov = np.cov(pts, rowvar=False)
    eigvals, eigvecs = np.linalg.eigh(cov)
    u = eigvecs[:, 1]
    angle_rad = math.atan2(u[1], u[0])
    angle_deg = angle_rad * 180 / math.pi
    if angle_deg < 0: angle_deg += 180.0
    
    anisotropy = eigvals[1] / max(eigvals[0], 1e-12)
    return angle_deg, anisotropy


def _candidate_rank_key(item: dict) -> tuple[float, float]:
    aniso = float(item.get("aniso", 1.0))
    area = float(item.get("area", 0.0))
    # 这里只做保守排序，不做激进阈值过滤：
    # aniso 高通常意味着主轴更稳定，area 大通常意味着更像真实图标而不是碎噪声。
    # 但这两个特征都不够“强”，所以只用于把更靠谱的候选排到前面，避免误删真目标。
    return min(aniso, 8.0), area


def _match_pool_cap(expect_n: int, icon_pool_max: int) -> int:
    base = max(expect_n + _MATCH_POOL_PAD, expect_n * 2)
    # 候选池不能只等于 expect_n，否则一旦前面有 1~2 个假阳性就会把真目标挤掉；
    # 但也不能无上限扩大，否则匹配阶段会重新引入不必要的噪声和计算量。
    return max(expect_n, min(icon_pool_max, base))

class IntListWithPCA(list):
    pca_axes: list[float]

def extract_arrow_dirs8_tip(
    bgr: np.ndarray,
    debug_prefix: str | None,
    *,
    tip_vector_mode: str = "hull_diameter",
    prog=None,
    visual_cb=None,
) -> IntListWithPCA:
    import cv2
    import os
    import tempfile

    if prog:
        prog.update(32, "分析提示条区域", detail="图像灰度化与高斯滤波...", phase="thinking")

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    h, w = blur.shape[:2]
    min_a = max(16, int(h * w * 0.0015))
    max_a = int(h * w * 0.48)
    items: list[tuple[float, np.ndarray, object, float]] = [] # cx, v, cnt, pca_ang
    
    if prog:
        prog.update(34, "提取提示目标序列", detail="Otsu 二值化与连通域分析提取提示箭头", phase="thinking")
        
    for inv in (True, False):
        code = cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU if inv else cv2.THRESH_BINARY + cv2.THRESH_OTSU
        _, bw = cv2.threshold(blur, 0, 255, code)
        contours, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        items = []
        for cnt in contours:
            a = float(cv2.contourArea(cnt))
            if a < min_a or a > max_a:
                continue
            m = cv2.moments(cnt)
            if m["m00"] < 1e-6:
                continue
            cx = m["m10"] / m["m00"]
            cy = m["m01"] / m["m00"]
            pts = cnt.reshape(-1, 2)
            if tip_vector_mode == "pca":
                v = pca_unit_from_points(pts)
            elif tip_vector_mode == "hull_far":
                v = tip_dir_vec_hull_far(cnt, cx, cy)
            elif tip_vector_mode == "hull_diameter":
                v = tip_dir_vec_hull_diameter(cnt)
            else:
                v = tip_dir_vec_hull_diameter(cnt)
            x, y, cw, ch = cv2.boundingRect(cnt)
            pad = 3
            y0 = max(0, y - pad)
            y1 = min(h, y + ch + pad)
            x0 = max(0, x - pad)
            x1 = min(w, x + cw + pad)
            roi = blur[y0:y1, x0:x1]
            if roi.size > 0:
                v = refine_vector_polarity(roi, v)
                
            mask_i = np.zeros((h, w), dtype=np.uint8)
            cv2.drawContours(mask_i, [cnt], -1, 255, -1)
            pca_ang, _ = get_pca_angle_and_aniso(mask_i)
            
            items.append((cx, v, cnt, pca_ang))
        if items:
            break
    items.sort(key=lambda t: t[0])
    
    if prog and items:
        prog.update(36, "提取提示目标序列", detail=f"已识别出 {len(items)} 个提示目标，正在推断极性...", phase="thinking")
        vis = bgr.copy()
        for i, (_, v, cnt, _) in enumerate(items):
            cv2.drawContours(vis, [cnt], -1, (0, 255, 0), 1)
            cxy = tuple(map(int, cnt.mean(axis=0)[0]))
            e = (int(cxy[0] + 18 * v[0]), int(cxy[1] + 18 * v[1]))
            cv2.arrowedLine(vis, cxy, e, (0, 0, 255), 1, tipLength=0.25)
            d8, _ = dir8_from_unit_vec(v)
            cv2.putText(vis, f"{i}d{d8}", cxy, cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 0, 0), 1)
        fd, tmp_path = tempfile.mkstemp(suffix="_tip_arrows.png")
        os.close(fd)
        cv2.imwrite(tmp_path, vis)
        prog.preview_image(tmp_path)
        if visual_cb:
            visual_cb(vis, "提取提示序列方向", True)
        
    if debug_prefix:
        vis = bgr.copy()
        for i, (_, v, cnt, _) in enumerate(items):
            cv2.drawContours(vis, [cnt], -1, (0, 255, 0), 1)
            cxy = tuple(map(int, cnt.mean(axis=0)[0]))
            e = (int(cxy[0] + 18 * v[0]), int(cxy[1] + 18 * v[1]))
            cv2.arrowedLine(vis, cxy, e, (0, 0, 255), 1, tipLength=0.25)
            d8, _ = dir8_from_unit_vec(v)
            cv2.putText(vis, f"{i}d{d8}", cxy, cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 0, 0), 1)
        cv2.imwrite(f"{debug_prefix}_tip_arrows.png", vis)
    out = IntListWithPCA()
    for _, v, _, _ in items:
        d8, _ = dir8_from_unit_vec(v)
        out.append(d8)
        
    out.pca_axes = [item[3] for item in items]
    return out


def extract_icon_regions(
    bgr: np.ndarray,
    expect_n: int,
    debug_prefix: str | None,
    *,
    icon_pool_max: int = 16,
    seg_device: str = "auto",
    prog=None,
    visual_cb=None,
) -> list[dict]:
    import cv2
    import os
    import tempfile
    
    if prog:
        prog.update(38, "启动深度抠图", detail="准备加载 InSPyReNet 模型...", phase="thinking")

    h, w = bgr.shape[:2]
    rem, resolved_device, reused = _get_remover(mode="fast", seg_device=seg_device)
    
    if prog:
        cache_hint = "复用已加载模型" if reused else "首次加载模型"
        prog.update(40, "深度网络剥离背景", detail=f"{cache_hint}，设备 {resolved_device}", phase="executing")
        
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    saliency = rem.process(rgb, type="map")
    if saliency.ndim == 3:
        saliency = saliency[:, :, 0]
    mask = ((saliency > _MASK_ALPHA_THRESHOLD).astype(np.uint8)) * 255
    
    if prog:
        prog.update(46, "背景剥离完成", detail="获取到前景 Alpha 掩码", phase="analyzing")
        fd, tmp_path = tempfile.mkstemp(suffix="_matting_mask.png")
        os.close(fd)
        cv2.imwrite(tmp_path, mask)
        prog.preview_image(tmp_path)
        if visual_cb:
            visual_cb(cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR), "InSPyReNet Alpha Mask", False)
        prog.update(48, "提取候选图标连通域", detail="形态学操作与连通域计算", phase="analyzing")
    
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, ker)
    
    img_area = float(h * w)
    n, labels, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n > 2:
        idxs = []
        min_a = max(16, int(img_area * 0.00015))
        max_a = int(img_area * 0.42)
        for i in range(1, n):
            a = int(stats[i, cv2.CC_STAT_AREA])
            if min_a <= a <= max_a:
                idxs.append(i)
        
        thick = max(3, min(21, int(15.0 * 0.15)))
        for ii in range(len(idxs)):
            for jj in range(ii + 1, len(idxs)):
                i, j = idxs[ii], idxs[jj]
                p1 = (int(round(centroids[i][0])), int(round(centroids[i][1])))
                p2 = (int(round(centroids[j][0])), int(round(centroids[j][1])))
                d = math.hypot(float(p1[0] - p2[0]), float(p1[1] - p2[1]))
                if 0 < d < 15.0:
                    cv2.line(mask, p1, p2, 255, thickness=thick, lineType=cv2.LINE_8)
                    
    n, labels, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    
    out: list[dict] = []
    min_a = max(16, int(h * w * 0.0015))
    max_a = int(h * w * 0.48)
    
    for i in range(1, n):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if area < min_a or area > max_a:
            continue
        cx, cy = float(centroids[i][0]), float(centroids[i][1])
        comp_mask = ((labels == i).astype(np.uint8)) * 255
        
        pca_ang, aniso = get_pca_angle_and_aniso(comp_mask)
        
        out.append(
            {
                "center": (cx, cy),
                "area": area,
                "mask": comp_mask,
                "pca_ang": pca_ang,
                "aniso": aniso,
                "dir8": 0, # Legacy fallback
                "dir_conf": 1.0,
                "vec": np.array([1.0, 0.0], dtype=np.float64),
                "bbox": (
                    int(stats[i, cv2.CC_STAT_LEFT]),
                    int(stats[i, cv2.CC_STAT_TOP]),
                    int(stats[i, cv2.CC_STAT_WIDTH]),
                    int(stats[i, cv2.CC_STAT_HEIGHT])
                )
            }
        )
        
    out.sort(key=_candidate_rank_key, reverse=True)
    out = out[:_match_pool_cap(expect_n, icon_pool_max)]
    
    if debug_prefix or visual_cb:
        vis = bgr.copy()
        for i, d in enumerate(out):
            cxy = (int(d["center"][0]), int(d["center"][1]))
            pca_ang = d["pca_ang"]
            cv2.circle(vis, cxy, 6, (0, 200, 0), 2)
            
            # Draw PCA axis
            angle_rad = pca_ang * math.pi / 180.0
            dx = math.cos(angle_rad) * 28
            dy = math.sin(angle_rad) * 28
            e = (int(cxy[0] + dx), int(cxy[1] + dy))
            cv2.arrowedLine(vis, cxy, e, (0, 0, 255), 2, tipLength=0.2)
            cv2.putText(
                vis,
                f"{i}: {pca_ang:.0f}deg",
                (cxy[0] - 6, cxy[1] - 6 - i * 12),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (255, 255, 0),
                2,
            )
        if debug_prefix:
            cv2.imwrite(f"{debug_prefix}_icons.png", vis)
        if visual_cb:
            visual_cb(vis, "候选图标 PCA 特征提取", False)
        
    return out


def match_icons_by_dir8_sequence(
    arrow_dirs: list[int],
    icons: list[dict],
    prog=None,
    visual_cb=None,
) -> tuple[list[tuple[float, float]], list[float], list[int], list[str]]:
    m = len(arrow_dirs)
    n = len(icons)
    
    if prog:
        prog.update(55, "线性分配最佳指派", detail=f"计算 {m}x{n} 代价矩阵并寻找全局最优匹配...", phase="analyzing")
        
    if n < m:
        raise RuntimeError("not enough icon candidates for arrows")
        
    target_axes = [(d * 45) % 180 for d in arrow_dirs]
    
    def angle_dist(a, b):
        diff = abs(a - b) % 180
        return min(diff, 180 - diff)

    best_perm: list[int] | None = None
    best_total = float("inf")
    best_delta = 0
    
    for delta in [0, 90]:
        shifted_targets = [(t + delta) % 180 for t in target_axes]
        # 这里把“每个提示位置”看成左边槽位，把“候选图标”看成右边节点，
        # cost[k, j] 就是第 k 个提示与第 j 个图标的角度代价。
        # 之前这里是全排列暴力枚举，随着候选数上来会组合爆炸；
        # 线性分配保留同样的目标函数，但把复杂度降到工程可用的水平。
        cost = np.empty((m, n), dtype=np.float64)
        for k in range(m):
            for j in range(n):
                cost[k, j] = angle_dist(shifted_targets[k], float(icons[j]["pca_ang"]))
        row_ind, col_ind = linear_sum_assignment(cost)
        order = np.full(m, -1, dtype=np.int32)
        order[row_ind] = col_ind
        if np.any(order < 0):
            continue
        total = float(cost[row_ind, col_ind].sum())
        if total < best_total:
            best_total = total
            best_perm = order.tolist()
            best_delta = delta
                
    if best_perm is None:
        raise RuntimeError("no assignment")
        
    centers: list[tuple[float, float]] = []
    scores: list[float] = []
    picked_idx: list[int] = []
    modes: list[str] = []
    
    shifted_targets = [(t + best_delta) % 180 for t in target_axes]
    
    for k in range(m):
        j = best_perm[k]
        ic = icons[j]
        picked_idx.append(j)
        c = ic["center"]
        centers.append((c[0], c[1]))
        
        diff = angle_dist(shifted_targets[k], ic["pca_ang"])
        fake_score = max(0.0, 1.0 - (diff / 45.0))
        scores.append(fake_score)
        
        modes.append(f"pca_axis_d{best_delta}")
        
    return centers, scores, picked_idx, modes

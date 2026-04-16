import argparse
import io
import os
import random
import sys
import time

from geetest_click_bigimage.browser import (
    captcha_hud_update,
    ensure_captcha_hud,
    inject_cv_preview_for_slider,
    remove_captcha_hud,
)
from playwright.sync_api import sync_playwright

from openclaw_core.skill_logger import SkillLogger
from openclaw_core.utils import get_skill_reporter


def _configure_stdio_utf8() -> None:
    enc = getattr(sys.stdout, "encoding", None) or ""
    if enc.lower() == "utf-8":
        return
    if hasattr(sys.stdout, "buffer"):
        sys.stdout = io.TextIOWrapper(
            sys.stdout.buffer, encoding="utf-8", errors="replace", line_buffering=True
        )
    if hasattr(sys.stderr, "buffer"):
        sys.stderr = io.TextIOWrapper(
            sys.stderr.buffer, encoding="utf-8", errors="replace", line_buffering=True
        )


_configure_stdio_utf8()


def ease_out_cubic(t: float) -> float:
    u = 1.0 - t
    return 1.0 - u * u * u


def gap_x_from_bgr(
    page,
    selector: str,
    bgr,
    prog=None,
    logger: SkillLogger | None = None,
    *,
    page_hud: bool = False,
) -> int | None:
    import cv2
    import os
    import tempfile

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blurred, 50, 150)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    h, w = gray.shape
    min_area = max(80, int(w * h * 0.005))
    max_area = int(w * h * 0.45)
    candidates = []
    for cnt in contours:
        x, y, cw, ch = cv2.boundingRect(cnt)
        area = cw * ch
        if area < min_area or area > max_area:
            continue
        if ch < max(8, int(h * 0.08)) or cw < max(8, int(w * 0.02)):
            continue
        candidates.append((x, area, y, cw, ch))
    if not candidates:
        return None
    candidates.sort(key=lambda t: t[0])
    
    best_x = candidates[0][0]
    if logger:
        logger.info(
            "contour gap candidate selected",
            stage="cv_extract",
            action="scan_contours",
            count=len(candidates),
            gap_x=int(best_x),
        )
    
    if prog:
        preview = bgr.copy()
        for x, a, y, cw, ch in candidates:
            color = (0, 255, 0) if x == best_x else (0, 0, 255)
            thick = 2 if x == best_x else 1
            cv2.rectangle(preview, (x, y), (x + cw, y + ch), color, thick)
        fd, tmp_path = tempfile.mkstemp(suffix="_gap.png")
        os.close(fd)
        cv2.imwrite(tmp_path, preview)
        prog.preview_image(tmp_path)
        prog.update(45, "分析缺口轮廓", detail=f"轮廓筛选后锁定缺口 X={best_x}", phase="analyzing")
        try:
            inject_cv_preview_for_slider(
                page,
                selector,
                preview,
                f"轮廓 gap_x={best_x}",
                use_hud=page_hud,
            )
            page.wait_for_timeout(450 if page_hud else 1000)
        except Exception:
            pass
        
    return int(best_x)


def compute_slide_distance_ratio(track_box: dict, slider_box: dict, ratio: float) -> float:
    max_dx = track_box["width"] - slider_box["width"]
    return max(1.0, max_dx * ratio)


def get_element_image_bgr(page, selector: str, keep_alpha: bool = False):
    import base64
    import cv2
    import numpy as np
    el = page.query_selector(selector)
    if not el:
        return None
        
    tag_name = el.evaluate("el => el.tagName").lower()
    if tag_name == "canvas":
        data_url = el.evaluate("el => el.toDataURL('image/png')")
        if data_url and "," in data_url:
            _, encoded = data_url.split(",", 1)
            arr = np.frombuffer(base64.b64decode(encoded), dtype=np.uint8)
            flags = cv2.IMREAD_UNCHANGED if keep_alpha else cv2.IMREAD_COLOR
            return cv2.imdecode(arr, flags)
            
    png = el.screenshot(type="png", omit_background=keep_alpha)
    arr = np.frombuffer(png, dtype=np.uint8)
    flags = cv2.IMREAD_UNCHANGED if keep_alpha else cv2.IMREAD_COLOR
    return cv2.imdecode(arr, flags)

def compute_slide_distance_opencv(
    page,
    captcha_selector: str,
    piece_selector: str | None,
    piece_offset_x: float,
    track_box: dict,
    slider_box: dict,
    prog=None,
    logger: SkillLogger | None = None,
    *,
    page_hud: bool = False,
) -> float | None:
    import cv2
    import os
    import tempfile
    import numpy as np

    bgr = get_element_image_bgr(page, captcha_selector, keep_alpha=False)
    if bgr is None:
        return None
        
    gap_x = None
    if piece_selector:
        piece_bgr = get_element_image_bgr(page, piece_selector, keep_alpha=True)
        if piece_bgr is not None:
            cropped_piece = piece_bgr
            piece_x_start = 0
            
            if piece_bgr.shape[2] == 4:
                alpha = piece_bgr[:, :, 3]
                coords = cv2.findNonZero(alpha)
                if coords is not None:
                    x, y, w, h = cv2.boundingRect(coords)
                    cropped_piece = piece_bgr[y:y+h, x:x+w, :3]  # 仅保留 BGR
                    piece_x_start = x
            elif piece_bgr.shape[2] == 3:
                cropped_piece = piece_bgr
                
            bg_gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            piece_gray = cv2.cvtColor(cropped_piece, cv2.COLOR_BGR2GRAY)
            
            bg_edges = cv2.Canny(bg_gray, 100, 200)
            piece_edges = cv2.Canny(piece_gray, 100, 200)
            
            res = cv2.matchTemplate(bg_edges, piece_edges, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            
            if max_val > 0.15:
                gap_x = max_loc[0] - piece_x_start
                if logger:
                    logger.info(
                        "template match located gap",
                        stage="cv_extract",
                        action="match_template",
                        score=float(max_val),
                        gap_x=float(gap_x),
                    )
                if prog:
                    preview = bgr.copy()
                    ph, pw = cropped_piece.shape[:2]
                    cv2.rectangle(preview, max_loc, (max_loc[0] + pw, max_loc[1] + ph), (0, 255, 0), 2)
                    fd, tmp_path = tempfile.mkstemp(suffix="_match.png")
                    os.close(fd)
                    cv2.imwrite(tmp_path, preview)
                    prog.preview_image(tmp_path)
                    prog.update(
                        45,
                        "模板匹配定位缺口",
                        detail=f"匹配度 {max_val:.2f}，估算缺口 X={gap_x}",
                        phase="analyzing",
                    )
                    try:
                        inject_cv_preview_for_slider(
                            page,
                            captcha_selector,
                            preview,
                            f"模板 match={max_val:.2f} gap={gap_x}",
                            use_hud=page_hud,
                        )
                        page.wait_for_timeout(450 if page_hud else 1000)
                    except Exception:
                        pass
            elif logger:
                logger.warn(
                    "template match confidence too low, falling back to contour scan",
                    stage="cv_extract",
                    action="match_template",
                    score=float(max_val),
                    status="fallback_contours",
                )

    if gap_x is None:
        if logger and piece_selector:
            logger.info(
                "using contour fallback for gap estimation",
                stage="cv_extract",
                action="scan_contours",
            )
        gap_x = gap_x_from_bgr(
            page, captcha_selector, bgr, prog=prog, logger=logger, page_hud=page_hud
        )
        
    if gap_x is None:
        return None
        
    max_dx = track_box["width"] - slider_box["width"]
    raw = float(gap_x) - piece_offset_x
    return max(1.0, min(max_dx, raw))


def human_drag(
    page,
    start_x: float,
    start_y: float,
    total_dx: float,
    steps: int,
    prog=None,
    *,
    page_hud: bool = False,
) -> None:
    page.mouse.move(start_x + random.uniform(-1.0, 1.0), start_y + random.uniform(-1.0, 1.0))
    page.wait_for_timeout(random.randint(80, 220))
    page.mouse.down()
    page.wait_for_timeout(random.randint(50, 140))
    
    overshoot = random.uniform(8.0, 20.0)
    target_dx = total_dx + overshoot
    phase1_steps = max(1, int(steps * 0.75))
    
    if prog:
        prog.update(55, "拟人拖动 [阶段 1: 加速滑过头]", detail=f"超速滑行，预期过冲: +{overshoot:.1f}px", phase="executing")
    if page_hud:
        captcha_hud_update(
            page,
            title="拖动 阶段1 过冲",
            detail=f"+{overshoot:.1f}px",
            phase="executing",
        )
        
    for i in range(1, phase1_steps + 1):
        t = i / phase1_steps
        eased = ease_out_cubic(t)
        x = start_x + target_dx * eased + random.uniform(-3.5, 3.5)
        y = start_y + random.uniform(-3.0, 3.0)
        page.mouse.move(x, y)
        edge = min(t, 1.0 - t) * 2.0
        base_ms = int(25 + 90 * (1.0 - edge * 0.65))
        page.wait_for_timeout(random.randint(base_ms, base_ms + random.randint(20, 60)))
        
    if prog:
        prog.update(70, "拟人拖动 [阶段 2: 停顿与反向修正]", detail="人类反射弧停顿，缓慢回退至绝对缺口坐标...", phase="executing")
    if page_hud:
        captcha_hud_update(
            page,
            title="拖动 阶段2 回拉",
            detail="停顿后回拉至缺口",
            phase="executing",
        )
        
    page.wait_for_timeout(random.randint(120, 250))
    
    phase2_steps = steps - phase1_steps
    current_x = start_x + target_dx
    for i in range(1, phase2_steps + 1):
        t = i / phase2_steps
        x = current_x - overshoot * t + random.uniform(-1.5, 1.5)
        y = start_y + random.uniform(-2.0, 2.0)
        page.mouse.move(x, y)
        page.wait_for_timeout(random.randint(40, 90))

    if prog:
        prog.update(80, "拟人拖动完成", detail="平稳松开鼠标", phase="executing")
    if page_hud:
        captcha_hud_update(page, title="释放鼠标", detail="mouse up", phase="executing")
        
    page.wait_for_timeout(random.randint(60, 150))
    page.mouse.up()


def check_success(page, url_sub: str | None, selector: str | None, wait_ms: int) -> bool:
    deadline = time.monotonic() + wait_ms / 1000.0
    while time.monotonic() < deadline:
        if url_sub and url_sub in page.url:
            return True
        if selector and page.query_selector(selector) is not None:
            return True
        page.wait_for_timeout(200)
    return False


def run_attempt(
    page,
    args,
    logger: SkillLogger,
    attempt: int,
    prog=None,
) -> bool:
    use_page_hud = prog is not None and not getattr(args, "no_page_hud", False)
    logger.info(
        "starting slider attempt",
        stage="attempt_start",
        action="prepare_drag",
        attempt=attempt,
        mode=args.mode,
    )
    if args.activate_selector:
        page.wait_for_selector(args.activate_selector, timeout=args.captcha_timeout)
        page.click(args.activate_selector, timeout=args.captcha_timeout)
        page.wait_for_timeout(args.activate_wait_ms)
    page.wait_for_selector(args.track_selector, timeout=args.captcha_timeout)
    page.wait_for_selector(args.slider_selector, timeout=args.captcha_timeout)
    track = page.query_selector(args.track_selector)
    slider = page.query_selector(args.slider_selector)
    if track is None or slider is None:
        logger.error("track or slider not found")
        return False
    track_box = track.bounding_box()
    slider_box = slider.bounding_box()
    if not track_box or not slider_box:
        logger.error("bounding_box unavailable")
        return False
    anchor_sel = args.captcha_selector or args.track_selector
    if use_page_hud:
        ensure_captcha_hud(page, anchor_sel, title="slider-captcha")
        captcha_hud_update(
            page,
            badge="slider-captcha",
            title=f"尝试 {attempt}",
            detail=args.mode,
            phase="thinking",
        )
    start_x = slider_box["x"] + slider_box["width"] / 2
    start_y = slider_box["y"] + slider_box["height"] / 2
    if args.mode == "ratio":
        total_dx = compute_slide_distance_ratio(track_box, slider_box, args.slide_ratio)
        logger.info(
            "using ratio-based slide distance",
            stage="plan_ready",
            action="estimate_gap",
            attempt=attempt,
            ratio=float(args.slide_ratio),
            drag_dx=float(total_dx),
        )
    else:
        if not args.captcha_selector:
            logger.error("opencv mode requires --captcha-selector")
            if use_page_hud:
                remove_captcha_hud(page)
            return False
        total_dx = compute_slide_distance_opencv(
            page,
            args.captcha_selector,
            args.piece_selector,
            args.piece_offset_x,
            track_box,
            slider_box,
            prog=prog,
            logger=logger,
            page_hud=use_page_hud,
        )
        if total_dx is None:
            logger.error("opencv: could not estimate gap")
            if use_page_hud:
                remove_captcha_hud(page)
            return False
    logger.info(
        "drag plan ready",
        stage="plan_ready",
        action="prepare_drag",
        attempt=attempt,
        drag_dx=float(total_dx),
    )
    if prog:
        prog.update(50, "生成拖动计划", detail=f"预计滑动距离 {total_dx:.1f}px，准备执行过冲修正轨迹", phase="executing")
    if use_page_hud:
        captcha_hud_update(
            page,
            title="拖动计划就绪",
            detail=f"dx={total_dx:.1f}px",
            phase="executing",
        )
    human_drag(
        page, start_x, start_y, total_dx, args.steps, prog=prog, page_hud=use_page_hud
    )
    if prog:
        prog.update(85, "等待验证结果", detail="轮询页面成功信号与状态变化", phase="analyzing")
    if use_page_hud:
        captcha_hud_update(
            page,
            title="校验中",
            detail=f"wait≤{args.success_wait_ms}ms",
            phase="analyzing",
        )
    ok = check_success(page, args.success_url_contains, args.success_selector, args.success_wait_ms)
    if not ok and args.debug_dir:
        os.makedirs(args.debug_dir, exist_ok=True)
        path = os.path.join(args.debug_dir, f"fail_page_{attempt}.png")
        page.screenshot(path=path)
        logger.info("saved failure screenshot", stage="verify_fail", action="save_debug_artifact", attempt=attempt, path=path)
    if ok:
        logger.info("slider attempt succeeded", stage="verify_success", action="check_success", attempt=attempt)
    else:
        logger.warn("slider attempt did not pass verification", stage="verify_fail", action="check_success", attempt=attempt)
    if use_page_hud:
        remove_captcha_hud(page)
    return ok


def run_slider_attempts_on_page(page, args, logger: SkillLogger, prog=None) -> bool:
    if args.debug_dir and args.mode == "opencv" and args.captcha_selector:
        cap = page.query_selector(args.captcha_selector)
        if cap is not None:
            pth = os.path.join(args.debug_dir, "captcha_before.png")
            cap.screenshot(path=pth)
    for a in range(1, args.attempts + 1):
        if run_attempt(page, args, logger, a, prog=prog):
            return True
        if a < args.attempts:
            logger.warn(
                "reloading page for next slider attempt",
                stage="attempt_retry",
                action="reload",
                attempt=a,
                count=args.attempts,
            )
            page.wait_for_timeout(600)
            page.reload(wait_until="domcontentloaded", timeout=args.timeout)
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Slider captcha: Playwright drag with optional OpenCV gap estimate")
    parser.add_argument("--url", required=True)
    parser.add_argument("--activate-selector", help="Click before slider appears (e.g. Geetest radar)")
    parser.add_argument("--activate-wait-ms", type=int, default=1200, help="Wait after activate click")
    parser.add_argument("--slider-selector", required=True)
    parser.add_argument("--track-selector", required=True)
    parser.add_argument("--captcha-selector", help="Required when --mode opencv (background canvas/image)")
    parser.add_argument("--piece-selector", help="Optional moving piece image/canvas for OpenCV template matching")
    parser.add_argument("--mode", choices=("ratio", "opencv"), default="ratio")
    parser.add_argument("--slide-ratio", type=float, default=0.75)
    parser.add_argument("--piece-offset-x", type=float, default=0.0)
    parser.add_argument("--steps", type=int, default=28)
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--state", help="Playwright storage_state JSON path")
    parser.add_argument("--headless", type=lambda x: str(x).lower() in ("1", "true", "yes"), default=False)
    parser.add_argument("--timeout", type=int, default=30000, help="navigation timeout ms")
    parser.add_argument("--captcha-timeout", type=int, default=20000, help="wait for slider/track ms")
    parser.add_argument("--success-url-contains")
    parser.add_argument("--success-selector")
    parser.add_argument("--success-wait-ms", type=int, default=8000)
    parser.add_argument("--debug-dir", help="screenshots + video subdir when set")
    parser.add_argument("--no-window", action="store_true", help="Do not show OpenClaw progress / dashboard hooks")
    parser.add_argument(
        "--no-page-hud",
        action="store_true",
        help="Do not inject minimal page HUD (when progress reporter is on)",
    )
    args = parser.parse_args()
    prog = (
        get_skill_reporter("slider-captcha-solver", "Slider captcha", domain="captcha", no_window=args.no_window)
        if get_skill_reporter
        else None
    )
    logger = SkillLogger("slider-captcha-solver", trace_id=getattr(prog, "trace_id", None))

    if not args.success_url_contains and not args.success_selector:
        logger.error("provide --success-url-contains and/or --success-selector")
        sys.exit(2)
    if args.mode == "opencv" and not args.captcha_selector:
        logger.error("--mode opencv requires --captcha-selector")
        sys.exit(2)
    if args.mode == "opencv":
        try:
            import cv2  # noqa: F401
            import numpy  # noqa: F401
        except ImportError:
            logger.error("opencv mode: pip install opencv-python-headless numpy")
            sys.exit(2)

    ctx_kwargs: dict = {
        "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "viewport": {"width": 1920, "height": 1080},
    }
    if args.state and os.path.isfile(args.state):
        ctx_kwargs["storage_state"] = args.state
    video_dir = None
    if args.debug_dir:
        os.makedirs(args.debug_dir, exist_ok=True)
        video_dir = os.path.join(args.debug_dir, "videos")
        os.makedirs(video_dir, exist_ok=True)
        ctx_kwargs["record_video_dir"] = video_dir

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=args.headless)
        context = browser.new_context(**ctx_kwargs)
        page = context.new_page()
        page.set_default_timeout(args.timeout)
        page.goto(args.url, wait_until="domcontentloaded", timeout=args.timeout)
        if prog:
            prog.update(25, "页面已加载", detail="开始检测滑块轨道与验证码区域", phase="thinking")
        logger.info("opened target page", stage="page_ready", action="goto", url=args.url)

        if args.debug_dir and args.mode == "opencv":
            cap = page.query_selector(args.captcha_selector)
            if cap is not None:
                pth = os.path.join(args.debug_dir, "captcha_before.png")
                cap.screenshot(path=pth)

        success = False
        for a in range(1, args.attempts + 1):
            if prog:
                pct = 30 + int(60 * (a - 1) / max(1, args.attempts))
                prog.update(pct, f"执行第 {a}/{args.attempts} 次滑动尝试", detail="准备定位缺口并规划拖动轨迹", phase="executing")
            if run_attempt(page, args, logger, a, prog=prog):
                success = True
                break
            if a < args.attempts:
                page.wait_for_timeout(600)
                page.reload(wait_until="domcontentloaded", timeout=args.timeout)

        context.close()
        browser.close()

    if success:
        logger.info("slider captcha completed", stage="done", action="exit", status="success")
        if prog:
            prog.update(100, "验证成功", detail="滑块校验已通过", phase="done")
            prog.close()
        sys.exit(0)
    logger.warn("slider captcha completed", stage="done", action="exit", status="failed")
    if prog:
        prog.update(100, "验证失败", detail="已耗尽当前尝试次数", phase="done")
        prog.close()
    sys.exit(1)


if __name__ == "__main__":
    main()

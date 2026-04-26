import argparse
import sys

import geetest_click_bigimage.stdio  # noqa: F401
from openclaw_core.skill_logger import SkillLogger
from geetest_click_bigimage.browser import apply_page_stealth, bring_page_to_front
from geetest_click_bigimage.run_once import run_once
from playwright.sync_api import sync_playwright

try:
    from openclaw_core.utils import get_skill_reporter
except ImportError:
    get_skill_reporter = None


def _normalize_headless_argv(args: list[str]) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(args):
        if args[i] == "--headless" and i + 1 < len(args):
            v = args[i + 1].lower()
            if v in ("false", "0", "no"):
                out.append("--no-headless")
                i += 2
                continue
            if v in ("true", "1", "yes", "on"):
                out.append("--headless")
                i += 2
                continue
        out.append(args[i])
        i += 1
    return out


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Geetest 大图顺序点击 demo：提示条 Otsu+轮廓方向(dir8)；大图 InSPyReNet 抠图与连通域，PCA 主轴角；"
        "匹配为提示角与图标角的线性分配最小角差（含 0/90° 全局偏置）。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="若在 openclaw/workspace 目录下运行，脚本路径应为 "
        "skills\\slider-captcha-solver\\scripts\\geetest_click_bigimage_test.py，"
        "不要写成 workspace\\skills\\...（会多一层 workspace）。逻辑已拆至 scripts\\geetest_click_bigimage\\ 包内。",
    )
    parser.add_argument(
        "--url",
        default="https://demos.geetest.com/click-popup-en.html",
    )
    parser.add_argument("--activate-selector", default=".geetest_radar_tip")
    parser.add_argument("--activate-wait-ms", type=int, default=2500)
    parser.add_argument("--tip-selector", default=".geetest_tip_img")
    parser.add_argument(
        "--big-item-selector",
        default=".geetest_big_item",
        help="截图与点击坐标须同一层；默认 .geetest_big_item。多 Canvas/点击落在透明层上不准时可试 .geetest_item_wrap",
    )
    parser.add_argument("--loading-selector", default=".geetest_item_loading")
    parser.add_argument("--commit-selector", default=".geetest_commit")
    parser.add_argument(
        "--success-selector",
        default='.geetest_success_radar_tip, .geetest_success, [aria-label="Verification Success"]',
        help="逗号分隔；含极验新版雷达区 aria-label=Verification Success（geetest_radar_btn 等）",
    )
    parser.add_argument("--success-url-contains", default="")
    parser.add_argument("--success-wait-ms", type=int, default=12000)
    parser.add_argument(
        "--failure-text-substrings",
        default="Please try again,Try again,请重试,请再试一次",
        help="逗号分隔；在验证阶段若 .geetest_window 内可见则立即判失败（短时提示）",
    )
    parser.add_argument(
        "--verify-text-scope-selector",
        default=".geetest_window",
        help="检测失败/提示文案时先限定在此容器内，找不到则用 body",
    )
    parser.add_argument(
        "--verify-poll-ms",
        type=int,
        default=80,
        help="点击确认后轮询间隔（毫秒），默认 80 便于捕捉极验短时文案",
    )
    parser.add_argument("--captcha-timeout", type=int, default=25000)
    parser.add_argument("--attempts", type=int, default=2, help="总尝试预算；兼容旧参数，限制 run_once 总调用次数")
    parser.add_argument("--in-page-retries", type=int, default=None, help="同页重试上限；默认继承 attempts-1")
    parser.add_argument("--page-reloads", type=int, default=None, help="整页 reload 上限；默认继承 attempts-1")
    parser.add_argument(
        "--headless",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="默认无头。有头可传 --no-headless，或与 slider_solver 相同传 --headless false（脚本会归一成 --no-headless）",
    )
    parser.add_argument("--timeout", type=int, default=60000)
    parser.add_argument("--jitter-px", type=float, default=6.0)
    parser.add_argument("--click-delay-min-ms", type=int, default=500)
    parser.add_argument("--click-delay-max-ms", type=int, default=1200)
    parser.add_argument("--debug-dir", default="")
    parser.add_argument(
        "--tip-vector-mode",
        choices=("hull_diameter", "hull_far", "pca"),
        default="hull_diameter",
        help="提示条箭头方向：hull_diameter=凸包直径(默认)；hull_far=质心到凸包最远点；pca=SVD 主轴",
    )
    parser.add_argument(
        "--sample-base-dir",
        default="",
        help="训练样本根目录；与 --sample-policy 联用时落盘到 raw/（可用 --sample-no-raw-subdir 关闭）",
    )
    parser.add_argument(
        "--sample-policy",
        choices=("off", "fail-only", "fail-and-success-pct"),
        default="off",
        help="off=不写样本；fail-only=仅失败落盘；fail-and-success-pct=失败全留、成功按比例保留",
    )
    parser.add_argument(
        "--sample-success-keep-fraction",
        type=float,
        default=0.1,
        metavar="P",
        help="sample-policy=fail-and-success-pct 时成功的保留概率（0~1，默认 0.1）",
    )
    parser.add_argument(
        "--sample-no-raw-subdir",
        action="store_true",
        help="样本直接写入 sample-base-dir，不创建 raw 子目录",
    )
    parser.add_argument(
        "--sample-jsonl",
        action="store_true",
        help="在样本目录追加 samples.jsonl（每行一条，与保留的 json 同步）",
    )
    parser.add_argument(
        "--visual",
        action="store_true",
        help="有头浏览器 + 大图 SVG 叠加（序号、折线）与右侧逐步摘要；CV 中间帧默认在视口右侧 sidecar 预览",
    )
    parser.add_argument("--visual-pause-ms", type=int, default=2200, help="叠加显示后、首次点击前等待（毫秒）")
    parser.add_argument(
        "--visual-between-ms",
        type=int,
        default=350,
        help="可视化模式下每次点击前鼠标移动后的短暂停顿（毫秒）",
    )
    parser.add_argument(
        "--visual-mouse-smooth",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="可视化模式下鼠标分多步移到目标（默认开启）",
    )
    parser.add_argument(
        "--slow-mo",
        type=int,
        default=0,
        help="Playwright slow_mo（毫秒），可视化时未指定则默认 40",
    )
    parser.add_argument(
        "--debug-imshow",
        action="store_true",
        help="写出 *_icons.png / *_tip_arrows.png 后 cv2.imshow 暂停（需 opencv 非 headless 或带 GUI）",
    )
    parser.add_argument(
        "--print-alignment",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="打印每步匹配：score、tip/icon 的 dir8、mode（如 pca_axis_d0 / pca_axis_d90）（默认开）",
    )
    parser.add_argument(
        "--verbose-match",
        action="store_true",
        help="额外打印每枚候选图标的 dir_conf、vec 等；可与 --no-print-alignment 单独用",
    )
    parser.add_argument(
        "--human-mouse",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="贝塞尔曲线移动 + 按下/抬起间隔，减轻瞬移感（默认开）",
    )
    parser.add_argument(
        "--stealth",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="navigator.webdriver 抹除 + 可选 playwright-stealth（pip install playwright-stealth）",
    )
    parser.add_argument(
        "--icon-pool-max",
        type=int,
        default=16,
        metavar="K",
        help="候选池最大保留图标数（默认 16）",
    )
    parser.add_argument(
        "--seg-device",
        choices=("auto", "cpu", "cuda", "mps"),
        default="auto",
        help="大图前景分割设备；auto 会优先 CUDA，再退回 MPS/CPU",
    )
    parser.add_argument(
        "--no-window",
        action="store_true",
        help="Do not show OpenClaw progress / dashboard hooks",
    )
    args = parser.parse_args(_normalize_headless_argv(sys.argv[1:]))

    if args.sample_policy != "off" and not (args.sample_base_dir or "").strip():
        parser.error("--sample-base-dir is required when --sample-policy is not off")
    if args.sample_policy == "fail-and-success-pct":
        f = args.sample_success_keep_fraction
        if f < 0.0 or f > 1.0:
            parser.error("--sample-success-keep-fraction must be between 0 and 1")
    if args.attempts < 1:
        parser.error("--attempts must be at least 1")
    if args.in_page_retries is None:
        args.in_page_retries = max(args.attempts - 1, 0)
    if args.page_reloads is None:
        args.page_reloads = max(args.attempts - 1, 0)
    if args.in_page_retries < 0 or args.page_reloads < 0:
        parser.error("--in-page-retries and --page-reloads must be >= 0")

    if args.visual:
        args.headless = False
        if args.slow_mo == 0:
            args.slow_mo = 40

    no_window = args.no_window or args.visual
    prog = (
        get_skill_reporter("geetest-click-bigimage", "Geetest Icon Click", domain="captcha", no_window=no_window)
        if get_skill_reporter
        else None
    )
    logger = SkillLogger("geetest-click-bigimage", trace_id=getattr(prog, "trace_id", None))
    logger.info(
        "starting geetest click solver",
        stage="startup",
        action="parse_args",
        visual=bool(args.visual),
        attempts=args.attempts,
        in_page_retries=args.in_page_retries,
        page_reloads=args.page_reloads,
    )

    try:
        import cv2  # noqa: F401
    except ImportError:
        logger.error(
            "opencv dependencies missing",
            stage="startup",
            action="import_cv2",
            status="missing_dependency",
        )
        if prog:
            prog.close()
        sys.exit(2)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=args.headless,
            slow_mo=args.slow_mo,
            args=["--disable-blink-features=AutomationControlled"],
        )
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
        )
        page = ctx.new_page()
        page.set_default_timeout(args.timeout)
        if args.stealth:
            apply_page_stealth(page)

        if prog:
            prog.update(10, "准备浏览器会话", detail=args.url, phase="thinking")

        logger.info(
            "opening target page",
            stage="page_ready",
            action="goto",
            url=args.url,
        )
        page.goto(args.url, wait_until="domcontentloaded", timeout=args.timeout)

        if not args.headless:
            bring_page_to_front(page, ctx)

        ok = False
        last_status = ""
        reloads_used = 0
        in_page_retries_used = 0
        for a in range(1, args.attempts + 1):
            if prog:
                pct = 20 + int(70 * (a - 1) / max(1, args.attempts))
                prog.update(pct, f"执行第 {a}/{args.attempts} 次尝试", detail="准备进入识别与点击流程", phase="executing")

            logger.info(
                "starting attempt",
                stage="attempt_start",
                action="run_once",
                attempt=a,
                count=args.attempts,
            )
            result = run_once(page, args, logger=logger, prog=prog)
            last_status = result.status
            if result.ok:
                ok = True
                break
            if a >= args.attempts:
                break
            if result.retry_scope == "in_page" and in_page_retries_used < args.in_page_retries:
                in_page_retries_used += 1
                logger.warn(
                    "attempt finished without success",
                    stage="attempt_retry",
                    action="retry_same_page",
                    attempt=a,
                    count=args.attempts,
                    status=result.status,
                    retry_scope=result.retry_scope,
                    in_page_retries_used=in_page_retries_used,
                    in_page_retries=args.in_page_retries,
                )
                page.wait_for_timeout(600)
                continue
            if reloads_used < args.page_reloads:
                reloads_used += 1
                in_page_retries_used = 0
                logger.warn(
                    "attempt finished without success",
                    stage="attempt_retry",
                    action="reload",
                    attempt=a,
                    count=args.attempts,
                    status=result.status,
                    retry_scope=result.retry_scope,
                    reloads_used=reloads_used,
                    page_reloads=args.page_reloads,
                )
                page.wait_for_timeout(800)
                page.reload(wait_until="domcontentloaded", timeout=args.timeout)
                continue
            logger.warn(
                "attempt finished without retry budget",
                stage="attempt_stop",
                action="stop",
                attempt=a,
                count=args.attempts,
                status=result.status,
                retry_scope=result.retry_scope,
            )
            break

        ctx.close()
        browser.close()

    if prog:
        if ok:
            prog.update(100, "验证成功", phase="done")
        else:
            detail = f"已耗尽当前尝试次数，最后状态: {last_status}" if last_status else "已耗尽当前尝试次数"
            prog.update(100, "验证失败", detail=detail, phase="done")
        prog.close()

    if ok:
        logger.info("geetest click solver completed", stage="done", action="exit", status="success")
    else:
        logger.warn("geetest click solver completed", stage="done", action="exit", status="failed")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from openclaw_core.skill_logger import SkillLogger

from .browser import (
    clear_visual_overlays,
    inject_click_plan_overlay,
    mouse_bezier_move_to,
    sidebar_create,
    sidebar_update,
)
from .cv import bgr_from_png_bytes
from .pipeline import CVPipelineFail, run_cv_pipeline

SCHEMA_VERSION = 1
SAMPLE_SUFFIXES = ("_big.png", "_tip.png", "_tip_arrows.png", "_icons.png")
DIR8_SYMBOLS = ["→", "↘", "↓", "↙", "←", "↖", "↑", "↗"]
SUCCESS_STREAK_POLLS = 3
CHALLENGE_HASH_POLL_MS = 700
PANEL_POLL_MS = 120
LOADING_WAIT_CAP_MS = 3500
POST_READY_SETTLE_MS = 180


@dataclass(frozen=True)
class RunOnceResult:
    ok: bool
    status: str
    retry_scope: str


def _sample_dir_for_args(args: argparse.Namespace) -> str:
    base = getattr(args, "sample_base_dir", "") or ""
    if getattr(args, "sample_no_raw_subdir", False):
        return base
    return os.path.join(base, "raw")


def _plan_step_lines(
    arrow_dirs: list[int],
    match_icon_idx,
    match_scores,
    match_modes,
    icons: list[dict],
) -> list[str]:
    lines = []
    for i in range(len(arrow_dirs)):
        td = int(arrow_dirs[i])
        ii = int(match_icon_idx[i])
        sc = float(match_scores[i])
        md = str(match_modes[i])
        pca_ang = float(icons[ii].get("pca_ang", 0.0))
        aniso = float(icons[ii].get("aniso", 1.0))
        lines.append(
            f"{i + 1} tip{DIR8_SYMBOLS[td % 8]}→#{ii} {pca_ang:.0f}deg a{aniso:.2f} s{sc:.2f} {md}"
        )
    return lines


def _icons_summary(icons: list[dict]) -> list[dict]:
    return [
        {
            "center": [round(float(ic["center"][0]), 3), round(float(ic["center"][1]), 3)],
            "pca_ang": round(float(ic.get("pca_ang", 0.0)), 3),
            "aniso": round(float(ic.get("aniso", 1.0)), 4),
        }
        for ic in icons
    ]


def _rename_sample_group(sample_dir: str, old_stem: str, new_stem: str) -> None:
    for suf in SAMPLE_SUFFIXES:
        old_p = os.path.join(sample_dir, old_stem + suf)
        new_p = os.path.join(sample_dir, new_stem + suf)
        if os.path.isfile(old_p):
            os.rename(old_p, new_p)


def _discard_sample_work(sample_dir: str, stem_work: str) -> None:
    for suf in SAMPLE_SUFFIXES:
        p = os.path.join(sample_dir, stem_work + suf)
        if os.path.isfile(p):
            os.remove(p)


def _write_sample_json(sample_dir: str, stem: str, record: dict, args: argparse.Namespace) -> None:
    path = os.path.join(sample_dir, stem + ".json")
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")))
    if getattr(args, "sample_jsonl", False):
        jlp = os.path.join(sample_dir, "samples.jsonl")
        with open(jlp, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")


def _finalize_sample_failure(
    sample_dir: str,
    stem_work: str,
    date_str: str,
    time_str: str,
    hash8: str,
    record: dict,
    args: argparse.Namespace,
) -> None:
    stem_final = f"{date_str}_{time_str}_fail_{hash8}"
    record["sample_id"] = stem_final
    record["success"] = False
    _rename_sample_group(sample_dir, stem_work, stem_final)
    _write_sample_json(sample_dir, stem_final, record, args)


def _finalize_sample_success_verify(
    sample_dir: str,
    stem_work: str,
    date_str: str,
    time_str: str,
    hash8: str,
    record: dict,
    args: argparse.Namespace,
) -> None:
    policy = getattr(args, "sample_policy", "off")
    frac = float(getattr(args, "sample_success_keep_fraction", 0.1))
    frac = max(0.0, min(1.0, frac))

    if policy == "fail-only":
        _discard_sample_work(sample_dir, stem_work)
        return
    if policy == "fail-and-success-pct":
        if random.random() >= frac:
            _discard_sample_work(sample_dir, stem_work)
            return
    stem_final = f"{date_str}_{time_str}_ok_{hash8}"
    record["sample_id"] = stem_final
    record["success"] = True
    _rename_sample_group(sample_dir, stem_work, stem_final)
    _write_sample_json(sample_dir, stem_final, record, args)


def run_once(
    page,
    args: argparse.Namespace,
    logger: SkillLogger | None = None,
    prog=None,
) -> RunOnceResult:
    import cv2
    import tempfile

    logger = logger or SkillLogger("geetest-click-bigimage")

    if prog:
        prog.update(30, "激活验证码面板", detail="等待并展开大图点击区域", phase="thinking")

    def _selector_visible(selector: str) -> bool:
        try:
            loc = page.locator(selector).first
            if loc.count() == 0:
                return False
            return bool(loc.is_visible())
        except Exception:
            return False

    def _element_box(selector: str) -> dict | None:
        try:
            loc = page.locator(selector).first
            if loc.count() == 0 or not loc.is_visible():
                return None
            return loc.bounding_box()
        except Exception:
            return None

    def _element_ready_for_capture(selector: str) -> bool:
        box = _element_box(selector)
        if not box:
            return False
        return float(box.get("width", 0.0)) >= 8 and float(box.get("height", 0.0)) >= 8

    def _loading_visible() -> bool:
        return _selector_visible(args.loading_selector)

    def _wait_for_capture_ready(timeout_ms: int) -> tuple[bool, float]:
        start = time.monotonic()
        deadline = start + max(timeout_ms, PANEL_POLL_MS) / 1000.0
        while time.monotonic() < deadline:
            big_ready = _element_ready_for_capture(args.big_item_selector)
            tip_ready = _element_ready_for_capture(args.tip_selector)
            if big_ready and tip_ready:
                return True, (time.monotonic() - start) * 1000.0
            page.wait_for_timeout(PANEL_POLL_MS)
        big_ready = _element_ready_for_capture(args.big_item_selector)
        tip_ready = _element_ready_for_capture(args.tip_selector)
        return big_ready and tip_ready, (time.monotonic() - start) * 1000.0

    def _wait_for_loading_to_settle(timeout_ms: int) -> tuple[bool, float]:
        start = time.monotonic()
        deadline = start + max(timeout_ms, PANEL_POLL_MS) / 1000.0
        seen_loading = _loading_visible()
        while time.monotonic() < deadline:
            ready = _element_ready_for_capture(args.big_item_selector) and _element_ready_for_capture(args.tip_selector)
            loading_visible = _loading_visible()
            if ready and (not seen_loading or not loading_visible):
                return True, (time.monotonic() - start) * 1000.0
            seen_loading = seen_loading or loading_visible
            page.wait_for_timeout(PANEL_POLL_MS)
        ready = _element_ready_for_capture(args.big_item_selector) and _element_ready_for_capture(args.tip_selector)
        return ready and not _loading_visible(), (time.monotonic() - start) * 1000.0

    def _activate_or_reuse_panel() -> bool:
        start = time.monotonic()
        waited_activate_ms = 0.0
        if _selector_visible(args.big_item_selector):
            logger.info(
                "reusing opened captcha panel",
                stage="captcha_detected",
                action="reuse_panel",
            )
        else:
            logger.info(
                "preparing click captcha attempt",
                stage="captcha_detected",
                action="activate_panel",
            )
            try:
                page.wait_for_selector(args.activate_selector, timeout=args.captcha_timeout)
                page.click(args.activate_selector, timeout=args.captcha_timeout)
                # 不直接 sleep 一个固定值，而是按“是否已经具备截图条件”短轮询。
                # 这样在快站点可以早停，在慢站点也能保留等待窗口。
                ready, waited_activate_ms = _wait_for_capture_ready(args.activate_wait_ms)
                if not ready:
                    page.wait_for_selector(args.big_item_selector, state="visible", timeout=args.captcha_timeout)
            except Exception:
                return False
        loading_cleared, waited_loading_ms = _wait_for_loading_to_settle(LOADING_WAIT_CAP_MS)
        if not loading_cleared:
            logger.info(
                "captcha loading did not fully clear before fallback",
                stage="captcha_detected",
                action="loading_fallback",
                loading_visible=_loading_visible(),
                waited_loading_ms=round(waited_loading_ms, 1),
            )
        page.wait_for_timeout(POST_READY_SETTLE_MS)
        total_ms = (time.monotonic() - start) * 1000.0
        logger.info(
            "captcha panel ready for capture",
            stage="captcha_detected",
            action="panel_ready",
            waited_activate_ms=round(waited_activate_ms, 1),
            waited_loading_ms=round(waited_loading_ms, 1),
            settle_ms=POST_READY_SETTLE_MS,
            total_ready_ms=round(total_ms, 1),
        )
        return True

    if not _activate_or_reuse_panel():
        logger.error(
            "captcha panel activation failed",
            stage="captcha_detected",
            action="activate_panel",
            status="missing_dom",
        )
        return RunOnceResult(False, "missing_dom", "reload")

    tip_el = page.query_selector(args.tip_selector)
    big_el = page.query_selector(args.big_item_selector)
    if tip_el is None or big_el is None:
        logger.error(
            "captcha panel elements missing",
            stage="captcha_detected",
            action="capture_elements",
            status="missing_dom",
        )
        return RunOnceResult(False, "missing_dom", "reload")

    tip_png = tip_el.screenshot(type="png")
    big_png = big_el.screenshot(type="png")
    tip_bgr = bgr_from_png_bytes(tip_png)
    big_bgr = bgr_from_png_bytes(big_png)
    if tip_bgr is None or big_bgr is None:
        logger.error(
            "captcha screenshot decode failed",
            stage="cv_extract",
            action="decode_screenshot",
            status="decode_failed",
        )
        return RunOnceResult(False, "decode_failed", "in_page")
    logger.info(
        "captcha images captured",
        stage="cv_extract",
        action="capture_screenshot",
        selector=args.big_item_selector,
    )

    policy = getattr(args, "sample_policy", "off")
    sample_base = getattr(args, "sample_base_dir", "") or ""
    use_sample = policy != "off" and bool(sample_base)
    icon_pool_max = getattr(args, "icon_pool_max", 16)

    dbg = args.debug_dir
    ts_ms = int(time.time() * 1000)
    pfx: str | None = None
    sample_dir: str | None = None
    stem_work: str | None = None
    date_str: str | None = None
    time_str: str | None = None
    hash8: str | None = None

    if use_sample:
        sample_dir = _sample_dir_for_args(args)
        os.makedirs(sample_dir, exist_ok=True)
        hash8 = hashlib.sha256(tip_png + big_png).hexdigest()[:8]
        now = datetime.now()
        date_str = now.strftime("%Y%m%d")
        time_str = now.strftime("%H%M%S")
        stem_work = f"{date_str}_{time_str}_{hash8}"
        pfx = os.path.join(sample_dir, stem_work)
        cv2.imwrite(f"{pfx}_tip.png", tip_bgr)
        cv2.imwrite(f"{pfx}_big.png", big_bgr)
    elif dbg:
        os.makedirs(dbg, exist_ok=True)
        ts_ms = int(time.time() * 1000)
        pfx = os.path.join(dbg, f"run_{ts_ms}")
        cv2.imwrite(f"{pfx}_tip.png", tip_bgr)
        cv2.imwrite(f"{pfx}_big.png", big_bgr)
    elif prog:
        fd, _tmp = tempfile.mkstemp(suffix="_geetest")
        os.close(fd)
        pfx = _tmp

    ts_ms_utc = int(time.time() * 1000)
    utc_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    challenge_hash = hashlib.sha256(tip_png + big_png).hexdigest()[:12]

    def base_record(
        *,
        failure_stage: str | None,
        arrow_dirs: list[int],
        pool_candidates: int,
        click_centers_big: list[list[float]] | None,
        match_icon_idx: list[int] | None,
        match_modes: list[str] | None,
        match_scores: list[float] | None,
        icons: list[dict] | None,
        tip_vector_mode: str = "hull_diameter",
    ) -> dict:
        r: dict = {
            "schema_version": SCHEMA_VERSION,
            "sample_id": "",
            "ts_ms": ts_ms_utc,
            "utc_iso": utc_iso,
            "success": False,
            "failure_stage": failure_stage,
            "tip_vector_mode": tip_vector_mode,
            "arrow_dirs": arrow_dirs,
            "pool_candidates": pool_candidates,
            "icon_pool_max": icon_pool_max,
            "click_centers_big": click_centers_big,
            "match_icon_idx": match_icon_idx,
            "match_modes": match_modes,
            "match_scores": match_scores,
            "icons_summary": _icons_summary(icons) if icons else [],
            "annotated": False,
            "notes": "",
        }
        return r

    def _visual_cb(img_bgr, step_name: str, is_tip: bool = False):
        if not getattr(args, "visual", False):
            return
        phase = "analyzing" if is_tip else "thinking"
        sidebar_update(
            page,
            title=step_name,
            preview_bgr=img_bgr,
            detail="提示条 CV 分析" if is_tip else "大图 CV 分析",
            log_line=step_name,
            phase=phase,
        )

    def _cleanup_visual() -> None:
        if getattr(args, "visual", False):
            clear_visual_overlays(page)

    def _finish(
        status: str,
        *,
        ok: bool = False,
        retry_scope: str = "reload",
        arrow_dirs: list[int] | None = None,
        pool_candidates: int = 0,
        click_centers_big: list[list[float]] | None = None,
        match_icon_idx: list[int] | None = None,
        match_modes: list[str] | None = None,
        match_scores: list[float] | None = None,
        icons: list[dict] | None = None,
        notes: str = "",
    ) -> RunOnceResult:
        need_rec = (use_sample and sample_dir and stem_work) or (not ok and dbg and pfx)
        if need_rec:
            rec = base_record(
                failure_stage=None if (ok and use_sample) else status,
                arrow_dirs=arrow_dirs or [],
                pool_candidates=pool_candidates,
                click_centers_big=click_centers_big,
                match_icon_idx=match_icon_idx,
                match_modes=match_modes,
                match_scores=match_scores,
                icons=icons,
                tip_vector_mode=tip_vm,
            )
            rec["notes"] = notes
        if use_sample and sample_dir and stem_work and date_str and time_str and hash8:
            if ok:
                _finalize_sample_success_verify(sample_dir, stem_work, date_str, time_str, hash8, rec, args)
            else:
                _finalize_sample_failure(sample_dir, stem_work, date_str, time_str, hash8, rec, args)
        if not ok and dbg and pfx:
            import json as _json
            jp = f"{pfx}.json"
            with open(jp, "w", encoding="utf-8") as f:
                _json.dump(rec, ensure_ascii=False, indent=2, default=str)
            if logger:
                logger.info(
                    "badcase saved",
                    stage="verify_fail",
                    action="save_badcase",
                    status=status,
                    prefix=pfx,
                )
        _cleanup_visual()
        return RunOnceResult(ok=ok, status=status, retry_scope=retry_scope)

    if getattr(args, "visual", False):
        sidebar_create(page)
        sidebar_update(
            page,
            title="CV 流水线",
            detail="tip / big / match",
            phase="thinking",
        )

    tip_vm = getattr(args, "tip_vector_mode", "hull_diameter")
    pr = run_cv_pipeline(
        tip_bgr,
        big_bgr,
        tip_vector_mode=tip_vm,
        debug_prefix=pfx,
        icon_pool_max=icon_pool_max,
        seg_device=getattr(args, "seg_device", "auto"),
        prog=prog,
        visual_cb=_visual_cb,
    )
    if isinstance(pr, CVPipelineFail):
        if pr.stage == "no_arrows":
            logger.error(
                "tip direction extraction failed",
                stage="cv_extract",
                action="extract_tip_direction",
                status="cv_no_arrows",
            )
            return _finish("cv_no_arrows", retry_scope="in_page")
        if pr.stage == "icons_lt_arrows" and pr.tip is not None and pr.big is not None:
            arrow_dirs = pr.tip.arrow_dirs
            icons = pr.big.icons
            logger.error(
                "candidate icons are fewer than requested clicks",
                stage="candidate_match",
                action="build_icon_pool",
                status="insufficient_candidates",
                count=len(icons),
                required=len(arrow_dirs),
            )
            return _finish(
                "insufficient_candidates",
                retry_scope="in_page",
                arrow_dirs=arrow_dirs,
                pool_candidates=len(icons),
                icons=icons,
            )
        logger.error(
            "cv pipeline failed",
            stage="candidate_match",
            action="run_pipeline",
            status=pr.stage,
        )
        return _finish(f"cv_{pr.stage}", retry_scope="reload")

    arrow_dirs = pr.tip.arrow_dirs
    icons = pr.big.icons
    centers = pr.match.centers
    match_scores = pr.match.match_scores
    match_icon_idx = pr.match.match_icon_idx
    match_modes = pr.match.match_modes

    if args.visual:
        sidebar_update(
            page,
            title="CV 分析完成",
            detail=f"提示={len(arrow_dirs)} 图标={len(icons)} 指派={len(centers)}",
            phase="analyzing",
        )
        sidebar_update(page, log_line=f"tip dirs: {[f'{DIR8_SYMBOLS[d%8]}(d{d})' for d in arrow_dirs]}")
        sidebar_update(page, log_line=f"icon pool: {len(icons)} (cap={icon_pool_max})")
        for si, sc in enumerate(match_scores):
            ii = match_icon_idx[si]
            ic = icons[ii]
            sidebar_update(
                page,
                log_line=f"#{si+1} [{sc:.2f}] icon#{ii} pca={ic['pca_ang']:.0f}° a={ic['aniso']:.2f}",
            )

    if prog and pfx:
        icons_img = f"{pfx}_icons.png"
        if os.path.exists(icons_img):
            prog.preview_image(icons_img)
            prog.update(
                50,
                "候选图标分析完成",
                detail=f"识别到 {len(icons)} 个候选图标，并完成方向特征计算",
                phase="analyzing",
            )

    logger.info(
        "cv plan resolved",
        stage="plan_ready",
        action="resolve_click_sequence",
        count=len(centers),
        arrow_dirs=arrow_dirs,
        match_modes=match_modes,
    )
    if pfx and args.debug_imshow:
        for name in ("_tip_arrows.png", "_icons.png"):
            path = f"{pfx}{name}"
            im = cv2.imread(path)
            if im is not None:
                cv2.imshow(name, im)
        cv2.waitKey(0)
        cv2.destroyAllWindows()
    click_centers_big = [[float(x), float(y)] for x, y in centers]
    vm = getattr(args, "verbose_match", False)
    pa = getattr(args, "print_alignment", True)
    if pa or vm:
        if vm:
            for j, ic in enumerate(icons):
                logger.info(
                    "candidate icon profile",
                    stage="candidate_match",
                    action="profile_icon",
                    icon_idx=j,
                    center=[round(float(ic["center"][0]), 1), round(float(ic["center"][1]), 1)],
                    pca_ang=round(float(ic.get("pca_ang", 0.0)), 2),
                    aniso=round(float(ic.get("aniso", 1.0)), 4),
                )
        for si, sc in enumerate(match_scores):
            ii = match_icon_idx[si]
            extra = {
                "stage": "candidate_match",
                "action": "resolve_step",
                "step": si + 1,
                "mode": match_modes[si],
                "score": float(sc),
                "icon_idx": int(ii),
                "tip_dir8": int(arrow_dirs[si]),
                "icon_pca_ang": round(float(icons[ii].get("pca_ang", 0.0)), 2),
                "icon_aniso": round(float(icons[ii].get("aniso", 1.0)), 4),
            }
            if vm:
                extra["center"] = [
                    round(float(icons[ii]["center"][0]), 1),
                    round(float(icons[ii]["center"][1]), 1),
                ]
            logger.info("click step matched", **extra)
    box = big_el.bounding_box()
    if not box:
        logger.error(
            "big captcha bounding box unavailable",
            stage="plan_ready",
            action="resolve_big_canvas",
            status="no_bounding_box",
        )
        return _finish(
            "no_big_bbox",
            retry_scope="reload",
            arrow_dirs=arrow_dirs,
            pool_candidates=len(icons),
            click_centers_big=click_centers_big,
            match_icon_idx=list(match_icon_idx),
            match_modes=list(match_modes),
            match_scores=[float(s) for s in match_scores],
            icons=icons,
        )

    ih, iw = big_bgr.shape[:2]
    step_lines = _plan_step_lines(
        arrow_dirs, match_icon_idx, match_scores, match_modes, icons
    )
    if args.visual:
        sidebar_update(
            page,
            title="点击计划就绪",
            detail=f"{len(centers)} 步",
            phase="analyzing",
        )
        for line in step_lines:
            sidebar_update(page, log_line=line)
        inject_click_plan_overlay(
            page,
            args.big_item_selector,
            centers,
            iw,
            ih,
            step_lines=step_lines,
            active_step=None,
        )
        logger.info(
            "visual execution plan rendered",
            stage="plan_ready",
            action="show_overlay",
            count=len(centers),
        )
        page.wait_for_timeout(min(args.visual_pause_ms, 2200))

    last_mx = box["x"] + box["width"] * random.uniform(0.15, 0.35)
    last_my = box["y"] + box["height"] * random.uniform(0.12, 0.32)

    if prog:
        prog.update(
            75,
            "执行点击计划",
            detail=f"已生成 {len(centers)} 步点击序列，准备切换到真实页面执行",
            phase="executing",
        )
    if args.visual:
        sidebar_update(
            page,
            title="执行点击",
            detail=f"1/{len(centers)} …",
            phase="executing",
        )

    for i, (rx, ry) in enumerate(centers):
        if prog:
            prog.update(
                75 + int(20 * (i + 1) / len(centers)),
                f"执行点击步骤 {i + 1}/{len(centers)}",
                detail=f"目标中心 ({rx:.1f}, {ry:.1f})，已加入微抖动偏移",
                phase="executing",
            )
        if args.visual:
            sidebar_update(
                page,
                title=f"点击 {i + 1}/{len(centers)}",
                detail=step_lines[i] if i < len(step_lines) else "",
                log_line=f"click #{i+1} ({rx:.0f},{ry:.0f})",
                phase="executing",
            )
            inject_click_plan_overlay(
                page,
                args.big_item_selector,
                centers,
                iw,
                ih,
                step_lines=step_lines,
                active_step=i + 1,
            )

        px = box["x"] + rx + random.uniform(-args.jitter_px, args.jitter_px)
        py = box["y"] + ry + random.uniform(-args.jitter_px, args.jitter_px)
        logger.info(
            "executing click step",
            stage="executing",
            action="click_target",
            step=i + 1,
            count=len(centers),
            target=[round(px, 1), round(py, 1)],
        )
        if args.human_mouse:
            if args.visual and args.visual_mouse_smooth:
                mouse_bezier_move_to(page, last_mx, last_my, px, py, steps=random.randint(28, 44))
            else:
                mouse_bezier_move_to(page, last_mx, last_my, px, py, steps=random.randint(32, 46))
            page.wait_for_timeout(random.randint(35, 110))
            page.mouse.down()
            page.wait_for_timeout(random.randint(40, 130))
            page.mouse.up()
        elif args.visual:
            page.mouse.move(px, py, steps=12 if args.visual_mouse_smooth else 1)
            page.wait_for_timeout(args.visual_between_ms)
            page.mouse.click(px, py)
        else:
            page.mouse.click(px, py)
        last_mx, last_my = px, py
        delay = random.randint(args.click_delay_min_ms, args.click_delay_max_ms)
        page.wait_for_timeout(delay)

    def _commit_is_ready() -> bool:
        try:
            return bool(
                page.evaluate(
                    """sel => {
                      const el = document.querySelector(sel);
                      if (!el) return false;
                      const cls = String(el.className || "");
                      return !cls.includes("geetest_disable") && !el.disabled;
                    }""",
                    args.commit_selector,
                )
            )
        except Exception:
            return False

    page.wait_for_timeout(400)
    commit_ready = False
    try:
        page.wait_for_function(
            """sel => {
              const el = document.querySelector(sel);
              if (!el) return false;
              return !String(el.className || '').includes('geetest_disable') && !el.disabled;
            }""",
            arg=args.commit_selector,
            timeout=8000,
        )
        commit_ready = True
    except Exception:
        commit_ready = _commit_is_ready()
    if args.visual:
        sidebar_update(
            page,
            title="提交验证",
            detail="commit",
            phase="executing",
        )
    if not commit_ready:
        logger.warn(
            "commit button not ready",
            stage="verify_pending",
            action="wait_commit_ready",
            status="commit_not_ready",
        )
        return _finish(
            "commit_not_ready",
            retry_scope="in_page",
            arrow_dirs=arrow_dirs,
            pool_candidates=len(icons),
            click_centers_big=click_centers_big,
            match_icon_idx=list(match_icon_idx),
            match_modes=list(match_modes),
            match_scores=[float(s) for s in match_scores],
            icons=icons,
        )
    commit = page.query_selector(args.commit_selector)
    if commit:
        bb = commit.bounding_box()
        if bb:
            cx = bb["x"] + bb["width"] * 0.5 + random.uniform(-4, 4)
            cy = bb["y"] + bb["height"] * 0.5 + random.uniform(-3, 3)
            if args.human_mouse:
                mouse_bezier_move_to(page, last_mx, last_my, cx, cy, steps=random.randint(24, 38))
                page.wait_for_timeout(random.randint(40, 100))
                page.mouse.click(cx, cy)
            else:
                page.mouse.click(cx, cy)
        else:
            commit.click()
        page.wait_for_timeout(400)
    else:
        logger.warn(
            "commit button missing after planning",
            stage="verify_pending",
            action="click_commit",
            status="commit_not_ready",
        )
        return _finish(
            "commit_not_ready",
            retry_scope="reload",
            arrow_dirs=arrow_dirs,
            pool_candidates=len(icons),
            click_centers_big=click_centers_big,
            match_icon_idx=list(match_icon_idx),
            match_modes=list(match_modes),
            match_scores=[float(s) for s in match_scores],
            icons=icons,
        )

    def _el_visible_success(sel: str) -> bool:
        el = page.query_selector(sel)
        return el is not None and el.is_visible()

    def _big_captcha_panel_gone() -> bool:
        el = page.query_selector(args.big_item_selector)
        if el is None:
            return True
        return not el.is_visible()

    def _any_raw_success_signal() -> bool:
        if args.success_url_contains and args.success_url_contains in page.url:
            return True
        if args.success_selector:
            for sel in [s.strip() for s in args.success_selector.split(",") if s.strip()]:
                if _el_visible_success(sel):
                    return True
        return False

    def _failure_try_again_visible() -> bool:
        raw = (getattr(args, "failure_text_substrings", "") or "").strip()
        if not raw:
            return False
        scope_sel = (getattr(args, "verify_text_scope_selector", "") or "").strip() or ".geetest_window"
        root = page.locator(scope_sel).first
        if root.count() == 0:
            root = page.locator("body")
        for part in [s.strip() for s in raw.split(",") if s.strip()]:
            pat = re.compile(re.escape(part), re.I)
            loc = root.get_by_text(pat)
            if loc.count() > 0 and loc.first.is_visible():
                return True
        return False

    def _current_challenge_hash() -> str | None:
        try:
            tip_now = page.query_selector(args.tip_selector)
            big_now = page.query_selector(args.big_item_selector)
            if tip_now is None or big_now is None:
                return None
            return hashlib.sha256(
                tip_now.screenshot(type="png") + big_now.screenshot(type="png")
            ).hexdigest()[:12]
        except Exception:
            return None

    poll_ms = max(30, int(getattr(args, "verify_poll_ms", 80)))

    deadline = time.monotonic() + args.success_wait_ms / 1000.0
    streak = 0
    raw_success_seen = False
    panel_gone_seen = False
    last_hash_check = time.monotonic()
    logger.info(
        "waiting for verification result",
        stage="verify_pending",
        action="poll_success_signal",
    )
    if args.visual:
        sidebar_update(
            page,
            title="校验结果",
            detail=f"轮询 ≤{args.success_wait_ms}ms",
            phase="analyzing",
        )
    while time.monotonic() < deadline:
        now = time.monotonic()
        if _failure_try_again_visible():
            logger.warn(
                "verification returned retry feedback",
                stage="verify_fail",
                action="poll_success_signal",
                status="try_again_feedback",
            )
            return _finish(
                "try_again_feedback",
                retry_scope="in_page",
                arrow_dirs=arrow_dirs,
                pool_candidates=len(icons),
                click_centers_big=click_centers_big,
                match_icon_idx=list(match_icon_idx),
                match_modes=list(match_modes),
                match_scores=[float(s) for s in match_scores],
                icons=icons,
            )
        raw_success = _any_raw_success_signal()
        panel_gone = _big_captcha_panel_gone()
        raw_success_seen = raw_success_seen or raw_success
        panel_gone_seen = panel_gone_seen or panel_gone
        if (now - last_hash_check) * 1000.0 >= CHALLENGE_HASH_POLL_MS and not panel_gone:
            last_hash_check = now
            current_hash = _current_challenge_hash()
            if current_hash and current_hash != challenge_hash:
                logger.warn(
                    "captcha challenge changed during verify",
                    stage="verify_fail",
                    action="poll_success_signal",
                    status="new_challenge_spawned",
                )
                return _finish(
                    "new_challenge_spawned",
                    retry_scope="in_page",
                    arrow_dirs=arrow_dirs,
                    pool_candidates=len(icons),
                    click_centers_big=click_centers_big,
                    match_icon_idx=list(match_icon_idx),
                    match_modes=list(match_modes),
                    match_scores=[float(s) for s in match_scores],
                    icons=icons,
                )
        # success DOM 和 panel 消失不一定同一拍出现，所以这里用“见过 success” +
        # “见过 panel gone”的历史累积，再叠加 streak 去抑制瞬时抖动。
        if raw_success_seen and panel_gone_seen:
            streak += 1
            if streak >= SUCCESS_STREAK_POLLS:
                logger.info(
                    "verification success confirmed",
                    stage="verify_success",
                    action="poll_success_signal",
                    status="success",
                )
                if getattr(args, "visual", False):
                    sidebar_update(
                        page, title="验证成功", detail="streak ok", phase="done"
                    )
                return _finish(
                    "success",
                    ok=True,
                    retry_scope="none",
                    arrow_dirs=arrow_dirs,
                    pool_candidates=len(icons),
                    click_centers_big=click_centers_big,
                    match_icon_idx=list(match_icon_idx),
                    match_modes=list(match_modes),
                    match_scores=[float(s) for s in match_scores],
                    icons=icons,
                )
        else:
            streak = 0
        page.wait_for_timeout(poll_ms)

    status = "ambiguous_verify_state" if (raw_success_seen or panel_gone_seen) else "verify_timeout"
    logger.warn(
        "verification timed out",
        stage="verify_fail",
        action="poll_success_signal",
        status=status,
    )
    return _finish(
        status,
        retry_scope="reload",
        arrow_dirs=arrow_dirs,
        pool_candidates=len(icons),
        click_centers_big=click_centers_big,
        match_icon_idx=list(match_icon_idx),
        match_modes=list(match_modes),
        match_scores=[float(s) for s in match_scores],
        icons=icons,
    )

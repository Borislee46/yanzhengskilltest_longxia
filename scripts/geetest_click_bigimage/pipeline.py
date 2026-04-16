from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

FailureStage = Literal["no_arrows", "icons_lt_arrows"]


@dataclass
class TipStepOut:
    arrow_dirs: list[int]


@dataclass
class BigStepOut:
    icons: list[dict]
    pool_count: int


@dataclass
class MatchStepOut:
    centers: list[tuple[float, float]]
    match_scores: list[float]
    match_icon_idx: list[int]
    match_modes: list[str]


@dataclass
class CVPipelineOK:
    tip: TipStepOut
    big: BigStepOut
    match: MatchStepOut

    def to_jsonable(self) -> dict[str, Any]:
        def _icon_summary(ic: dict) -> dict[str, Any]:
            return {
                "center": [float(ic["center"][0]), float(ic["center"][1])],
                "dir8": int(ic["dir8"]),
                "dir_conf": float(ic["dir_conf"]),
                "bbox": list(ic["bbox"]) if ic.get("bbox") is not None else None,
            }

        return {
            "arrow_dirs": list(self.tip.arrow_dirs),
            "pool_count": self.big.pool_count,
            "icons": [_icon_summary(ic) for ic in self.big.icons],
            "click_centers_big": [[float(x), float(y)] for x, y in self.match.centers],
            "match_scores": [float(s) for s in self.match.match_scores],
            "match_icon_idx": [int(i) for i in self.match.match_icon_idx],
            "match_modes": list(self.match.match_modes),
        }


@dataclass
class CVPipelineFail:
    stage: FailureStage
    tip: TipStepOut | None = None
    big: BigStepOut | None = None


def step_tip_arrows(
    tip_bgr,
    *,
    tip_vector_mode: str = "hull_diameter",
    debug_prefix: str | None = None,
    prog=None,
    visual_cb=None,
) -> TipStepOut:
    from .cv import extract_arrow_dirs8_tip

    arrow_dirs = extract_arrow_dirs8_tip(
        tip_bgr, debug_prefix, tip_vector_mode=tip_vector_mode, prog=prog, visual_cb=visual_cb
    )
    return TipStepOut(arrow_dirs=list(arrow_dirs))


def step_big_icons(
    big_bgr,
    expect_n: int,
    debug_prefix: str | None = None,
    *,
    icon_pool_max: int = 16,
    seg_device: str = "auto",
    prog=None,
    visual_cb=None,
) -> BigStepOut:
    from .cv import extract_icon_regions

    icons = extract_icon_regions(
        big_bgr,
        expect_n,
        debug_prefix,
        icon_pool_max=icon_pool_max,
        seg_device=seg_device,
        prog=prog,
        visual_cb=visual_cb,
    )
    return BigStepOut(icons=icons, pool_count=len(icons))


def step_match(
    arrow_dirs: list[int],
    icons: list[dict],
    prog=None,
    visual_cb=None,
) -> MatchStepOut:
    from .cv import match_icons_by_dir8_sequence

    centers, match_scores, match_icon_idx, match_modes = match_icons_by_dir8_sequence(
        arrow_dirs, icons, prog=prog, visual_cb=visual_cb
    )
    return MatchStepOut(
        centers=list(centers),
        match_scores=[float(s) for s in match_scores],
        match_icon_idx=[int(i) for i in match_icon_idx],
        match_modes=list(match_modes),
    )


def run_cv_pipeline(
    tip_bgr,
    big_bgr,
    *,
    tip_vector_mode: str = "hull_diameter",
    debug_prefix: str | None = None,
    icon_pool_max: int = 16,
    seg_device: str = "auto",
    prog=None,
    visual_cb=None,
) -> CVPipelineOK | CVPipelineFail:
    tip = step_tip_arrows(
        tip_bgr, tip_vector_mode=tip_vector_mode, debug_prefix=debug_prefix, prog=prog, visual_cb=visual_cb
    )
    if not tip.arrow_dirs:
        return CVPipelineFail(stage="no_arrows", tip=tip)

    big = step_big_icons(
        big_bgr,
        len(tip.arrow_dirs),
        debug_prefix,
        icon_pool_max=icon_pool_max,
        seg_device=seg_device,
        prog=prog,
        visual_cb=visual_cb,
    )
    if big.pool_count < len(tip.arrow_dirs):
        return CVPipelineFail(stage="icons_lt_arrows", tip=tip, big=big)

    m = step_match(tip.arrow_dirs, big.icons, prog=prog, visual_cb=visual_cb)
    return CVPipelineOK(tip=tip, big=big, match=m)


def pipeline_fail_to_dict(f: CVPipelineFail) -> dict[str, Any]:
    d: dict[str, Any] = {"ok": False, "stage": f.stage}
    if f.tip is not None:
        d["arrow_dirs"] = list(f.tip.arrow_dirs)
    if f.big is not None:
        d["pool_count"] = f.big.pool_count
    return d

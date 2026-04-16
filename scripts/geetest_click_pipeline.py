import argparse
import json
import sys
from pathlib import Path

import cv2

_SCRIPT = Path(__file__).resolve().parent
sys.path.insert(0, str(_SCRIPT))

from geetest_click_bigimage.pipeline import (
    CVPipelineFail,
    CVPipelineOK,
    pipeline_fail_to_dict,
    run_cv_pipeline,
    step_big_icons,
    step_tip_arrows,
)


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Geetest 大图点击：CV 流水线分步或一次性运行（与 run_once 同源 pipeline）",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_tip = sub.add_parser("tip", help="仅提示条 → arrow_dirs")
    p_tip.add_argument("tip_png", type=Path)
    p_tip.add_argument(
        "--tip-vector-mode",
        choices=("hull_diameter", "hull_far", "pca"),
        default="hull_diameter",
    )
    p_tip.add_argument("--json", action="store_true")

    p_big = sub.add_parser("big", help="仅大图 → 图标候选（需 --expect 等于提示条箭头数）")
    p_big.add_argument("big_png", type=Path)
    p_big.add_argument("--expect", type=int, required=True, metavar="N")
    p_big.add_argument("--icon-pool-max", type=int, default=16)
    p_big.add_argument("--json", action="store_true")

    p_pair = sub.add_parser("pair", help="tip + big 全流程（同 tip_big_joint_offline 核心）")
    p_pair.add_argument("tip_png", type=Path)
    p_pair.add_argument("big_png", type=Path)
    p_pair.add_argument(
        "--tip-vector-mode",
        choices=("hull_diameter", "hull_far", "pca"),
        default="hull_diameter",
    )
    p_pair.add_argument("--icon-pool-max", type=int, default=16)
    p_pair.add_argument("-o", "--out-json", type=Path, default=None)
    args = ap.parse_args()

    if args.cmd == "tip":
        bgr = cv2.imread(str(args.tip_png), cv2.IMREAD_COLOR)
        if bgr is None:
            raise SystemExit(f"无法读取 {args.tip_png}")
        out = step_tip_arrows(bgr, tip_vector_mode=args.tip_vector_mode)
        if args.json:
            print(json.dumps({"arrow_dirs": out.arrow_dirs}, ensure_ascii=False))
        else:
            print("arrow_dirs:", out.arrow_dirs)
        return

    if args.cmd == "big":
        bgr = cv2.imread(str(args.big_png), cv2.IMREAD_COLOR)
        if bgr is None:
            raise SystemExit(f"无法读取 {args.big_png}")
        out = step_big_icons(
            bgr,
            args.expect,
            None,
            icon_pool_max=args.icon_pool_max,
        )
        payload = {"pool_count": out.pool_count, "icons": out.icons}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, default=str))
        else:
            print("pool_count:", out.pool_count)
        return

    if args.cmd == "pair":
        tip_bgr = cv2.imread(str(args.tip_png), cv2.IMREAD_COLOR)
        big_bgr = cv2.imread(str(args.big_png), cv2.IMREAD_COLOR)
        if tip_bgr is None:
            raise SystemExit(f"无法读取 tip {args.tip_png}")
        if big_bgr is None:
            raise SystemExit(f"无法读取 big {args.big_png}")
        pr = run_cv_pipeline(
            tip_bgr,
            big_bgr,
            tip_vector_mode=args.tip_vector_mode,
            debug_prefix=None,
            icon_pool_max=args.icon_pool_max,
        )
        if isinstance(pr, CVPipelineFail):
            print(json.dumps(pipeline_fail_to_dict(pr), ensure_ascii=False))
            raise SystemExit(1)
        assert isinstance(pr, CVPipelineOK)
        data = {"ok": True, **pr.to_jsonable()}
        if args.out_json:
            p = args.out_json.resolve()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"wrote {p}", file=sys.stderr)
        else:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        return


if __name__ == "__main__":
    main()

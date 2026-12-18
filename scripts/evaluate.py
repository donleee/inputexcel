from __future__ import annotations

import argparse
import json
import sys
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config import Settings
from modules.evaluation import aggregate_metrics, evaluate_records
from modules.handwriting_ocr import create_backend
from modules.image_process import compute_file_hash
from pipeline import bootstrap_database, recognize_image
from storage import create_image, list_recognitions


def _resolve_path(value: str, manifest_path: Path) -> Path:
    candidate = Path(value)
    if candidate.is_absolute():
        return candidate
    project_candidate = PROJECT_ROOT / candidate
    if project_candidate.exists():
        return project_candidate.resolve()
    return (manifest_path.parent / candidate).resolve()


def run_evaluation(manifest_path: Path, backend_name: str | None = None) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    items = manifest.get("items") or []
    if not items:
        raise ValueError("标注清单缺少 items")
    backend = create_backend(backend_name or manifest.get("ocr_backend") or "rapidocr")

    per_item: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="return_eval_") as temp_root:
        for index, item in enumerate(items, start=1):
            image_path = _resolve_path(item["image"], manifest_path)
            if not image_path.exists():
                raise FileNotFoundError(f"评估图片不存在：{image_path}")
            item_dir = Path(temp_root) / f"item_{index:03d}"
            base_settings = Settings.for_base_dir(item_dir)
            settings = replace(base_settings)
            bootstrap_database(settings)
            shop = str(item.get("shop") or manifest.get("shop") or "默认店铺")
            image_row, _ = create_image(
                settings.db_path,
                image_path=image_path,
                image_hash=compute_file_hash(image_path),
                original_filename=image_path.name,
                shop=shop,
            )
            recognize_image(
                int(image_row["id"]),
                settings,
                db_path=settings.db_path,
                backend=backend,
            )
            actual = list_recognitions(
                settings.db_path,
                image_id=int(image_row["id"]),
                include_deleted=False,
                include_ignored=True,
            )
            expected = list(item.get("expected") or [])
            result = evaluate_records(expected, actual)
            result["image"] = str(image_path)
            result["shop"] = shop
            per_item.append(result)

    metrics = aggregate_metrics(per_item)
    return {
        "manifest": str(manifest_path),
        "name": manifest.get("name") or manifest_path.stem,
        "metrics": metrics,
        "items": per_item,
    }


def _format_percent(value: float) -> str:
    return f"{value * 100:.2f}%"


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

    parser = argparse.ArgumentParser(description="手写退货单识别标注集评估")
    parser.add_argument(
        "--manifest",
        type=Path,
        default=PROJECT_ROOT / "samples" / "demo_ground_truth.json",
        help="标注清单 JSON 路径",
    )
    parser.add_argument("--backend", default=None, help="OCR 后端：rapidocr / paddleocr / auto")
    parser.add_argument("--output", type=Path, default=None, help="可选：写出完整 JSON 报告")
    parser.add_argument("--strict", action="store_true", help="任一目标未达标时返回非 0")
    args = parser.parse_args()

    manifest_path = args.manifest.resolve()
    report = run_evaluation(manifest_path, backend_name=args.backend)
    metrics = report["metrics"]

    print(f"=== 标注集评估：{report['name']} ===")
    print(f"清单：{report['manifest']}")
    print(
        f"图片数：{len(report['items'])} · 期望记录：{metrics['expected_total']} · "
        f"识别记录（含未解析）：{metrics['actual_total']}"
    )
    print("")
    rows = [
        ("型号完整识别准确率", metrics["model_accuracy"], 0.95),
        ("数量识别准确率", metrics["quantity_accuracy"], 0.98),
        ("整条记录完全正确率", metrics["full_record_accuracy"], None),
    ]
    for label, value, target in rows:
        target_text = f"（目标 ≥ {target * 100:.0f}%）" if target is not None else ""
        print(f"- {label}: {_format_percent(value)} {target_text}")
    print("")
    failed_targets = [
        key for key, detail in metrics["targets_met"].items() if not detail["met"]
    ]
    if failed_targets:
        print("未达目标项：" + "、".join(failed_targets))
    else:
        print("所有列出的量化目标均达标（仅代表本标注集结果，不等同于真实业务泛化）。")

    for item in report["items"]:
        if not item.get("errors"):
            continue
        print("")
        print(f"--- 差异：{item['image']}（店铺：{item['shop']}）---")
        for error in item["errors"][:30]:
            expected = error.get("expected")
            actual = error.get("actual")
            print(f"期望：{expected}")
            print(f"实际：{actual}")

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n报告已写入：{args.output}")

    if args.strict and failed_targets:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

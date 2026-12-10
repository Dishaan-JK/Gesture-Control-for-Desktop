"""Benchmark a local llama.cpp System One server on three hand images.

Example: python benchmarks/d1_vision_benchmark.py --pid PID --images /tmp/d1-images
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import statistics
import time
import urllib.request
from pathlib import Path

from PIL import Image

CASES = (("thumb_up", "thumb.jpg"), ("victory", "victory.jpg"), ("pointing", "point.jpg"))


def memory_report(pid: int) -> dict:
    status = {}
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        key, sep, value = line.partition(":")
        if sep and key in {"VmRSS", "VmHWM", "RssAnon", "RssFile"}:
            status[key] = value.strip()
    clients = {}
    for entry in Path(f"/proc/{pid}/fdinfo").iterdir():
        try:
            fields = dict(line.split(":", 1) for line in entry.read_text().splitlines() if ":" in line)
            if fields.get("drm-driver", "").strip() == "i915":
                clients[fields["drm-client-id"].strip()] = {
                    key: value.strip() for key, value in fields.items()
                    if key in {"drm-resident-system0", "drm-total-system0", "drm-engine-render", "drm-engine-compute"}
                }
        except (OSError, KeyError):
            continue
    return {"process": status, "gpu_clients": clients}


def decide(url: str, image_path: Path) -> tuple[float, dict, dict]:
    image = Image.open(image_path).convert("RGB")
    image.thumbnail((384, 384))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    image_url = "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()
    payload = {
        "state": "Identify the visible hand gesture in the supplied picture.",
        "images": [image_url],
        "questions": {"gesture": {
            "type": "choice", "instructions": "Which hand gesture is shown?",
            "criteria": {
                "thumb_up": "Thumb extended upward with other fingers folded",
                "victory": "Index and middle fingers extended in a V",
                "pointing": "Index finger extended pointing upwards",
                "none": "No clear hand gesture",
            },
        }},
    }
    request = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    start = time.perf_counter()
    with urllib.request.urlopen(request, timeout=180) as response:
        result = json.load(response)
    return (time.perf_counter() - start) * 1000, result["answers"]["gesture"], result.get("usage", {})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int, required=True, help="llama-server PID for Linux memory accounting")
    parser.add_argument("--images", type=Path, required=True, help="directory containing thumb.jpg, victory.jpg and point.jpg")
    parser.add_argument("--url", default="http://127.0.0.1:11476/v1/systemone")
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    for _, name in CASES:
        decide(args.url, args.images / name)
    rows = []
    for _ in range(args.repeats):
        for expected, name in CASES:
            ms, answer, usage = decide(args.url, args.images / name)
            rows.append({"expected": expected, "chosen": answer.get("choice"), "confidence": answer.get("confidence"), "ms": ms, "usage": usage})
    elapsed = sorted(row["ms"] for row in rows)
    import math
    print(json.dumps({"rows": rows, "median_ms": statistics.median(elapsed), "p95_ms": elapsed[math.ceil(.95 * len(elapsed)) - 1], "correct": sum(row["chosen"] == row["expected"] for row in rows), "memory": memory_report(args.pid)}, indent=2))


if __name__ == "__main__":
    main()

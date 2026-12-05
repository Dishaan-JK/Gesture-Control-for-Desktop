"""MediaPipe hand landmarker setup and optional local model download."""

from __future__ import annotations

import hashlib
import os
import tempfile
import urllib.request
from pathlib import Path

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/1/hand_landmarker.task"
)
MODEL_SHA256 = "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"


def default_model_path() -> Path:
    bundled_model = Path(__file__).with_name("hand_landmarker.task")
    if bundled_model.is_file():
        return bundled_model
    cache_root = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return cache_root / "gesture-control" / "hand_landmarker.task"


def ensure_model(path: Path | None = None) -> Path:
    model_path = path or default_model_path()
    if model_path.is_file():
        if _sha256(model_path) == MODEL_SHA256:
            return model_path
        if path is not None or model_path == Path(__file__).with_name("hand_landmarker.task"):
            raise RuntimeError(f"Hand model at {model_path} does not match the pinned official model checksum")
    if path is not None and model_path.exists():
        raise RuntimeError(f"Hand model at {model_path} does not match the pinned official model checksum")

    model_path.parent.mkdir(parents=True, exist_ok=True)
    if model_path.exists():
        model_path.unlink()
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=model_path.parent, prefix="hand-landmarker-", delete=False) as tmp:
            temp_path = Path(tmp.name)
        request = urllib.request.Request(MODEL_URL, headers={"User-Agent": "gesture-control/0.1"})
        with urllib.request.urlopen(request, timeout=45) as response, temp_path.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
        digest = _sha256(temp_path)
        if digest != MODEL_SHA256:
            raise RuntimeError(f"Downloaded hand model checksum mismatch: {digest}")
        temp_path.replace(model_path)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()
    return model_path


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as model_file:
        for chunk in iter(lambda: model_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_landmarker(model_path: Path, delegate: str = "auto"):
    try:
        import mediapipe as mp
    except ImportError as exc:
        raise RuntimeError("MediaPipe is missing. Run `uv sync --locked` first.") from exc

    if delegate not in {"auto", "cpu", "gpu"}:
        raise ValueError("delegate must be 'auto', 'cpu', or 'gpu'")

    base_options = mp.tasks.BaseOptions
    delegate_choices = base_options.Delegate
    if delegate == "cpu":
        attempts = ((delegate_choices.CPU, "CPU"),)
    elif delegate == "gpu":
        gpu = getattr(delegate_choices, "GPU", None)
        if gpu is None:
            raise RuntimeError("This MediaPipe build does not expose a GPU delegate")
        attempts = ((gpu, "GPU"),)
    else:
        gpu = getattr(delegate_choices, "GPU", None)
        attempts = (
            ((gpu, "GPU"),) if gpu is not None else ()
        ) + ((delegate_choices.CPU, "CPU fallback"),)

    errors: list[str] = []
    for selected_delegate, label in attempts:
        options = mp.tasks.vision.HandLandmarkerOptions(
            base_options=base_options(
                model_asset_path=str(model_path),
                delegate=selected_delegate,
            ),
            running_mode=mp.tasks.vision.RunningMode.VIDEO,
            num_hands=1,
            min_hand_detection_confidence=0.55,
            min_hand_presence_confidence=0.55,
            min_tracking_confidence=0.55,
        )
        try:
            landmarker = mp.tasks.vision.HandLandmarker.create_from_options(options)
            return mp, landmarker, label
        except Exception as exc:
            errors.append(f"{label}: {exc}")
    raise RuntimeError("Could not initialize hand landmarker (" + "; ".join(errors) + ")")

"""Start a bounded Vocalinux push-to-talk session and release after silence."""

from __future__ import annotations

import array
import fcntl
import json
import math
import os
import selectors
import shutil
import subprocess
import threading
import time
from pathlib import Path


class VocalinuxController:
    def __init__(self, *, silence_seconds: float = 1.5, threshold: float = 450):
        self.silence_seconds = silence_seconds
        self.threshold = threshold
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()

    @property
    def active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.active:
            return
        config_path = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "vocalinux/config.json"
        try:
            config = json.loads(config_path.read_text())
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Cannot read Vocalinux configuration: {exc}") from exc
        shortcuts = config.get("shortcuts", {})
        if shortcuts.get("mode") != "push_to_talk" or shortcuts.get("toggle_recognition") != "right_shift+right_shift":
            raise RuntimeError("Vocalinux must use push-to-talk with Right Shift as its shortcut")
        audio = config.get("audio", {})
        if audio.get("device_index") is not None or audio.get("device_name"):
            raise RuntimeError("Use the default microphone in Vocalinux so the silence monitor listens to the same input")
        lock_path = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "vocalinux/instance.lock"
        try:
            with lock_path.open("r") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    fcntl.flock(lock, fcntl.LOCK_UN)
                    raise RuntimeError("Start Vocalinux before using the dictation gesture")
        except OSError as exc:
            raise RuntimeError("Start Vocalinux before using the dictation gesture") from exc
        if not shutil.which("parec") or not shutil.which("ydotool"):
            raise RuntimeError("Voice gesture requires parec and ydotool")
        self._cancel.clear()
        self._thread = threading.Thread(target=self._run, name="vocalinux-gesture", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._cancel.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=3)

    @staticmethod
    def _key(event: str) -> None:
        result = subprocess.run(["ydotool", "key", event], capture_output=True, text=True, timeout=2)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or "ydotool failed")

    def _run(self) -> None:
        recorder = None
        pressed = False
        try:
            recorder = subprocess.Popen(
                ["parec", "--raw", "--format=s16le", "--rate=16000", "--channels=1", "--latency-msec=100"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )
            assert recorder.stdout is not None
            with selectors.DefaultSelector() as selector:
                selector.register(recorder.stdout, selectors.EVENT_READ)
                if not selector.select(timeout=3):
                    raise RuntimeError("Microphone monitor did not produce audio")
                if not os.read(recorder.stdout.fileno(), 3200):
                    raise RuntimeError("Microphone monitor failed to start")
                if self._cancel.is_set():
                    return
                # Mark pressed before sending so a failed command still attempts release.
                pressed = True
                self._key("54:1")
                started = time.monotonic()
                last_speech = None
                print("Vocalinux dictation requested; speak now.", flush=True)
                while not self._cancel.is_set():
                    now = time.monotonic()
                    if now - started >= 120 or (last_speech is None and now - started >= 12):
                        break
                    if last_speech is not None and now - last_speech >= self.silence_seconds:
                        break
                    if not selector.select(timeout=0.1):
                        if recorder.poll() is not None:
                            raise RuntimeError("Microphone monitor stopped unexpectedly")
                        continue
                    raw = os.read(recorder.stdout.fileno(), 3200)
                    if not raw:
                        raise RuntimeError("Microphone monitor stopped unexpectedly")
                    samples = array.array("h")
                    samples.frombytes(raw[:len(raw) - len(raw) % 2])
                    if samples and time.monotonic() - started >= 0.7:
                        rms = math.sqrt(sum(s * s for s in samples) / len(samples))
                        if rms >= self.threshold:
                            last_speech = time.monotonic()
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            print(f"Vocalinux gesture failed: {exc}", flush=True)
        finally:
            if pressed:
                try:
                    self._key("54:0")
                    print("Vocalinux shortcut released; transcription requested.", flush=True)
                except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                    print(f"Could not release Vocalinux shortcut: {exc}", flush=True)
            if recorder is not None:
                recorder.terminate()
                try:
                    recorder.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    recorder.kill()
                    recorder.wait()
                if recorder.stdout:
                    recorder.stdout.close()

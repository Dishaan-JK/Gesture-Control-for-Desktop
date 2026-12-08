"""Command-line interface for the first hardware and KWin integration slice."""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
from pathlib import Path

from .camera import probe_camera
from .kwin import KWinConnector, KWinUnavailable, LockState


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gesture-control")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("doctor", help="check session D-Bus, KWin, lock status, and V4L2 tools")

    camera = commands.add_parser("camera", help="camera diagnostics")
    camera_commands = camera.add_subparsers(dest="camera_command", required=True)
    probe = camera_commands.add_parser("probe", help="capture frames and report negotiated mode and FPS")
    probe.add_argument("--device", default="0", help="V4L2 index or device path (default: 0)")
    probe.add_argument("--width", type=int, default=640)
    probe.add_argument("--height", type=int, default=480)
    probe.add_argument("--fps", type=float, default=30.0)
    probe.add_argument("--seconds", type=float, default=5.0)
    probe.add_argument("--buffer-size", type=int, choices=range(1, 11), help="request a V4L2 buffer count (1 to 10)")
    probe.add_argument("--processing-delay-ms", type=float, default=0, help="simulate per-frame processing time in milliseconds")

    desktop = commands.add_parser("desktop", help="KWin Show Desktop integration")
    desktop_commands = desktop.add_subparsers(dest="desktop_command", required=True)
    show = desktop_commands.add_parser("show", help="request Show Desktop (dry-run unless --apply is set)")
    show.add_argument("--apply", action="store_true", help="send the KWin action and keep D-Bus connected")

    run = commands.add_parser("run", help="start live gesture control")
    run.add_argument("--device", default="0", help="V4L2 index or device path (default: 0)")
    run.add_argument("--model", type=Path, help="use a specific hand_landmarker.task file instead of the bundled model")
    run.add_argument("--direction", choices=("any", "left", "right"), default="any", help="flick direction; defaults to either lateral direction")
    run.add_argument("--width", type=int, default=640)
    run.add_argument("--height", type=int, default=480)
    run.add_argument("--fps", type=float, default=30.0)
    run.add_argument("--dry-run", action="store_true", help="detect gestures without changing the desktop")
    run.add_argument("--no-preview", action="store_true", help="hide the live camera and landmark window")
    run.add_argument("--show-keyboard", action="store_true", help="request the Plasma keyboard 10 seconds after the camera opens; use --no-preview")
    run.add_argument("--profile", action="store_true", help="report pipeline timing every five seconds")
    run.add_argument("--voice-gesture", action="store_true", help="enable experimental Vocalinux dictation gesture")
    run.add_argument("--no-cursor", action="store_true", help="disable cursor movement, two-hand clicks, and left-hold")
    run.add_argument("--screen-size", type=_parse_screen_size, help="desktop size for cursor mapping, e.g. 1920x1080")
    run.add_argument(
        "--cursor-sensitivity",
        type=float,
        default=2.0,
        help="relative cursor speed multiplier (0.05 to 5; default: 2)",
    )
    run.add_argument(
        "--inference-delegate",
        choices=("auto", "gpu", "cpu"),
        default="auto",
        help="inference device; auto tries GPU then falls back to CPU",
    )
    return parser


def _parse_screen_size(value: str) -> tuple[int, int]:
    try:
        width_text, height_text = value.lower().split("x", maxsplit=1)
        width, height = int(width_text), int(height_text)
    except (ValueError, AttributeError) as exc:
        raise argparse.ArgumentTypeError("screen size must look like WIDTHxHEIGHT, e.g. 1920x1080") from exc
    if width <= 0 or height <= 0:
        raise argparse.ArgumentTypeError("screen dimensions must be positive")
    return width, height


async def _doctor() -> int:
    print(f"Session bus: {'available' if os.environ.get('DBUS_SESSION_BUS_ADDRESS') else 'not advertised'}")
    try:
        async with KWinConnector() as kwin:
            visible = await kwin.showing_desktop()
            lock = await kwin.lock_state()
        print("KWin interface: available")
        print(f"Show Desktop: {'on' if visible else 'off'}")
        print(f"Screen lock: {lock.value}")
    except KWinUnavailable as exc:
        print(f"KWin interface: unavailable ({exc})")
        return 1

    try:
        result = subprocess.run(["v4l2-ctl", "--list-devices"], check=False, capture_output=True, text=True)
        if result.returncode == 0:
            print("V4L2 devices:")
            print(result.stdout.rstrip() or "  none found")
        else:
            print(f"V4L2 listing failed: {result.stderr.strip()}")
            return 1
    except FileNotFoundError:
        print("V4L2 devices: v4l2-ctl is not installed")
        return 1
    return 0


async def _show_desktop(apply: bool) -> int:
    try:
        async with KWinConnector() as kwin:
            visible = await kwin.showing_desktop()
            lock = await kwin.lock_state()
            if visible:
                print("Show Desktop is already active; no action needed.")
                return 0
            if lock is not LockState.UNLOCKED:
                print(f"Action skipped: screen lock status is {lock.value}.")
                return 1
            if not apply:
                print("Dry run: KWin is reachable and the desktop is hidden. Re-run with --apply to reveal it.")
                return 0

            await kwin.show_desktop()
            print("Show Desktop requested. Keeping the KWin D-Bus connection open; press Ctrl+C to stop.", flush=True)
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                raise
    except KWinUnavailable as exc:
        print(f"KWin unavailable: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nDisconnected from KWin.")
        return 0


def main() -> int:
    args = _parser().parse_args()
    if args.command == "doctor":
        try:
            return asyncio.run(_doctor())
        except KeyboardInterrupt:
            print("\nInterrupted.")
            return 130
    if args.command == "desktop":
        try:
            return asyncio.run(_show_desktop(args.apply))
        except KeyboardInterrupt:
            print("\nDisconnected from KWin.")
            return 0
    if args.command == "run":
        if args.show_keyboard and (not args.no_preview or args.dry_run):
            print("--show-keyboard requires --no-preview and cannot be used with --dry-run", file=sys.stderr)
            return 2
        from .live import run_live

        try:
            return asyncio.run(
                run_live(
                    device=args.device,
                    model_path=args.model,
                    direction=args.direction,
                    dry_run=args.dry_run,
                    preview=not args.no_preview,
                    show_keyboard=args.show_keyboard,
                    cursor_control=not args.no_cursor,
                    cursor_sensitivity=args.cursor_sensitivity,
                    inference_delegate=args.inference_delegate,
                    profile=args.profile,
                    voice_gesture=args.voice_gesture,
                    screen_width=args.screen_size[0] if args.screen_size else None,
                    screen_height=args.screen_size[1] if args.screen_size else None,
                    width=args.width,
                    height=args.height,
                    fps=args.fps,
                )
            )
        except KeyboardInterrupt:
            print("\nGesture detection stopped.")
            return 0
        except Exception as exc:
            print(f"Could not start live gesture detection: {exc}", file=sys.stderr)
            return 1
    if args.command == "camera" and args.camera_command == "probe":
        try:
            report = probe_camera(
                args.device,
                width=args.width,
                height=args.height,
                fps=args.fps,
                seconds=args.seconds,
                buffer_size=args.buffer_size,
                processing_delay_ms=args.processing_delay_ms,
            )
        except (RuntimeError, ValueError) as exc:
            print(f"Camera probe failed: {exc}", file=sys.stderr)
            return 1
        print(f"Device: {report.device}")
        print(f"Negotiated frame: {report.width}x{report.height}")
        print(f"Requested FPS: {report.requested_fps:.1f}")
        print(f"Driver reported FPS: {report.reported_fps:.1f}")
        print(f"Pixel format: {report.fourcc}; buffer count: {report.buffer_size:g}; buffer request accepted: {report.buffer_request_accepted}")
        print(f"Measured FPS: {report.measured_fps:.1f} ({report.frames} frames in {report.elapsed_seconds:.2f}s)")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

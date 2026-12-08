"""Persistent asynchronous D-Bus connection to KWin's Show Desktop API."""

from __future__ import annotations

from enum import Enum

from dbus_fast.aio import MessageBus

KWIN_SERVICE = "org.kde.KWin"
KWIN_PATH = "/KWin"
KWIN_INTERFACE = "org.kde.KWin"
SCREENSAVER_SERVICE = "org.freedesktop.ScreenSaver"
SCREENSAVER_PATH = "/ScreenSaver"
SCREENSAVER_INTERFACE = "org.freedesktop.ScreenSaver"
VIRTUAL_KEYBOARD_PATH = "/VirtualKeyboard"
VIRTUAL_KEYBOARD_INTERFACE = "org.kde.kwin.VirtualKeyboard"


class LockState(Enum):
    UNLOCKED = "unlocked"
    LOCKED = "locked"
    UNKNOWN = "unknown"


class KWinUnavailable(RuntimeError):
    pass


class KWinConnector:
    """Own one session-bus connection for reads and Show Desktop calls."""

    def __init__(self) -> None:
        self._bus: MessageBus | None = None
        self._kwin = None
        self._properties = None
        self._screensaver = None

    async def connect(self) -> None:
        if self._bus is not None:
            return
        try:
            bus = await MessageBus().connect()
            kwin_xml = await bus.introspect(KWIN_SERVICE, KWIN_PATH)
            kwin_obj = bus.get_proxy_object(KWIN_SERVICE, KWIN_PATH, kwin_xml)
            self._bus = bus
            self._kwin = kwin_obj.get_interface(KWIN_INTERFACE)
            self._properties = kwin_obj.get_interface("org.freedesktop.DBus.Properties")
            try:
                ss_xml = await bus.introspect(SCREENSAVER_SERVICE, SCREENSAVER_PATH)
                ss_obj = bus.get_proxy_object(SCREENSAVER_SERVICE, SCREENSAVER_PATH, ss_xml)
                self._screensaver = ss_obj.get_interface(SCREENSAVER_INTERFACE)
            except Exception:
                # KWin diagnostics remain useful, but an unknown lock state
                # must prevent any action that could reveal the desktop.
                self._screensaver = None
        except Exception as exc:
            if "bus" in locals():
                bus.disconnect()
            raise KWinUnavailable(f"Could not connect to the session bus or KWin: {exc}") from exc

    async def close(self) -> None:
        if self._bus is not None:
            self._bus.disconnect()
            self._bus = None
            self._kwin = self._properties = self._screensaver = None

    async def __aenter__(self) -> KWinConnector:
        await self.connect()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def showing_desktop(self) -> bool:
        self._require_connected()
        try:
            value = await self._properties.call_get(KWIN_INTERFACE, "showingDesktop")
            return bool(value.value)
        except Exception as exc:
            raise KWinUnavailable(f"Could not read KWin's showingDesktop property: {exc}") from exc

    async def lock_state(self) -> LockState:
        self._require_connected()
        if self._screensaver is None:
            return LockState.UNKNOWN
        try:
            return LockState.LOCKED if await self._screensaver.call_get_active() else LockState.UNLOCKED
        except Exception:
            return LockState.UNKNOWN

    async def show_desktop(self) -> bool:
        """Request Show Desktop if needed; return whether the request was sent."""
        self._require_connected()
        if await self.showing_desktop():
            return False
        await self.set_show_desktop(True)
        return True

    async def set_show_desktop(self, visible: bool) -> None:
        """Set KWin's Show Desktop state to the requested value."""
        self._require_connected()
        try:
            await self._kwin.call_show_desktop(visible)
        except Exception as exc:
            raise KWinUnavailable(f"KWin rejected the Show Desktop state change: {exc}") from exc

    async def toggle_show_desktop(self) -> bool:
        """Toggle Show Desktop and return the new visibility state."""
        visible = not await self.showing_desktop()
        await self.set_show_desktop(visible)
        return visible

    async def show_virtual_keyboard(self) -> None:
        """Ask KWin to show its configured input method for the focused client."""
        self._require_connected()
        try:
            xml = await self._bus.introspect(KWIN_SERVICE, VIRTUAL_KEYBOARD_PATH)
            obj = self._bus.get_proxy_object(KWIN_SERVICE, VIRTUAL_KEYBOARD_PATH, xml)
            keyboard = obj.get_interface(VIRTUAL_KEYBOARD_INTERFACE)
            if not await keyboard.get_available():
                raise KWinUnavailable("KDE's virtual keyboard is not available; select Plasma Keyboard in System Settings")
            await keyboard.call_force_activate()
        except KWinUnavailable:
            raise
        except Exception as exc:
            raise KWinUnavailable(f"Could not request the virtual keyboard: {exc}") from exc

    def _require_connected(self) -> None:
        if self._bus is None or self._kwin is None or self._properties is None:
            raise KWinUnavailable("KWin connector is not connected")

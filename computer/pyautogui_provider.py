import pyautogui
import pyperclip

from .ui_provider import UIProvider
from .models import UIElement


class PyAutoGUIProvider(UIProvider):

    def get_desktop(self) -> UIElement:
        raise NotImplementedError

    def get_active_window(self) -> UIElement | None:
        raise NotImplementedError

    def find(
        self,
        role: str | None = None,
        name: str | None = None,
    ) -> list[UIElement]:
        return []

    def click(self, element: UIElement) -> None:
        raise NotImplementedError

    def type_text(
        self,
        element: UIElement,
        text: str,
    ) -> None:
        raise NotImplementedError

    def press(self, key: str) -> None:
        pyautogui.press(key)

    def scroll(self, direction: str, amount: int) -> None:
        pyautogui.scroll(
            amount if direction == "up" else -amount
        )

    def hotkey(self, *keys: str) -> None:
        pyautogui.hotkey(*keys)

    def click_at(self, x: int, y: int) -> None:
        pyautogui.click(x, y)

    def type_focused(self, text: str) -> None:
        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")
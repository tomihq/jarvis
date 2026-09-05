import pyautogui

from .fake_provider import FakeUIProvider


class PyAutoGUIProvider(FakeUIProvider):

    def click_at(self, x: int, y: int) -> None:
        pyautogui.click(x, y)
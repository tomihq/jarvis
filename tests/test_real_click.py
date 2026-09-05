from computer import DesktopController
from computer.pyautogui_provider import PyAutoGUIProvider


desktop = DesktopController(PyAutoGUIProvider())

desktop.click_at(1055, 1050)
from .models import UIElement
from .ui_provider import UIProvider
from .vision_provider import VisionProvider


class DesktopController:

    def __init__(
        self,
        ui_provider: UIProvider,
        vision_provider: VisionProvider | None = None,
    ):
        self.ui = ui_provider
        self.vision = vision_provider

    def get_active_window(self) -> UIElement | None:
        return self.ui.get_active_window()

    def find(
        self,
        role: str | None = None,
        name: str | None = None,
    ) -> list[UIElement]:

        elements = self.ui.find(
            role=role,
            name=name,
        )

        if elements:
            return elements

        if self.vision is None:
            return []

        return []

    def click(self, element: UIElement) -> None:
        self.ui.click(element)

    def type_text(
        self,
        element: UIElement,
        text: str,
    ) -> None:
        self.ui.type_text(element, text)

    def press(self, key: str) -> None:
        self.ui.press(key)

    def inspect_screen(self, prompt: str) -> str:
        if self.vision is None:
            raise RuntimeError(
                "No vision provider configured."
            )

        return self.vision.inspect_screen(prompt)

    def find_by_id(self, element_id: str) -> UIElement | None:
        elements = self.ui.find()

        for element in elements:
            if element.id == element_id:
                return element

        return None
    
    def scroll(self, direction: str, amount: int) -> None:
        self.ui.scroll(direction, amount)

    def hotkey(self, *keys: str) -> None:
        self.ui.hotkey(*keys)

    def click_at(self, x: int, y: int) -> None:
        self.ui.click_at(x, y)

    def locate(self, prompt: str) -> dict:
        if self.vision is None:
            raise RuntimeError("No vision provider configured.")

        return self.vision.locate(prompt)
    
    def type_focused(self, text: str) -> None:
        self.ui.type_focused(text)
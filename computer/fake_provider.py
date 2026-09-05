from .models import UIElement
from .ui_provider import UIProvider


class FakeUIProvider(UIProvider):

    def __init__(self):
        self.elements = [
            UIElement(
                id="spotify-search",
                role="textbox",
                name="Search",
            ),
            UIElement(
                id="spotify-play",
                role="button",
                name="Play",
            ),
        ]

    def get_desktop(self) -> UIElement:
        return UIElement(
            id="desktop",
            role="desktop",
            name="Desktop",
            children=self.elements,
        )

    def get_active_window(self) -> UIElement | None:
        return UIElement(
            id="spotify-window",
            role="window",
            name="Spotify",
            children=self.elements,
        )

    def find(
        self,
        role: str | None = None,
        name: str | None = None,
    ) -> list[UIElement]:

        result = self.elements

        if role is not None:
            result = [
                element
                for element in result
                if element.role == role
            ]

        if name is not None:
            result = [
                element
                for element in result
                if element.name == name
            ]

        return result

    def click(self, element: UIElement) -> None:
        print(f"[FAKE] Clicked: {element.name}")

    def type_text(
        self,
        element: UIElement,
        text: str,
    ) -> None:
        print(
            f"[FAKE] Typed '{text}' into {element.name}"
        )

    def press(self, key: str) -> None:
        print(f"[FAKE] Pressed: {key}")
from .models import UIElement
from .ui_provider import UIProvider


class FakeUIProvider(UIProvider):

    def __init__(self):
        self.desktop = UIElement(
            id="desktop",
            role="desktop",
            name="Desktop",
            children=[
                UIElement(
                    id="spotify-window",
                    role="window",
                    name="Spotify",
                    children=[
                        UIElement(
                            id="sidebar",
                            role="panel",
                            name="Sidebar",
                            children=[
                                UIElement(
                                    id="home",
                                    role="button",
                                    name="Home",
                                ),
                                UIElement(
                                    id="search",
                                    role="button",
                                    name="Search",
                                ),
                            ],
                        ),
                        UIElement(
                            id="player",
                            role="panel",
                            name="Player",
                            children=[
                                UIElement(
                                    id="search-input",
                                    role="textbox",
                                    name="Search",
                                ),
                                UIElement(
                                    id="play",
                                    role="button",
                                    name="Play",
                                ),
                                UIElement(
                                    id="pause",
                                    role="button",
                                    name="Pause",
                                ),
                            ],
                        ),
                    ],
                ),
            ],
        )

    def get_desktop(self) -> UIElement:
        return self.desktop

    def get_active_window(self) -> UIElement | None:
        return self.desktop.children[0]

    def find(
        self,
        role: str | None = None,
        name: str | None = None,
    ) -> list[UIElement]:

        result = []

        def visit(element: UIElement):
            if (
                (role is None or element.role == role)
                and
                (name is None or element.name == name)
            ):
                result.append(element)

            for child in element.children:
                visit(child)

        visit(self.desktop)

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

    def scroll(self, direction: str, amount: int) -> None:
        print(f"[FAKE] Scrolled: {amount} with Direction: {direction}")


    def hotkey(self, *keys: str) -> None:
        print(f"[FAKE] Hotkey: {' + '.join(keys)}")

    def click_at(self, x: int, y: int) -> None:
        print(f"[FAKE] Clicked at ({x}, {y})")

    def type_focused(self, text: str) -> None:
        print(f"[FAKE] Typed focused: '{text}'")
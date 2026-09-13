from .controller import DesktopController


class ComputerTools:

    def __init__(self, desktop: DesktopController):
        self.desktop = desktop

    def find(
        self,
        role: str | None = None,
        name: str | None = None,
    ) -> list[dict]:

        elements = self.desktop.find(
            role=role,
            name=name,
        )

        return [
            element.to_dict()
            for element in elements
        ]

    def click(self, element_id: str) -> str:

        element = self.desktop.find_by_id(element_id)

        if element is None:
            return f"Element '{element_id}' not found."

        self.desktop.click(element)

        return f"Clicked '{element.name}'."

    def type(
        self,
        element_id: str,
        text: str,
    ) -> str:

        elements = self.desktop.find()

        element = next(
            (
                element
                for element in elements
                if element.id == element_id
            ),
            None,
        )

        if element is None:
            return f"Element '{element_id}' not found."

        self.desktop.type_text(element, text)

        return f"Typed text into '{element.name}'."

    def press(self, key: str) -> str:

        self.desktop.press(key)

        return f"Pressed '{key}'."
    
    def scroll(self, direction: str, amount: int) -> str:
        """
        Scroll the current application interface.

        Args:
            amount: Positive values scroll up, negative values scroll down.
        """
        self.desktop.scroll(direction, amount)
        return f"Scrolled {amount} with Direction: {direction}."        


    def hotkey(self, *keys: str) -> str:
        """
        Press multiple keyboard keys simultaneously.

        Args:
            keys: Keys to press together, such as CTRL and C.
        """
        self.desktop.hotkey(*keys)
        return f"Pressed hotkey: {' + '.join(keys)}."

    def click_at(self, x: int, y: int) -> str:
        self.desktop.click_at(x, y)
        return f"Clicked at ({x}, {y})."

    def inspect(self, prompt: str) -> str:
        """
        Capture the screen and answer a question about what is visible.
        """
        framed = (
            "You are looking at a screenshot of the user's desktop.\n"
            "Answer clearly and specifically based only on what is visible.\n"
            "If the user mentions a function, UI element, error, or selection, "
            "focus on that.\n\n"
            f"User request: {prompt}"
        )
        return self.desktop.inspect_screen(framed)
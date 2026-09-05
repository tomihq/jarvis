from abc import ABC, abstractmethod
from .models import UIElement


class UIProvider(ABC):

    @abstractmethod
    def get_desktop(self) -> UIElement:
        raise NotImplementedError

    @abstractmethod
    def get_active_window(self) -> UIElement | None:
        raise NotImplementedError

    @abstractmethod
    def find(
        self,
        role: str | None = None,
        name: str | None = None,
    ) -> list[UIElement]:
        raise NotImplementedError

    @abstractmethod
    def click(self, element: UIElement) -> None:
        raise NotImplementedError

    @abstractmethod
    def type_text(
        self,
        element: UIElement,
        text: str,
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    def press(self, key: str) -> None:
        raise NotImplementedError

    @abstractmethod
    def scroll(self, direction: str, amount: int) -> None:
        raise NotImplementedError

    @abstractmethod
    def hotkey(self, *keys: str) -> None:
        raise NotImplementedError
    
    @abstractmethod
    def click_at(self, x: int, y: int) -> None:
        raise NotImplementedError
    
    @abstractmethod
    def type_focused(self, text: str) -> None:
        raise NotImplementedError
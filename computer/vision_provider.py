from abc import ABC, abstractmethod


class VisionProvider(ABC):

    @abstractmethod
    def inspect_screen(self, prompt: str) -> str:
        raise NotImplementedError
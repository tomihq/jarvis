from dataclasses import dataclass, field


@dataclass
class UIElement:
    id: str
    role: str
    name: str | None = None

    enabled: bool = True
    visible: bool = True
    focused: bool = False

    bounds: tuple[int, int, int, int] | None = None
    value: str | None = None

    children: list["UIElement"] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "role": self.role,
            "name": self.name,
            "enabled": self.enabled,
            "visible": self.visible,
            "focused": self.focused,
            "value": self.value,
        }
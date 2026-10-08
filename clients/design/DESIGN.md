# Jarvis terminal design system

Shared visual language for Go CLIs under `clients/` (`jarvis-chat`, `jarvis-setup`).

Import:

```go
import "github.com/tomihq/jarvis/clients/design"
```

Local modules use:

```go
replace github.com/tomihq/jarvis/clients/design => ../design
```

## Principles

- **Foreground first** — no full-screen background fills (IDE terminals often look broken).
- **Same masthead** — `design.RenderBrand(width, compact, tag)`.
- **HUD palette** — keep tokens in sync with `features/ui/static/style.css`.
- **One source of styles** — do not redefine cyan / muted / panels in each client.

## Palette

| Token        | Hex       | Use                          |
|--------------|-----------|------------------------------|
| `Cyan`       | `#4FD2FF` | Labels, borders, selection   |
| `CyanBright` | `#9AEEFF` | Brand, success, activity     |
| `Blue`       | `#3D8BFF` | Prompt box, tags             |
| `Ink`        | `#D6EFFF` | Body text                    |
| `Muted`      | `#7AA3C4` | Hints, subtitles, idle       |
| `Err`        | `#FF7A93` | Errors / warnings            |
| `OnCyan`     | `#021018` | Text on cyan pills           |

## Styles (`theme.go`)

`Brand`, `Sub`, `Label`, `Meta`, `Body`, `UserRole`, `JarvisRole`, `UserBody`, `JarvisBody`, `Sys`, `Activity`, `Error`, `Success`, `Hint`, `Selected`, `Tag`, `PillOn`, `PillOff`, `Panel`, `PromptBox`.

## Layout helpers

| Helper | Role |
|--------|------|
| `RenderBrand(w, compact, tag)` | `═══ J.A.R.V.I.S ═══` + tag (`DIALOGUE // TERMINAL`, `SETUP // CONFIG`) |
| `RenderRule(w)` | Thin separator |
| `RenderFooterHint(w, text)` | Centered key-binding hint |
| `OkLine` / `ErrLine` / `InfoLine` | Non-TUI stdout |
| `FormatCapLine` / `RenderCapLine` | Capability status |
| `CursorPrefix` / `TaggedLabel` | Select lists |
| `SpinnerFrame` | Activity pulse |

## Adding a new CLI screen

1. Use `RenderBrand` + `RenderRule` at the top.
2. Put interactive content in `Panel` when it is a list or card.
3. End with `RenderFooterHint` using the chat cadence: `↑/↓ navigate  ·  enter select  ·  esc quit`.
4. Prefer `design.*` styles over new `lipgloss.NewStyle()` colors.

## Setup worker protocol (Go owns the terminal)

`bin/jarvis` never hands the terminal to Python during install/config.

Python runs as a child with `--events` / `JARVIS_SETUP_EVENTS=1` and emits **NDJSON** on stdout:

```json
{"event":"phase_started","id":"core_deps","label":"Core dependencies"}
{"event":"progress","id":"core_deps","value":0.25,"message":"Downloading torch…","eta_seconds":90}
{"event":"log","level":"info","message":"Downloading …"}
{"event":"status","message":"Almost done…"}
{"event":"phase_completed","id":"core_deps"}
{"event":"phase_failed","id":"core_deps","message":"…"}
{"event":"done","ok":true}
```

Rules:

- Go renders progress UI (Bubble Tea); Python has no interactive UI in this mode.
- Child stdin is not the TTY; pip/apt stdout is captured and filtered into `log`/`status` events.
- Esc in the progress UI cancels the process group.

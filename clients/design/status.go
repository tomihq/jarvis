package design

import (
	"fmt"
	"strings"
)

// Mark returns ✓ / ○ for enabled-style status lines.
func Mark(on bool) string {
	if on {
		return "✓"
	}
	return "○"
}

// FormatCapLine formats plain "✓ Chat" / "○ Voice" (safe inside other layouts).
func FormatCapLine(name string, enabled bool) string {
	return fmt.Sprintf("%s %s", Mark(enabled), name)
}

// RenderCapLine is FormatCapLine with terminal colors applied.
func RenderCapLine(name string, enabled bool) string {
	plain := FormatCapLine(name, enabled)
	if enabled {
		return Success.Render(plain)
	}
	return Meta.Render(plain)
}

// OkLine styles a success message (optional leading check).
func OkLine(text string) string {
	return Success.Render("✓  " + text)
}

// ErrLine styles an error message.
func ErrLine(text string) string {
	return Error.Render("✗  " + text)
}

// WarnLine styles a warning.
func WarnLine(text string) string {
	return Error.Render("⚠  " + text)
}

// InfoLine styles muted secondary copy.
func InfoLine(text string) string {
	return Sub.Render(text)
}

// DimKeyValue formats "  key:  value" help rows.
func DimKeyValue(key, value string) string {
	pad := 24
	if len(key) >= pad {
		return "  " + Label.Render(key) + "  " + Body.Render(value)
	}
	return "  " + Label.Render(key) + strings.Repeat(" ", pad-len(key)) + Body.Render(value)
}

// SectionTitle is a cyan label for non-TUI sections.
func SectionTitle(text string) string {
	return Label.Render(text)
}

// SpinnerFrame returns a HUD-style spinner glyph for pulse index n.
func SpinnerFrame(n int) string {
	frames := []string{"◐", "◓", "◑", "◒"}
	if n < 0 {
		n = 0
	}
	return frames[n%len(frames)]
}

// Pill renders an on/off status chip.
func Pill(label string, on bool) string {
	if on {
		return PillOn.Render(label)
	}
	return PillOff.Render(label)
}

// TaggedLabel is "Label" plus an optional pill tag (e.g. Recommended).
func TaggedLabel(label, tag string, selected bool) string {
	style := Body
	if selected {
		style = Selected
	}
	out := style.Render(label)
	if tag != "" {
		out += "  " + PillOn.Render(tag)
	}
	return out
}

// CursorPrefix is "❯ " when selected, else two spaces.
func CursorPrefix(selected bool) string {
	if selected {
		return Selected.Render("❯ ")
	}
	return "  "
}

// FormatBulletList renders indented muted bullets.
func FormatBulletList(items []string) string {
	var b strings.Builder
	for _, item := range items {
		b.WriteString("  ")
		b.WriteString(Meta.Render("•"))
		b.WriteString(" ")
		b.WriteString(Body.Render(item))
		b.WriteString("\n")
	}
	return b.String()
}

// Printf helpers for plain stdout (non-Bubble Tea).
func PrintOk(text string)   { fmt.Println(OkLine(text)) }
func PrintErr(text string)  { fmt.Println(ErrLine(text)) }
func PrintInfo(text string) { fmt.Println(InfoLine(text)) }

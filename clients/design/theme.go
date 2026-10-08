// Package design is the shared terminal design system for Jarvis CLIs
// (jarvis-chat, jarvis-setup). Palette matches the HUD
// (features/ui/static/style.css) — foreground-first; avoid full-screen
// backgrounds (many IDE terminals render them as empty black boxes).
package design

import "github.com/charmbracelet/lipgloss"

// Palette — keep in sync with features/ui/static/style.css and HUD tokens.
const (
	Cyan       = "#4FD2FF"
	CyanBright = "#9AEEFF"
	Blue       = "#3D8BFF"
	Ink        = "#D6EFFF"
	Muted      = "#7AA3C4"
	Err        = "#FF7A93"
	OnCyan     = "#021018"
	White      = "#FFFFFF"
)

// Shared lipgloss styles. Prefer these over ad-hoc colors in clients.
var (
	Brand = lipgloss.NewStyle().
		Bold(true).
		Foreground(lipgloss.Color(CyanBright))

	Sub = lipgloss.NewStyle().
		Foreground(lipgloss.Color(Muted))

	Label = lipgloss.NewStyle().
		Foreground(lipgloss.Color(Cyan)).
		Bold(true)

	Meta = lipgloss.NewStyle().
		Foreground(lipgloss.Color(Muted))

	Body = lipgloss.NewStyle().
		Foreground(lipgloss.Color(Ink))

	UserRole = lipgloss.NewStyle().
		Bold(true).
		Foreground(lipgloss.Color(White))

	JarvisRole = lipgloss.NewStyle().
		Bold(true).
		Foreground(lipgloss.Color(CyanBright))

	UserBody = lipgloss.NewStyle().
		Foreground(lipgloss.Color(Ink))

	JarvisBody = lipgloss.NewStyle().
		Foreground(lipgloss.Color(Cyan))

	Sys = lipgloss.NewStyle().
		Foreground(lipgloss.Color(Muted)).
		Italic(true)

	Activity = lipgloss.NewStyle().
		Foreground(lipgloss.Color(CyanBright)).
		Bold(true)

	Error = lipgloss.NewStyle().
		Foreground(lipgloss.Color(Err)).
		Bold(true)

	Success = lipgloss.NewStyle().
		Foreground(lipgloss.Color(CyanBright)).
		Bold(true)

	Hint = lipgloss.NewStyle().
		Foreground(lipgloss.Color(Muted))

	Selected = lipgloss.NewStyle().
		Bold(true).
		Foreground(lipgloss.Color(Cyan))

	Tag = lipgloss.NewStyle().
		Foreground(lipgloss.Color(Blue))

	PillOn = lipgloss.NewStyle().
		Foreground(lipgloss.Color(OnCyan)).
		Background(lipgloss.Color(Cyan)).
		Bold(true).
		Padding(0, 1)

	PillOff = lipgloss.NewStyle().
		Foreground(lipgloss.Color(Cyan)).
		Bold(true).
		Padding(0, 1)

	Panel = lipgloss.NewStyle().
		Border(lipgloss.RoundedBorder()).
		BorderForeground(lipgloss.Color(Cyan)).
		Padding(0, 1)

	PromptBox = lipgloss.NewStyle().
		Border(lipgloss.RoundedBorder()).
		BorderForeground(lipgloss.Color(Blue)).
		Padding(0, 1)
)

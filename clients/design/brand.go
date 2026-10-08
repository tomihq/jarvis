package design

import (
	"strings"

	"github.com/charmbracelet/lipgloss"
)

// RenderBrand draws the J.A.R.V.I.S masthead used by terminal clients.
// tag is a short context line (e.g. "DIALOGUE // TERMINAL", "SETUP // CONFIG").
func RenderBrand(width int, compact bool, tag string) string {
	if width < 1 {
		width = 40
	}
	if tag == "" {
		tag = "TERMINAL"
	}
	if !compact && width >= 48 {
		top := Brand.Width(width).Align(lipgloss.Center).Render("═══  J.A.R.V.I.S  ═══")
		sub := Sub.Width(width).Align(lipgloss.Center).Render(
			"Just A Rather Very Intelligent System",
		)
		tagLine := Label.Width(width).Align(lipgloss.Center).Render(tag)
		return top + "\n" + sub + "\n" + tagLine
	}
	line := Brand.Bold(true).Render("J.A.R.V.I.S")
	rest := Sub.Render("  ·  " + strings.ToLower(strings.ReplaceAll(tag, " // ", " · ")))
	return lipgloss.NewStyle().Width(width).Render(line + rest)
}

// RenderFooterHint centers a muted hint row (key bindings, etc.).
func RenderFooterHint(width int, text string) string {
	if width < 1 {
		width = 40
	}
	return Hint.Width(width).Align(lipgloss.Center).Render(text)
}

// RenderRule is a thin cyan separator.
func RenderRule(width int) string {
	if width < 8 {
		width = 8
	}
	return Meta.Render(strings.Repeat("─", width))
}

package main

import (
	"fmt"
	"strings"
	"time"

	"github.com/charmbracelet/bubbles/textinput"
	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
)

// HUD palette (features/ui/static/style.css) — foreground only.
// Avoid painting full-screen backgrounds: many IDE terminals make that
// look like an empty black box.
const (
	colCyan       = "#4FD2FF"
	colCyanBright = "#9AEEFF"
	colBlue       = "#3D8BFF"
	colInk        = "#D6EFFF"
	colMuted      = "#7AA3C4"
	colErr        = "#FF7A93"
)

var (
	styleBrand = lipgloss.NewStyle().
			Bold(true).
			Foreground(lipgloss.Color(colCyanBright))

	styleSub = lipgloss.NewStyle().
			Foreground(lipgloss.Color(colMuted))

	styleLabel = lipgloss.NewStyle().
			Foreground(lipgloss.Color(colCyan)).
			Bold(true)

	styleMeta = lipgloss.NewStyle().
			Foreground(lipgloss.Color(colMuted))

	styleUserRole = lipgloss.NewStyle().
			Bold(true).
			Foreground(lipgloss.Color("#FFFFFF"))

	styleJarvisRole = lipgloss.NewStyle().
			Bold(true).
			Foreground(lipgloss.Color(colCyanBright))

	styleUserBody = lipgloss.NewStyle().
			Foreground(lipgloss.Color(colInk))

	styleJarvisBody = lipgloss.NewStyle().
			Foreground(lipgloss.Color(colCyan))

	styleSys = lipgloss.NewStyle().
			Foreground(lipgloss.Color(colMuted)).
			Italic(true)

	styleActivity = lipgloss.NewStyle().
			Foreground(lipgloss.Color(colCyanBright)).
			Bold(true)

	styleErr = lipgloss.NewStyle().
			Foreground(lipgloss.Color(colErr)).
			Bold(true)

	styleHint = lipgloss.NewStyle().
			Foreground(lipgloss.Color(colMuted))

	stylePillOn = lipgloss.NewStyle().
			Foreground(lipgloss.Color("#021018")).
			Background(lipgloss.Color(colCyan)).
			Bold(true).
			Padding(0, 1)

	stylePillOff = lipgloss.NewStyle().
			Foreground(lipgloss.Color(colCyan)).
			Bold(true).
			Padding(0, 1)

	stylePanel = lipgloss.NewStyle().
			Border(lipgloss.RoundedBorder()).
			BorderForeground(lipgloss.Color(colCyan)).
			Padding(0, 1)

	stylePromptBox = lipgloss.NewStyle().
			Border(lipgloss.RoundedBorder()).
			BorderForeground(lipgloss.Color(colBlue)).
			Padding(0, 1)
)

func styleTextInput(ti *textinput.Model) {
	ti.Prompt = styleBrand.Render("▸ ")
	ti.PromptStyle = lipgloss.NewStyle().Foreground(lipgloss.Color(colCyanBright))
	ti.TextStyle = lipgloss.NewStyle().Foreground(lipgloss.Color(colInk))
	ti.Placeholder = "Speak your mind…  (or / for commands)"
	ti.PlaceholderStyle = lipgloss.NewStyle().
		Foreground(lipgloss.Color(colMuted)).
		Italic(true)
	ti.Cursor.Style = lipgloss.NewStyle().Foreground(lipgloss.Color(colCyanBright))
}

// layoutHeights returns how many rows the chrome needs and the feed body.
func layoutHeights(termH, termW int, compact bool) (chrome int, feed int) {
	// brand(1) + sub(0-1) + status(1) + rule(1) + activity(1) + gaps(~3)
	// + prompt box(~3) + footer(1)
	chrome = 12
	if compact {
		chrome = 9
	}
	if termW < 40 {
		chrome = 8
	}
	feed = termH - chrome
	if feed < 3 {
		feed = 3
	}
	return chrome, feed
}

func renderBrand(width int, compact bool) string {
	if width < 1 {
		width = 40
	}
	if !compact && width >= 48 {
		// Wide: stacked brand block (still short — no giant ASCII).
		top := styleBrand.Width(width).Align(lipgloss.Center).Render("═══  J.A.R.V.I.S  ═══")
		sub := styleSub.Width(width).Align(lipgloss.Center).Render(
			"Just A Rather Very Intelligent System",
		)
		tag := styleLabel.Width(width).Align(lipgloss.Center).Render(
			"DIALOGUE // TERMINAL",
		)
		return top + "\n" + sub + "\n" + tag
	}
	// Compact / narrow: one loud line that always fits.
	line := styleBrand.Bold(true).Render("J.A.R.V.I.S")
	rest := styleSub.Render("  ·  dialogue terminal")
	return lipgloss.NewStyle().Width(width).Render(line + rest)
}

func renderStatusBar(width int, m model) string {
	sess := stylePillOff.Render("STANDBY")
	if m.sessionOn {
		sess = stylePillOn.Render(" LIVE ")
	}
	mode := strings.ToUpper(m.mode)
	if mode == "" || mode == "?" {
		mode = "…"
	}
	state := strings.ToUpper(m.state)
	if state == "" {
		state = "—"
	}
	left := lipgloss.JoinHorizontal(lipgloss.Center,
		sess,
		"  ",
		styleLabel.Render("MODE"),
		" ",
		styleMeta.Render(mode),
		"  ",
		styleLabel.Render("STATE"),
		" ",
		styleMeta.Render(state),
	)
	link := "UPLINK"
	if m.client == nil || m.state == "dead" {
		link = "NO LINK"
	}
	right := styleMeta.Render(link)
	gap := width - lipgloss.Width(left) - lipgloss.Width(right)
	if gap < 1 {
		return lipgloss.NewStyle().Width(width).MaxWidth(width).Render(left)
	}
	return left + strings.Repeat(" ", gap) + right
}

func renderActivity(m model) string {
	if m.err != "" {
		return styleErr.Render("⚠  " + m.err)
	}
	if m.activity != "" {
		return styleActivity.Render(fmt.Sprintf("%s  %s", spinnerFrame(m.pulse), m.activity))
	}
	if !m.sessionOn {
		return styleSub.Render("○  Type anything — I'll wake up for you")
	}
	return styleSub.Render("○  Online. Your move.")
}

func spinnerFrame(n int) string {
	frames := []string{"◐", "◓", "◑", "◒"}
	if n < 0 {
		n = 0
	}
	return frames[n%len(frames)]
}

func renderFeedPanel(width, height int, body string, empty bool) string {
	if width < 10 {
		width = 10
	}
	if height < 3 {
		height = 3
	}
	innerW := width - 4
	if innerW < 8 {
		innerW = 8
	}
	inner := body
	if empty {
		inner = emptyFeed(innerW, height-2)
	}
	// Height includes border rows.
	return stylePanel.Width(width).Height(height).Render(inner)
}

func emptyFeed(width, height int) string {
	msg := []string{
		styleLabel.Width(width).Align(lipgloss.Center).Render("awaiting signal"),
		"",
		styleBrand.Width(width).Align(lipgloss.Center).Render("Ask me anything."),
		styleSub.Width(width).Align(lipgloss.Center).Render("Reminders · music · plans · whatever's next."),
	}
	// Pad so the panel doesn't look like a collapsed slit.
	pad := height - len(msg) - 1
	if pad < 0 {
		pad = 0
	}
	top := pad / 2
	var lines []string
	for i := 0; i < top; i++ {
		lines = append(lines, "")
	}
	lines = append(lines, msg...)
	return strings.Join(lines, "\n")
}

func formatTranscript(lines []line, width int) string {
	if width < 16 {
		width = 16
	}
	var b strings.Builder
	for i, ln := range lines {
		if i > 0 {
			b.WriteString("\n")
		}
		switch ln.role {
		case "user":
			b.WriteString(styleUserRole.Render("YOU"))
			b.WriteString("\n")
			b.WriteString(styleUserBody.Width(width).Render(ln.text))
			b.WriteString("\n")
		case "assistant":
			b.WriteString(styleJarvisRole.Render("JARVIS"))
			b.WriteString("\n")
			body := ln.text
			if body == "" {
				body = "…"
			}
			b.WriteString(styleJarvisBody.Width(width).Render(body))
			b.WriteString("\n")
		default:
			b.WriteString(styleSys.Width(width).Render(ln.text))
			b.WriteString("\n")
		}
	}
	return b.String()
}

func renderPrompt(width int, inputView string) string {
	head := styleLabel.Render("TRANSMIT")
	return stylePromptBox.Width(width).Render(head + "\n" + inputView)
}

func renderFooter(width int) string {
	h := "enter send · / commands · tab complete · esc quit"
	return styleHint.Width(width).Align(lipgloss.Center).Render(h)
}

type pulseMsg time.Time

func pulseCmd() tea.Cmd {
	return tea.Tick(120*time.Millisecond, func(t time.Time) tea.Msg {
		return pulseMsg(t)
	})
}

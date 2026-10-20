package main

import (
	"fmt"
	"strings"
	"time"

	"github.com/charmbracelet/bubbles/textinput"
	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"

	"github.com/tomihq/jarvis/clients/design"
)

func styleTextInput(ti *textinput.Model) {
	ti.Prompt = design.Brand.Render("▸ ")
	ti.PromptStyle = lipgloss.NewStyle().Foreground(lipgloss.Color(design.CyanBright))
	ti.TextStyle = lipgloss.NewStyle().Foreground(lipgloss.Color(design.Ink))
	ti.Placeholder = "Speak your mind…  (or / for commands)"
	ti.PlaceholderStyle = lipgloss.NewStyle().
		Foreground(lipgloss.Color(design.Muted)).
		Italic(true)
	ti.Cursor.Style = lipgloss.NewStyle().Foreground(lipgloss.Color(design.CyanBright))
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
	return design.RenderBrand(width, compact, "DIALOGUE // TERMINAL")
}

func renderStatusBar(width int, m model) string {
	sess := design.PillOff.Render("STANDBY")
	if m.sessionOn {
		sess = design.PillOn.Render(" LIVE ")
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
		design.Label.Render("MODE"),
		" ",
		design.Meta.Render(mode),
		"  ",
		design.Label.Render("STATE"),
		" ",
		design.Meta.Render(state),
	)
	link := "UPLINK"
	if m.client == nil || m.state == "dead" {
		link = "NO LINK"
	}
	right := design.Meta.Render(link)
	gap := width - lipgloss.Width(left) - lipgloss.Width(right)
	if gap < 1 {
		return lipgloss.NewStyle().Width(width).MaxWidth(width).Render(left)
	}
	return left + strings.Repeat(" ", gap) + right
}

func renderActivity(m model) string {
	if m.err != "" {
		return design.Error.Render("⚠  " + m.err)
	}
	if m.activity != "" {
		return design.Activity.Render(fmt.Sprintf("%s  %s", design.SpinnerFrame(m.pulse), m.activity))
	}
	if !m.sessionOn {
		return design.Sub.Render("○  Type anything — I'll wake up for you")
	}
	return design.Sub.Render("○  Online. Your move.")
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
	return design.Panel.Width(width).Height(height).Render(inner)
}

func emptyFeed(width, height int) string {
	msg := []string{
		design.Label.Width(width).Align(lipgloss.Center).Render("awaiting signal"),
		"",
		design.Brand.Width(width).Align(lipgloss.Center).Render("Ask me anything."),
		design.Sub.Width(width).Align(lipgloss.Center).Render("Reminders · music · plans · whatever's next."),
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
			b.WriteString(design.UserRole.Render("YOU"))
			b.WriteString("\n")
			b.WriteString(design.UserBody.Width(width).Render(ln.text))
			b.WriteString("\n")
		case "assistant":
			b.WriteString(design.JarvisRole.Render("JARVIS"))
			b.WriteString("\n")
			body := ln.text
			if body == "" {
				body = "…"
			}
			b.WriteString(design.JarvisBody.Width(width).Render(body))
			b.WriteString("\n")
		default:
			b.WriteString(design.Sys.Width(width).Render(ln.text))
			b.WriteString("\n")
		}
	}
	return b.String()
}

func renderPrompt(width int, inputView string) string {
	head := design.Label.Render("TRANSMIT")
	return design.PromptBox.Width(width).Render(head + "\n" + inputView)
}

func renderFooter(width int, stoppable bool) string {
	hint := "enter send · / commands · tab complete · esc quit"
	if stoppable {
		hint = "STOP ctrl+s / ctrl+x · click the footer · enter sends the line · esc quit"
	}
	return design.RenderFooterHint(width, hint)
}

type pulseMsg time.Time

func pulseCmd() tea.Cmd {
	return tea.Tick(120*time.Millisecond, func(t time.Time) tea.Msg {
		return pulseMsg(t)
	})
}

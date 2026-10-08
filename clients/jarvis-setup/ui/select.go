package ui

import (
	"fmt"
	"strings"

	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
)

const (
	colCyanBright = "#9AEEFF"
	colCyan       = "#4FD2FF"
	colMuted      = "#7AA3C4"
	colInk        = "#D6EFFF"
	colAccent     = "#3D8BFF"
)

var (
	styleTitle = lipgloss.NewStyle().Bold(true).Foreground(lipgloss.Color(colCyanBright))
	styleBody  = lipgloss.NewStyle().Foreground(lipgloss.Color(colInk))
	styleMuted = lipgloss.NewStyle().Foreground(lipgloss.Color(colMuted))
	styleSel   = lipgloss.NewStyle().Bold(true).Foreground(lipgloss.Color(colCyan))
	styleHint  = lipgloss.NewStyle().Foreground(lipgloss.Color(colMuted))
	styleTag   = lipgloss.NewStyle().Foreground(lipgloss.Color(colAccent))
)

// Choice is one selectable row.
type Choice struct {
	ID          string
	Label       string
	Description string
	Tag         string // e.g. "Recommended"
}

// SelectResult is returned when the user confirms or quits.
type SelectResult struct {
	Choice Choice
	Quit   bool
}

type selectModel struct {
	title   string
	subtitle string
	choices []Choice
	cursor  int
	done    bool
	quit    bool
}

// RunSelect shows an interactive ↑/↓ list and returns the selection.
func RunSelect(title, subtitle string, choices []Choice) (SelectResult, error) {
	m := selectModel{
		title:    title,
		subtitle: subtitle,
		choices:  choices,
	}
	p := tea.NewProgram(m)
	final, err := p.Run()
	if err != nil {
		return SelectResult{Quit: true}, err
	}
	out := final.(selectModel)
	if out.quit || !out.done {
		return SelectResult{Quit: true}, nil
	}
	return SelectResult{Choice: out.choices[out.cursor]}, nil
}

func (m selectModel) Init() tea.Cmd { return nil }

func (m selectModel) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	switch msg := msg.(type) {
	case tea.KeyMsg:
		switch msg.String() {
		case "ctrl+c", "esc", "q":
			m.quit = true
			return m, tea.Quit
		case "up", "k":
			if m.cursor > 0 {
				m.cursor--
			}
		case "down", "j":
			if m.cursor < len(m.choices)-1 {
				m.cursor++
			}
		case "enter":
			m.done = true
			return m, tea.Quit
		}
	}
	return m, nil
}

func (m selectModel) View() string {
	var b strings.Builder
	b.WriteString("\n")
	b.WriteString(styleTitle.Render(m.title))
	b.WriteString("\n")
	if m.subtitle != "" {
		b.WriteString(styleMuted.Render(m.subtitle))
		b.WriteString("\n")
	}
	b.WriteString("\n")
	for i, c := range m.choices {
		cursor := "  "
		label := styleBody.Render(c.Label)
		if i == m.cursor {
			cursor = styleSel.Render("❯ ")
			label = styleSel.Render(c.Label)
		}
		line := cursor + label
		if c.Tag != "" {
			line += "  " + styleTag.Render(c.Tag)
		}
		b.WriteString(line)
		b.WriteString("\n")
		if c.Description != "" && i == m.cursor {
			b.WriteString("    " + styleMuted.Render(c.Description))
			b.WriteString("\n")
		}
	}
	b.WriteString("\n")
	b.WriteString(styleHint.Render("↑/↓ Navigate   Enter Select   Esc Quit"))
	b.WriteString("\n")
	return b.String()
}

// ConfirmYesNo is a two-option select (primary / cancel).
func ConfirmYesNo(title, subtitle, yesLabel, noLabel string) (bool, bool, error) {
	res, err := RunSelect(title, subtitle, []Choice{
		{ID: "yes", Label: yesLabel},
		{ID: "no", Label: noLabel},
	})
	if err != nil {
		return false, true, err
	}
	if res.Quit {
		return false, true, nil
	}
	return res.Choice.ID == "yes", false, nil
}

// Mark returns ✓ or ○ for enabled state display.
func Mark(on bool) string {
	if on {
		return "✓"
	}
	return "○"
}

// FormatCapLine formats "✓ Chat" style status.
func FormatCapLine(name string, enabled bool) string {
	return fmt.Sprintf("%s %s", Mark(enabled), name)
}

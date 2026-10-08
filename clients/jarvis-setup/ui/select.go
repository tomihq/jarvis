package ui

import (
	"strings"

	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"

	"github.com/tomihq/jarvis/clients/design"
)

const (
	minContentWidth     = 40 // narrowest readable column
	maxContentWidth     = 72 // widest column; extra terminal space stays unused
	defaultContentWidth = 56 // until the terminal reports its size
	compactContentWidth = 48 // below this, the masthead is one line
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
	title    string
	subtitle string
	tag      string
	choices  []Choice
	cursor   int
	width    int
	done     bool
	quit     bool
}

// RunSelect shows an interactive ↑/↓ list styled like jarvis-chat.
func RunSelect(title, subtitle string, choices []Choice) (SelectResult, error) {
	return RunSelectTagged(title, subtitle, "SETUP // CONFIG", choices)
}

// RunSelectTagged is RunSelect with a custom brand tag line.
func RunSelectTagged(title, subtitle, tag string, choices []Choice) (SelectResult, error) {
	m := selectModel{
		title:    title,
		subtitle: subtitle,
		tag:      tag,
		choices:  choices,
		width:    defaultContentWidth,
	}
	p := tea.NewProgram(m, tea.WithAltScreen())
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
	case tea.WindowSizeMsg:
		m.width = clampContentWidth(msg.Width)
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
	w := clampContentWidth(m.width)

	var b strings.Builder
	compact := w < compactContentWidth
	b.WriteString(design.RenderBrand(w, compact, m.tag))
	b.WriteString("\n")
	b.WriteString(design.RenderRule(w))
	b.WriteString("\n\n")

	b.WriteString(design.Label.Render(strings.ToUpper(m.title)))
	b.WriteString("\n")
	if m.subtitle != "" {
		// Multi-line subtitles (status blocks) stay readable.
		for _, line := range strings.Split(m.subtitle, "\n") {
			b.WriteString(design.Sub.Width(w).Render(line))
			b.WriteString("\n")
		}
	}
	b.WriteString("\n")

	var list strings.Builder
	for i, c := range m.choices {
		selected := i == m.cursor
		list.WriteString(design.CursorPrefix(selected))
		list.WriteString(design.TaggedLabel(c.Label, c.Tag, selected))
		list.WriteString("\n")
		if c.Description != "" && selected {
			list.WriteString("    ")
			list.WriteString(design.Sub.Render(c.Description))
			list.WriteString("\n")
		}
		if i < len(m.choices)-1 {
			list.WriteString("\n")
		}
	}

	b.WriteString(design.Panel.Width(w).Render(list.String()))
	b.WriteString("\n\n")
	b.WriteString(design.RenderFooterHint(w, "↑/↓ navigate  ·  enter select  ·  esc quit"))
	b.WriteString("\n")

	frame := lipgloss.NewStyle().Width(w).Render(b.String())
	return frame
}

func clampContentWidth(w int) int {
	if w > maxContentWidth {
		return maxContentWidth
	}
	if w < minContentWidth {
		return minContentWidth
	}
	return w
}

// ConfirmYesNo is a two-option select (primary / cancel).
func ConfirmYesNo(title, subtitle, yesLabel, noLabel string) (bool, bool, error) {
	res, err := RunSelectTagged(title, subtitle, "SETUP // CONFIG", []Choice{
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
	return design.Mark(on)
}

// FormatCapLine formats a styled "✓ Chat" status line.
func FormatCapLine(name string, enabled bool) string {
	return design.FormatCapLine(name, enabled)
}

// PrintOk / PrintErr / PrintInfo for non-TUI stdout.
func PrintOk(text string)   { design.PrintOk(text) }
func PrintErr(text string)  { design.PrintErr(text) }
func PrintInfo(text string) { design.PrintInfo(text) }

// KeyValue formats a dim help row.
func KeyValue(key, value string) string {
	return design.DimKeyValue(key, value)
}

// Section formats a cyan section label.
func Section(text string) string {
	return design.SectionTitle(text)
}

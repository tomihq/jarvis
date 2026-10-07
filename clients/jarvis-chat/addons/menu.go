package addons

import (
	"strconv"
	"strings"

	"github.com/charmbracelet/lipgloss"
)

const menuMaxVisible = 6

// Menu is the Claude/Cursor-style slash autocomplete popup.
type Menu struct {
	Open        bool
	Query       string
	Index       int
	Items       []Addon
	forceClosed bool
	closedAt    string // input value when Esc hid the menu
}

// Sync refreshes the menu from the current prompt value.
func (m *Menu) Sync(value string, reg *Registry) {
	if !strings.HasPrefix(value, "/") {
		m.Open = false
		m.forceClosed = false
		m.closedAt = ""
		m.Query = ""
		m.Items = nil
		m.Index = 0
		return
	}
	if m.forceClosed && value == m.closedAt {
		m.Open = false
		return
	}
	if m.forceClosed && value != m.closedAt {
		m.forceClosed = false
		m.closedAt = ""
	}

	rest := value[1:]
	// Once the user types args ("/mode both"), hide the name picker.
	if strings.Contains(rest, " ") {
		m.Open = false
		m.Query = rest
		m.Items = nil
		return
	}

	m.Query = rest
	m.Items = reg.Filter(rest)
	m.Open = len(m.Items) > 0
	if m.Index < 0 {
		m.Index = 0
	}
	if m.Index >= len(m.Items) {
		m.Index = len(m.Items) - 1
	}
	if m.Index < 0 {
		m.Index = 0
	}
}

// Visible reports whether the popup should draw.
func (m *Menu) Visible() bool {
	return m.Open && len(m.Items) > 0
}

// HeightEstimate is rows the host should reserve above the prompt.
func (m *Menu) HeightEstimate() int {
	if !m.Visible() {
		return 0
	}
	n := len(m.Items)
	if n > menuMaxVisible {
		n = menuMaxVisible
	}
	// border(2) + hint(1) + rows + optional overflow line
	h := 3 + n
	if len(m.Items) > menuMaxVisible {
		h++
	}
	return h
}

// Move shifts the highlight by delta (wraps).
func (m *Menu) Move(delta int) {
	if !m.Visible() {
		return
	}
	n := len(m.Items)
	m.Index = (m.Index + delta%n + n) % n
}

// Selected returns the highlighted addon.
func (m *Menu) Selected() (Addon, bool) {
	if !m.Visible() {
		return Addon{}, false
	}
	return m.Items[m.Index], true
}

// CompleteValue returns the prompt string for the selection.
func (m *Menu) CompleteValue() string {
	sel, ok := m.Selected()
	if !ok {
		return ""
	}
	if sel.NeedsArg {
		return "/" + sel.Name + " "
	}
	return "/" + sel.Name
}

// Dismiss hides the menu until the input changes (Esc).
func (m *Menu) Dismiss(currentValue string) {
	m.Open = false
	m.forceClosed = true
	m.closedAt = currentValue
}

// Render draws the autocomplete list (empty string when hidden).
func RenderMenu(m Menu, width int) string {
	if !m.Visible() {
		return ""
	}
	if width < 24 {
		width = 24
	}

	selStyle := lipgloss.NewStyle().
		Foreground(lipgloss.Color("#021018")).
		Background(lipgloss.Color("#4FD2FF")).
		Bold(true)

	nameStyle := lipgloss.NewStyle().
		Foreground(lipgloss.Color("#9AEEFF")).
		Bold(true)

	sumStyle := lipgloss.NewStyle().
		Foreground(lipgloss.Color("#7AA3C4"))

	box := lipgloss.NewStyle().
		Border(lipgloss.RoundedBorder()).
		BorderForeground(lipgloss.Color("#3D8BFF")).
		Padding(0, 1).
		Width(width)

	start := 0
	if m.Index >= menuMaxVisible {
		start = m.Index - menuMaxVisible + 1
	}
	end := start + menuMaxVisible
	if end > len(m.Items) {
		end = len(m.Items)
	}

	var lines []string
	lines = append(lines, sumStyle.Render("commands  ↑↓  tab complete  enter run  esc"))
	for i := start; i < end; i++ {
		a := m.Items[i]
		label := "/" + a.Name
		pad := 14 - len(label)
		if pad < 1 {
			pad = 1
		}
		row := label + strings.Repeat(" ", pad) + a.Summary
		if len(row) > width-4 {
			row = row[:width-5] + "…"
		}
		if i == m.Index {
			lines = append(lines, selStyle.Width(width-4).Render("▸ "+row))
		} else {
			lines = append(lines,
				nameStyle.Render("/"+a.Name)+
					strings.Repeat(" ", pad)+
					sumStyle.Render(a.Summary),
			)
		}
	}
	if len(m.Items) > menuMaxVisible {
		lines = append(lines, sumStyle.Render(
			strings.Repeat(" ", 2)+"… "+strconv.Itoa(len(m.Items))+" matches",
		))
	}
	return box.Render(strings.Join(lines, "\n"))
}

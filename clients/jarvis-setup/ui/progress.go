package ui

import (
	"context"
	"fmt"
	"strings"
	"time"

	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"

	"github.com/tomihq/jarvis/clients/design"
	"github.com/tomihq/jarvis/clients/jarvis-setup/runner"
)

const maxLogLines = 6

type phaseRow struct {
	ID     string
	Label  string
	State  string // pending | running | done | failed
	Value  float64
	Detail string
}

type progressModel struct {
	title   string
	tag     string
	width   int
	pulse   int
	phases  []phaseRow
	status  string
	logs    []string
	errMsg  string
	doneOK  bool
	finished bool
	quit    bool
	cancel  context.CancelFunc
}

type workerEventMsg runner.Event
type workerDoneMsg struct {
	res runner.WorkerResult
}
type tickMsg time.Time
type autoQuitMsg struct{}

// RunSetupPhase owns the terminal while a Python setup worker runs.
func RunSetupPhase(root, phase, title string, extra ...string) error {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	m := progressModel{
		title:  title,
		tag:    "SETUP // INSTALL",
		width:  56,
		cancel: cancel,
		status: "Starting…",
	}

	evCh := make(chan runner.Event, 64)
	resCh := make(chan runner.WorkerResult, 1)

	go func() {
		res := runner.RunSetupWorker(ctx, root, phase, extra, func(ev runner.Event) {
			select {
			case evCh <- ev:
			case <-ctx.Done():
			}
		})
		resCh <- res
	}()

	p := tea.NewProgram(m, tea.WithAltScreen())
	go func() {
		for {
			select {
			case ev, ok := <-evCh:
				if !ok {
					return
				}
				p.Send(workerEventMsg(ev))
			case res := <-resCh:
				p.Send(workerDoneMsg{res: res})
				return
			case <-ctx.Done():
				return
			}
		}
	}()

	final, err := p.Run()
	if err != nil {
		cancel()
		return err
	}
	out := final.(progressModel)
	if out.quit && !out.finished {
		return fmt.Errorf("cancelled")
	}
	if out.errMsg != "" {
		return fmt.Errorf("%s", out.errMsg)
	}
	if !out.doneOK {
		return fmt.Errorf("setup %s failed", phase)
	}
	return nil
}

func (m progressModel) Init() tea.Cmd {
	return tea.Tick(120*time.Millisecond, func(t time.Time) tea.Msg { return tickMsg(t) })
}

func (m progressModel) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	switch msg := msg.(type) {
	case tea.WindowSizeMsg:
		m.width = msg.Width
		if m.width > 72 {
			m.width = 72
		}
		if m.width < 40 {
			m.width = 40
		}
	case tickMsg:
		if !m.finished {
			m.pulse++
			return m, tea.Tick(120*time.Millisecond, func(t time.Time) tea.Msg { return tickMsg(t) })
		}
	case tea.KeyMsg:
		switch msg.String() {
		case "ctrl+c", "esc", "q":
			if !m.finished {
				m.status = "Cancelling…"
				if m.cancel != nil {
					m.cancel()
				}
				m.quit = true
			} else {
				return m, tea.Quit
			}
		case "enter":
			if m.finished {
				return m, tea.Quit
			}
		}
	case workerEventMsg:
		m.applyEvent(runner.Event(msg))
	case workerDoneMsg:
		m.finished = true
		if msg.res.OK {
			m.doneOK = true
			if m.status == "" || m.status == "Starting…" || m.status == "Cancelling…" {
				m.status = "Complete"
			}
			// Mark any still-running phases done.
			for i := range m.phases {
				if m.phases[i].State == "running" || m.phases[i].State == "pending" {
					m.phases[i].State = "done"
					m.phases[i].Value = 1
				}
			}
		} else {
			m.doneOK = false
			if msg.res.Message == "cancelled" || m.quit {
				m.errMsg = "cancelled"
				m.status = "Cancelled"
			} else if m.errMsg == "" {
				m.errMsg = msg.res.Message
				if m.errMsg == "" {
					m.errMsg = "setup failed"
				}
				m.status = "Failed"
			}
		}
		// Auto-quit on success after a brief moment so the wizard continues.
		if m.doneOK {
			return m, tea.Tick(450*time.Millisecond, func(t time.Time) tea.Msg {
				return autoQuitMsg{}
			})
		}
	case autoQuitMsg:
		return m, tea.Quit
	}
	return m, nil
}

func (m *progressModel) applyEvent(ev runner.Event) {
	switch ev.Event {
	case "phase_started":
		m.upsertPhase(ev.ID, ev.Label, "running", 0, "")
		m.status = ev.Label
	case "progress":
		val := 0.0
		if ev.Value != nil {
			val = *ev.Value
		}
		m.upsertPhase(ev.ID, "", "running", val, ev.Message)
		if ev.Message != "" {
			m.status = ev.Message
		}
	case "phase_completed":
		m.upsertPhase(ev.ID, "", "done", 1, "")
	case "phase_failed":
		m.upsertPhase(ev.ID, "", "failed", 0, ev.Message)
		m.errMsg = ev.Message
		m.status = "Failed"
	case "status":
		if ev.Message != "" {
			m.status = ev.Message
		}
	case "log":
		if ev.Level == "debug" {
			return
		}
		if ev.Message == "" {
			return
		}
		m.logs = append(m.logs, ev.Message)
		if len(m.logs) > maxLogLines {
			m.logs = m.logs[len(m.logs)-maxLogLines:]
		}
	case "done":
		if ev.OK != nil {
			m.doneOK = *ev.OK
		}
		if ev.Message != "" && (ev.OK == nil || !*ev.OK) {
			m.errMsg = ev.Message
		}
		if ev.Message != "" && ev.OK != nil && *ev.OK {
			m.status = ev.Message
		}
	}
}

func (m *progressModel) upsertPhase(id, label, state string, value float64, detail string) {
	if id == "" {
		return
	}
	for i := range m.phases {
		if m.phases[i].ID == id {
			if label != "" {
				m.phases[i].Label = label
			}
			if state != "" {
				m.phases[i].State = state
			}
			m.phases[i].Value = value
			if detail != "" {
				m.phases[i].Detail = detail
			}
			return
		}
	}
	row := phaseRow{ID: id, Label: label, State: state, Value: value, Detail: detail}
	if row.Label == "" {
		row.Label = id
	}
	m.phases = append(m.phases, row)
}

func (m progressModel) View() string {
	w := m.width
	if w < 40 {
		w = 40
	}
	var b strings.Builder
	b.WriteString(design.RenderBrand(w, w < 48, m.tag))
	b.WriteString("\n")
	b.WriteString(design.RenderRule(w))
	b.WriteString("\n\n")
	b.WriteString(design.Label.Render(strings.ToUpper(m.title)))
	b.WriteString("\n\n")

	spin := design.SpinnerFrame(m.pulse)
	if m.finished && m.doneOK {
		spin = "✓"
	}
	if m.finished && !m.doneOK {
		spin = "✗"
	}

	var body strings.Builder
	body.WriteString(design.Activity.Render(fmt.Sprintf("%s  %s", spin, m.status)))
	body.WriteString("\n\n")

	if len(m.phases) == 0 {
		body.WriteString(design.Sub.Render("Waiting for worker…"))
		body.WriteString("\n")
	}
	for _, ph := range m.phases {
		mark := design.Meta.Render("○")
		switch ph.State {
		case "running":
			mark = design.Selected.Render(design.SpinnerFrame(m.pulse))
		case "done":
			mark = design.Success.Render("✓")
		case "failed":
			mark = design.Error.Render("✗")
		}
		label := ph.Label
		if label == "" {
			label = ph.ID
		}
		body.WriteString(fmt.Sprintf("%s  %s", mark, design.Body.Render(label)))
		body.WriteString("\n")
		if ph.State == "running" || (ph.State == "done" && ph.Value > 0) {
			body.WriteString("    ")
			body.WriteString(renderBar(ph.Value, 28))
			body.WriteString("\n")
		}
		if ph.Detail != "" && ph.State == "running" {
			body.WriteString("    ")
			body.WriteString(design.Sub.Render(truncate(ph.Detail, 48)))
			body.WriteString("\n")
		}
	}

	if len(m.logs) > 0 {
		body.WriteString("\n")
		for _, line := range m.logs {
			body.WriteString(design.Meta.Render("· " + truncate(line, w-8)))
			body.WriteString("\n")
		}
	}

	if m.errMsg != "" && m.finished {
		body.WriteString("\n")
		body.WriteString(design.Error.Render(truncate(m.errMsg, w-6)))
		body.WriteString("\n")
	}

	b.WriteString(design.Panel.Width(w).Render(body.String()))
	b.WriteString("\n\n")
	hint := "esc cancel"
	if m.finished {
		hint = "enter continue"
	}
	b.WriteString(design.RenderFooterHint(w, hint))
	b.WriteString("\n")
	return lipgloss.NewStyle().Width(w).Render(b.String())
}

func renderBar(v float64, width int) string {
	if width < 8 {
		width = 8
	}
	if v < 0 {
		v = 0
	}
	if v > 1 {
		v = 1
	}
	filled := int(v * float64(width))
	if v > 0 && filled == 0 {
		filled = 1
	}
	bar := strings.Repeat("█", filled) + strings.Repeat("░", width-filled)
	pct := int(v * 100)
	return design.Selected.Render(bar) + " " + design.Meta.Render(fmt.Sprintf("%d%%", pct))
}

func truncate(s string, n int) string {
	if n <= 0 || len(s) <= n {
		return s
	}
	if n <= 1 {
		return s[:n]
	}
	return s[:n-1] + "…"
}

// jarvis-chat — terminal client for the Jarvis daemon (same core as voice).
//
//	make start          # Python daemon (agent, mic, tools)
//	make chat-go        # this TUI → ws://127.0.0.1:8765/ws
//
// Voice and this client share InputChannel: one turn at a time, same Agent.
package main

import (
	"flag"
	"fmt"
	"os"
	"strings"

	"github.com/charmbracelet/bubbles/textinput"
	"github.com/charmbracelet/bubbles/viewport"
	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
)

const defaultWS = "ws://127.0.0.1:8765/ws"

var (
	styleTitle = lipgloss.NewStyle().
			Bold(true).
			Foreground(lipgloss.Color("51")).
			MarginBottom(1)
	styleUser = lipgloss.NewStyle().
			Foreground(lipgloss.Color("255")).
			Bold(true)
	styleJarvis = lipgloss.NewStyle().
			Foreground(lipgloss.Color("45")).
			Bold(true)
	styleMeta = lipgloss.NewStyle().
			Foreground(lipgloss.Color("240"))
	styleErr = lipgloss.NewStyle().
			Foreground(lipgloss.Color("203"))
	styleOK = lipgloss.NewStyle().
			Foreground(lipgloss.Color("78"))
)

type line struct {
	role string // user | assistant | system
	text string
}

type model struct {
	wsURL         string
	client        *wsClient
	input         textinput.Model
	viewport      viewport.Model
	lines         []line
	streams       map[int]int // stream id → line index
	mode          string
	hostBusy      bool // from daemon InputChannel
	awaitingReply bool // sent text, waiting for assistant
	state         string
	status        string
	activity      string // last "what I'm doing" from brain
	width         int
	height        int
	ready         bool
	err           string
	sessionOn     bool
}

type wsEventMsg Event
type wsDeadMsg struct{ err error }

func initialModel(wsURL string) model {
	ti := textinput.New()
	ti.Placeholder = "talk to jarvis…"
	ti.Focus()
	ti.CharLimit = 2000
	ti.Width = 60

	return model{
		wsURL:   wsURL,
		input:   ti,
		streams: map[int]int{},
		mode:    "?",
		state:   "connecting",
		status:  "dialing " + wsURL,
	}
}

func (m model) Init() tea.Cmd {
	return tea.Batch(m.connectCmd(), textinput.Blink)
}

func (m model) connectCmd() tea.Cmd {
	url := m.wsURL
	return func() tea.Msg {
		c, err := dialWS(url)
		if err != nil {
			return wsDeadMsg{err: err}
		}
		// Prefer BOTH so mic + this TUI share the same core safely.
		_ = c.setMode("both")
		return connectedMsg{client: c}
	}
}

type connectedMsg struct{ client *wsClient }

func waitWS(m model) tea.Cmd {
	return func() tea.Msg {
		if m.client == nil {
			return nil
		}
		ev, ok := <-m.client.incoming
		if !ok {
			return wsDeadMsg{err: fmt.Errorf("connection closed")}
		}
		return wsEventMsg(ev)
	}
}

func (m model) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	var cmds []tea.Cmd

	switch msg := msg.(type) {
	case tea.KeyMsg:
		switch msg.Type {
		case tea.KeyCtrlC, tea.KeyEsc:
			if m.client != nil {
				m.client.close()
			}
			return m, tea.Quit
		case tea.KeyEnter:
			text := strings.TrimSpace(m.input.Value())
			if text == "" || m.client == nil {
				break
			}
			if text == "/quit" || text == "/exit" {
				m.client.close()
				return m, tea.Quit
			}
			if strings.HasPrefix(text, "/mode ") {
				mode := strings.TrimSpace(strings.TrimPrefix(text, "/mode "))
				_ = m.client.setMode(mode)
				m.input.SetValue("")
				break
			}
			if m.hostBusy || m.awaitingReply {
				m.err = "wait — turn in progress (voice or text shares one core)"
				break
			}
			if err := m.client.submitText(text); err != nil {
				m.err = err.Error()
			} else {
				m.err = ""
				m.awaitingReply = true
				m.activity = "sent — waiting for brain…"
				m.lines = append(m.lines, line{role: "user", text: text})
				m.input.SetValue("")
				m.rewriteViewport()
			}
		}

	case tea.WindowSizeMsg:
		m.width = msg.Width
		m.height = msg.Height
		header := 4
		footer := 3
		vh := msg.Height - header - footer
		if vh < 3 {
			vh = 3
		}
		m.viewport = viewport.New(msg.Width-2, vh)
		m.input.Width = msg.Width - 4
		m.ready = true
		m.rewriteViewport()

	case connectedMsg:
		m.client = msg.client
		m.status = "connected · same core as voice"
		m.state = "ready"
		cmds = append(cmds, waitWS(m))

	case wsDeadMsg:
		m.err = msg.err.Error()
		m.status = "disconnected — is make start running?"
		m.state = "dead"
		m.hostBusy = false
		m.awaitingReply = false
		m.activity = ""
		if m.client != nil {
			m.client.close()
			m.client = nil
		}

	case wsEventMsg:
		m.applyEvent(Event(msg))
		if m.client != nil {
			cmds = append(cmds, waitWS(m))
		}
	}

	var cmd tea.Cmd
	m.input, cmd = m.input.Update(msg)
	cmds = append(cmds, cmd)
	m.viewport, cmd = m.viewport.Update(msg)
	cmds = append(cmds, cmd)
	return m, tea.Batch(cmds...)
}

func (m *model) applyEvent(ev Event) {
	switch strField(ev, "type") {
	case "input", "input_ack":
		if mode := strField(ev, "mode"); mode != "" {
			m.mode = mode
		}
		m.hostBusy = boolField(ev, "busy")
		m.refreshStatus()

	case "state":
		m.state = strField(ev, "state")
		switch m.state {
		case "thinking":
			m.activity = "Thinking…"
		case "listening":
			if !m.awaitingReply {
				m.activity = "Listening…"
			}
		case "speaking":
			m.activity = "Speaking / streaming…"
		case "idle":
			if !m.awaitingReply {
				m.activity = ""
			}
		}
		m.refreshStatus()

	case "activity":
		if msg := strField(ev, "message"); msg != "" {
			m.activity = msg
			m.lines = append(m.lines, line{role: "system", text: "· " + msg})
			m.rewriteViewport()
		}
		m.refreshStatus()

	case "session":
		m.sessionOn = boolField(ev, "active")
		m.refreshStatus()

	case "history":
		m.lines = nil
		m.streams = map[int]int{}
		raw, _ := ev["messages"].([]any)
		for _, item := range raw {
			obj, ok := item.(map[string]any)
			if !ok {
				continue
			}
			role, _ := obj["role"].(string)
			text, _ := obj["text"].(string)
			if text == "" {
				continue
			}
			m.lines = append(m.lines, line{role: role, text: text})
		}
		m.rewriteViewport()

	case "transcript":
		role := strField(ev, "role")
		text := strField(ev, "text")
		if text == "" {
			return
		}
		// Skip duplicate optimistic user line.
		if role == "user" && len(m.lines) > 0 {
			last := m.lines[len(m.lines)-1]
			if last.role == "user" && last.text == text {
				return
			}
		}
		m.lines = append(m.lines, line{role: role, text: text})
		if role == "assistant" {
			m.awaitingReply = false
			m.activity = ""
		}
		m.rewriteViewport()

	case "transcript_start":
		id := intField(ev, "id")
		m.lines = append(m.lines, line{role: "assistant", text: ""})
		m.streams[id] = len(m.lines) - 1
		m.awaitingReply = true
		m.activity = "Streaming reply…"
		m.rewriteViewport()

	case "transcript_delta":
		id := intField(ev, "id")
		idx, ok := m.streams[id]
		if !ok || idx < 0 || idx >= len(m.lines) {
			return
		}
		m.lines[idx].text += strField(ev, "delta")
		m.rewriteViewport()

	case "transcript_end":
		id := intField(ev, "id")
		idx, ok := m.streams[id]
		text := strField(ev, "text")
		if ok && idx >= 0 && idx < len(m.lines) {
			if text != "" {
				m.lines[idx].text = text
			}
			delete(m.streams, id)
		} else if text != "" {
			m.lines = append(m.lines, line{role: "assistant", text: text})
		}
		m.awaitingReply = false
		m.activity = ""
		m.rewriteViewport()

	case "transcript_abandon":
		id := intField(ev, "id")
		idx, ok := m.streams[id]
		if ok && idx >= 0 && idx < len(m.lines) {
			m.lines = append(m.lines[:idx], m.lines[idx+1:]...)
			delete(m.streams, id)
			// Reindex streams after removal.
			for sid, li := range m.streams {
				if li > idx {
					m.streams[sid] = li - 1
				}
			}
		}
		m.rewriteViewport()

	case "user_text_ack":
		if !boolField(ev, "ok") {
			err := strField(ev, "error")
			m.err = "host: " + err
			m.awaitingReply = false
			if err == "busy" {
				m.activity = "Brain busy on another turn — try again in a moment"
			} else if err == "text_disabled" {
				m.activity = "MODE=voice — run /mode both (or text)"
			}
			// Drop optimistic user line if rejected.
			if len(m.lines) > 0 && m.lines[len(m.lines)-1].role == "user" {
				m.lines = m.lines[:len(m.lines)-1]
				m.rewriteViewport()
			}
		} else {
			m.err = ""
			if m.activity == "" || m.activity == "sent — waiting for brain…" {
				m.activity = "queued on daemon — waiting for turn…"
			}
		}
		m.refreshStatus()
	}
}

func (m *model) refreshStatus() {
	sess := "standby"
	if m.sessionOn {
		sess = "active"
	}
	m.status = fmt.Sprintf("session %s · mode=%s · hostBusy=%v", sess, m.mode, m.hostBusy)
}

func (m *model) rewriteViewport() {
	if !m.ready {
		return
	}
	var b strings.Builder
	for _, ln := range m.lines {
		switch ln.role {
		case "user":
			b.WriteString(styleUser.Render("YOU"))
			b.WriteString("\n")
			b.WriteString(ln.text)
			b.WriteString("\n\n")
		case "assistant":
			b.WriteString(styleJarvis.Render("JARVIS"))
			b.WriteString("\n")
			b.WriteString(ln.text)
			b.WriteString("\n\n")
		default:
			b.WriteString(styleMeta.Render(ln.text))
			b.WriteString("\n\n")
		}
	}
	m.viewport.SetContent(b.String())
	m.viewport.GotoBottom()
}

func (m model) View() string {
	if !m.ready {
		return "\n  connecting…\n"
	}
	title := styleTitle.Render("JARVIS // CHAT")
	meta := styleMeta.Render(
		fmt.Sprintf("%s · state=%s · %s", m.status, m.state, m.wsURL),
	)
	doing := ""
	if m.activity != "" {
		doing = "\n" + styleOK.Render("JARVIS · "+m.activity)
	}
	hint := styleMeta.Render("enter send · /mode voice|text|both · esc quit · needs: make start")
	errLine := ""
	if m.err != "" {
		errLine = "\n" + styleErr.Render(m.err)
	}
	// textinput already draws its own cursor; no extra "> " prefix.
	prompt := m.input.View()
	return fmt.Sprintf(
		"%s\n%s%s\n\n%s\n\n%s%s\n%s\n",
		title,
		meta,
		doing,
		m.viewport.View(),
		prompt,
		errLine,
		hint,
	)
}

func main() {
	wsURL := flag.String("ws", envOr("JARVIS_WS", defaultWS), "Jarvis UI websocket URL")
	flag.Parse()

	p := tea.NewProgram(
		initialModel(*wsURL),
		tea.WithAltScreen(),
	)
	if _, err := p.Run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func envOr(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}

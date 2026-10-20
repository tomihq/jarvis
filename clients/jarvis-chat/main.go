// jarvis-chat — terminal client for the Jarvis daemon (same core as voice).
//
//	make chat           # starts core if needed, then this TUI
//	make start          # Python daemon alone (agent, mic, tools)
//	make chat           # this TUI → ws://127.0.0.1:8765/ws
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

	"github.com/tomihq/jarvis/clients/design"
	"github.com/tomihq/jarvis/clients/jarvis-chat/addons"
)

const defaultWS = "ws://127.0.0.1:8765/ws"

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
	streams       map[int]int
	mode          string
	hostBusy      bool
	awaitingReply bool
	state         string
	status        string
	activity      string
	width         int
	height        int
	ready         bool
	err           string
	sessionOn     bool
	pulse         int
	compact       bool
	addons        *addons.Registry
	menu          addons.Menu
}

type wsEventMsg Event
type wsDeadMsg struct{ err error }
type connectedMsg struct{ client *wsClient }

func initialModel(wsURL string) model {
	ti := textinput.New()
	ti.CharLimit = 2000
	ti.Width = 60
	styleTextInput(&ti)
	ti.Focus()

	return model{
		wsURL:   wsURL,
		input:   ti,
		streams: map[int]int{},
		mode:    "?",
		state:   "connecting",
		status:  "dialing " + wsURL,
		addons:  addons.Default(),
	}
}

func (m model) Init() tea.Cmd {
	return tea.Batch(m.connectCmd(), textinput.Blink, pulseCmd())
}

func (m model) connectCmd() tea.Cmd {
	url := m.wsURL
	return func() tea.Msg {
		c, err := dialWS(url)
		if err != nil {
			return wsDeadMsg{err: err}
		}
		_ = c.setMode("both")
		return connectedMsg{client: c}
	}
}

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
	case pulseMsg:
		m.pulse++
		cmds = append(cmds, pulseCmd())

	case tea.KeyMsg:
		// Slash autocomplete menu — intercept before input/viewport.
		if m.menu.Visible() {
			switch msg.Type {
			case tea.KeyUp:
				m.menu.Move(-1)
				return m, nil
			case tea.KeyDown:
				m.menu.Move(1)
				return m, nil
			case tea.KeyTab:
				if v := m.menu.CompleteValue(); v != "" {
					m.input.SetValue(v)
					m.input.CursorEnd()
					m.menu.Sync(v, m.addons)
				}
				return m, nil
			case tea.KeyEsc:
				m.menu.Dismiss(m.input.Value())
				return m, nil
			}
		}

		switch msg.Type {
		case tea.KeyCtrlC:
			if m.client != nil {
				m.client.close()
			}
			return m, tea.Quit
		case tea.KeyCtrlS, tea.KeyCtrlX:
			// Stop the reply. The draft stays in the field.
			if m.client != nil && (m.awaitingReply || m.state == "thinking" || m.state == "speaking" || m.state == "cancelling") {
				_ = m.client.stop()
				m.activity = "Stopping…"
			}
			return m, nil
		case tea.KeyEsc:
			if m.client != nil {
				m.client.close()
			}
			return m, tea.Quit
		case tea.KeyEnter:
			text := strings.TrimSpace(m.input.Value())
			if text == "" {
				break
			}

			if strings.HasPrefix(text, "/") {
				run := text
				if m.menu.Visible() {
					if sel, ok := m.menu.Selected(); ok {
						_, args, _ := addons.Parse(text)
						if sel.NeedsArg && args == "" {
							m.input.SetValue("/" + sel.Name + " ")
							m.input.CursorEnd()
							m.menu.Sync(m.input.Value(), m.addons)
							break
						}
						if args != "" {
							run = "/" + sel.Name + " " + args
						} else {
							run = "/" + sel.Name
						}
					}
				}
				return m.runSlash(run)
			}

			if m.client == nil {
				m.err = "not connected — run make start"
				break
			}
			if err := m.client.submitText(text); err != nil {
				m.err = err.Error()
			} else {
				m.err = ""
				m.awaitingReply = true
				m.activity = "Signal sent — standing by…"
				m.lines = append(m.lines, line{role: "user", text: text})
				m.input.SetValue("")
				m.menu.Sync("", m.addons)
				m.rewriteViewport()
			}
		}

	case addons.WeatherMsg:
		if msg.Err != "" {
			m.err = msg.Err
			m.activity = ""
		} else {
			m.err = ""
			m.activity = "Ready for more."
			if msg.Text != "" {
				m.lines = append(m.lines, line{role: "system", text: msg.Text})
				m.rewriteViewport()
			}
		}

	case tea.MouseMsg:
		if msg.Action == tea.MouseActionPress && msg.Button == tea.MouseButtonLeft {
			if m.ready && m.height > 0 && msg.Y >= m.height-1 {
				if m.client != nil && (m.awaitingReply || m.state == "thinking" || m.state == "speaking") {
					_ = m.client.stop()
					m.activity = "Stopping…"
				}
			}
		}

	case tea.WindowSizeMsg:
		m.width = msg.Width
		m.height = msg.Height
		m.compact = msg.Height < 28 || msg.Width < 56
		m.layoutViewport()
		m.ready = true
		m.rewriteViewport()

	case connectedMsg:
		m.client = msg.client
		m.status = "connected"
		m.state = "ready"
		m.activity = "Link established. I'm here."
		cmds = append(cmds, waitWS(m))

	case wsDeadMsg:
		m.err = msg.err.Error()
		m.status = "disconnected — run make start"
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
	wasMenu := m.menu.Visible()
	m.menu.Sync(m.input.Value(), m.addons)
	if m.ready && wasMenu != m.menu.Visible() {
		m.layoutViewport()
		m.rewriteViewport()
	}
	// When the slash menu is open, keep ↑↓ for the picker (not the feed).
	if !m.menu.Visible() {
		m.viewport, cmd = m.viewport.Update(msg)
		cmds = append(cmds, cmd)
	}
	return m, tea.Batch(cmds...)
}

func (m *model) layoutViewport() {
	w := max(20, m.width)
	h := max(12, m.height)
	_, feedH := layoutHeights(h, w, m.compact)
	feedH -= m.menu.HeightEstimate()
	if feedH < 3 {
		feedH = 3
	}
	// Panel border eats 2 rows; viewport is inner body.
	innerH := feedH - 2
	if innerH < 3 {
		innerH = 3
	}
	innerW := w - 4
	if innerW < 12 {
		innerW = 12
	}
	m.viewport = viewport.New(innerW, innerH)
	m.input.Width = max(8, w-8)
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
			m.activity = "Speaking…"
		case "idle":
			if !m.awaitingReply {
				m.activity = ""
			}
		}
		m.refreshStatus()

	case "activity":
		// Status chrome only — do not append into the transcript feed.
		// (Doing so sat between the optimistic YOU line and the host
		// transcript echo, which broke consecutive-user dedupe.)
		if msg := strField(ev, "message"); msg != "" {
			m.activity = msg
		}
		m.refreshStatus()

	case "session":
		m.sessionOn = boolField(ev, "active")
		if m.sessionOn && m.activity == "" {
			m.activity = "Session live. Go ahead."
		}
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
		// Local Enter already painted the YOU line; host echoes it via
		// transcript. Skip the echo when the latest user line matches
		// (ignore trailing system rows if any slip in).
		if role == "user" && recentUserMatches(m.lines, text) {
			return
		}
		m.lines = append(m.lines, line{role: role, text: text})
		if role == "assistant" {
			m.awaitingReply = false
			m.activity = "Ready for more."
		}
		m.rewriteViewport()

	case "transcript_start":
		id := intField(ev, "id")
		m.lines = append(m.lines, line{role: "assistant", text: ""})
		m.streams[id] = len(m.lines) - 1
		m.awaitingReply = true
		m.activity = "Streaming…"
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
		m.activity = "Ready for more."
		m.rewriteViewport()

	case "transcript_truncate":
		id := intField(ev, "id")
		text := strField(ev, "text")
		idx, ok := m.streams[id]
		if ok && idx >= 0 && idx < len(m.lines) {
			m.lines[idx].text = text
			delete(m.streams, id)
		}
		m.awaitingReply = false
		m.activity = "Cut short. Go ahead."
		m.rewriteViewport()

	case "transcript_abandon":
		id := intField(ev, "id")
		idx, ok := m.streams[id]
		if ok && idx >= 0 && idx < len(m.lines) {
			m.lines = append(m.lines[:idx], m.lines[idx+1:]...)
			delete(m.streams, id)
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
				m.activity = "Busy on another turn — one breath, then try again"
			} else if err == "text_disabled" {
				m.activity = "MODE=voice — type /mode both"
			}
			if len(m.lines) > 0 && m.lines[len(m.lines)-1].role == "user" {
				m.lines = m.lines[:len(m.lines)-1]
				m.rewriteViewport()
			}
		} else {
			m.err = ""
			if m.activity == "" || strings.HasPrefix(m.activity, "Signal") {
				m.activity = "Queued — working…"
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
	body := formatTranscript(m.lines, m.viewport.Width)
	m.viewport.SetContent(body)
	m.viewport.GotoBottom()
}

func (m model) View() string {
	w := max(20, m.width)
	h := max(12, m.height)
	if !m.ready {
		return lipgloss.JoinVertical(lipgloss.Center,
			design.Brand.Width(w).Align(lipgloss.Center).Render("J.A.R.V.I.S"),
			design.Sub.Width(w).Align(lipgloss.Center).Render("establishing uplink…"),
		)
	}

	brand := renderBrand(w, m.compact)
	status := renderStatusBar(w, m)
	rule := design.RenderRule(max(8, w))
	activity := renderActivity(m)

	_, feedH := layoutHeights(h, w, m.compact)
	feedInner := m.viewport.View()
	feed := renderFeedPanel(w, feedH, feedInner, len(m.lines) == 0)

	menuView := ""
	if m.menu.Visible() {
		menuView = addons.RenderMenu(m.menu, w)
	}
	prompt := renderPrompt(w, m.input.View())
	stoppable := m.awaitingReply || m.state == "thinking" || m.state == "speaking" || m.state == "cancelling"
	footer := renderFooter(w, stoppable)

	parts := []string{brand, "", status, rule, activity, "", feed, ""}
	if menuView != "" {
		parts = append(parts, menuView)
	}
	parts = append(parts, prompt, footer)
	chrome := lipgloss.JoinVertical(lipgloss.Left, parts...)

	// If we still overflow (tiny IDE pane), drop gaps / shrink feed feel
	// by trusting lipgloss — but always keep brand on top.
	if lipgloss.Height(chrome) > h {
		compactParts := []string{
			renderBrand(w, true),
			status,
			activity,
			renderFeedPanel(w, max(3, h-8), feedInner, len(m.lines) == 0),
		}
		if menuView != "" {
			compactParts = append(compactParts, menuView)
		}
		compactParts = append(compactParts, prompt)
		chrome = lipgloss.JoinVertical(lipgloss.Left, compactParts...)
	}
	return chrome
}

func max(a, b int) int {
	if a > b {
		return a
	}
	return b
}

// recentUserMatches reports whether the newest non-system transcript
// line is a user message with the same text (optimistic local send).
func recentUserMatches(lines []line, text string) bool {
	for i := len(lines) - 1; i >= 0; i-- {
		switch lines[i].role {
		case "system":
			continue
		case "user":
			return lines[i].text == text
		default:
			return false
		}
	}
	return false
}

func main() {
	wsURL := flag.String("ws", envOr("JARVIS_WS", defaultWS), "Jarvis UI websocket URL")
	flag.Parse()

	p := tea.NewProgram(
		initialModel(*wsURL),
		tea.WithAltScreen(),
		tea.WithMouseCellMotion(),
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

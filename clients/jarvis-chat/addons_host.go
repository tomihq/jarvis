package main

import (
	tea "github.com/charmbracelet/bubbletea"

	"github.com/tomihq/jarvis/clients/jarvis-chat/addons"
)

func (m model) addonEnv() addons.Env {
	return addons.Env{
		HTTPBase: addons.HTTPBaseFromWS(m.wsURL),
		Mode:     m.mode,
		State:    m.state,
		Session:  m.sessionOn,
		Busy:     m.hostBusy || m.awaitingReply,
	}
}

// applyAddonResult mutates model from a slash-command result.
func (m *model) applyAddonResult(res addons.Result) tea.Cmd {
	if res.Err != "" {
		m.err = res.Err
	} else if res.Handled {
		m.err = ""
	}
	if res.Activity != "" {
		m.activity = res.Activity
	}
	if res.ClearTranscript {
		m.lines = nil
		m.streams = map[int]int{}
		m.rewriteViewport()
	}
	if res.SystemLine != "" {
		m.lines = append(m.lines, line{role: "system", text: res.SystemLine})
		m.rewriteViewport()
	}
	if res.SetMode != "" {
		if m.client == nil {
			m.err = "not connected — run make start"
		} else if err := m.client.setMode(res.SetMode); err != nil {
			m.err = err.Error()
		} else {
			m.mode = res.SetMode
			m.refreshStatus()
		}
	}
	if res.Quit {
		if m.client != nil {
			m.client.close()
		}
		return tea.Quit
	}
	if cmd, ok := res.Async.(tea.Cmd); ok && cmd != nil {
		return cmd
	}
	return nil
}

func (m *model) runSlash(text string) (tea.Model, tea.Cmd) {
	res := m.addons.Dispatch(text, m.addonEnv())
	if !res.Handled {
		return m, nil
	}
	if res.SetInput != "" {
		m.input.SetValue(res.SetInput)
		m.input.CursorEnd()
	} else if !res.Quit {
		m.input.SetValue("")
	}
	m.menu.Sync(m.input.Value(), m.addons)
	return m, m.applyAddonResult(res)
}

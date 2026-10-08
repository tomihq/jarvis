package runner

import (
	"bufio"
	"encoding/json"
	"io"
	"strings"
)

// Event is one NDJSON line from the Python setup worker.
type Event struct {
	Event      string   `json:"event"`
	ID         string   `json:"id,omitempty"`
	Label      string   `json:"label,omitempty"`
	Value      *float64 `json:"value,omitempty"`
	Message    string   `json:"message,omitempty"`
	Level      string   `json:"level,omitempty"`
	OK         *bool    `json:"ok,omitempty"`
	EtaSeconds *float64 `json:"eta_seconds,omitempty"`
}

// DecodeEvents reads NDJSON events from r until EOF.
// Non-JSON lines are forwarded as log events (level=debug).
func DecodeEvents(r io.Reader, emit func(Event)) error {
	sc := bufio.NewScanner(r)
	// pip lines can be long; raise limit.
	buf := make([]byte, 0, 64*1024)
	sc.Buffer(buf, 1024*1024)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" {
			continue
		}
		var ev Event
		if err := json.Unmarshal([]byte(line), &ev); err != nil || ev.Event == "" {
			emit(Event{Event: "log", Level: "debug", Message: line})
			continue
		}
		emit(ev)
	}
	return sc.Err()
}

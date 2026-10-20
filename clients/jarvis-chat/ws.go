package main

import (
	"encoding/json"
	"fmt"
	"net/http"
	"sync"
	"time"

	"github.com/gorilla/websocket"
)

// Event is a host → client bus payload.
type Event map[string]any

type wsClient struct {
	url  string
	conn *websocket.Conn
	mu   sync.Mutex

	incoming chan Event
	done     chan struct{}
}

func dialWS(url string) (*wsClient, error) {
	dialer := websocket.Dialer{
		HandshakeTimeout: 5 * time.Second,
		Proxy:            http.ProxyFromEnvironment,
	}
	conn, _, err := dialer.Dial(url, nil)
	if err != nil {
		return nil, err
	}
	c := &wsClient{
		url:      url,
		conn:     conn,
		incoming: make(chan Event, 256),
		done:     make(chan struct{}),
	}
	go c.readLoop()
	return c, nil
}

func (c *wsClient) readLoop() {
	defer close(c.incoming)
	for {
		_, data, err := c.conn.ReadMessage()
		if err != nil {
			close(c.done)
			return
		}
		var ev Event
		if err := json.Unmarshal(data, &ev); err != nil {
			continue
		}
		select {
		case c.incoming <- ev:
		default:
			// Drop if UI is slow; prefer latest feel over backlog.
		}
	}
}

func (c *wsClient) send(payload map[string]any) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.conn == nil {
		return fmt.Errorf("not connected")
	}
	return c.conn.WriteJSON(payload)
}

func (c *wsClient) close() {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.conn != nil {
		_ = c.conn.WriteMessage(
			websocket.CloseMessage,
			websocket.FormatCloseMessage(websocket.CloseNormalClosure, ""),
		)
		_ = c.conn.Close()
		c.conn = nil
	}
}

func (c *wsClient) setMode(mode string) error {
	return c.send(map[string]any{"type": "set_mode", "mode": mode})
}

func (c *wsClient) submitText(text string) error {
	return c.send(map[string]any{"type": "user_text", "text": text})
}

func (c *wsClient) stop() error {
	return c.send(map[string]any{"type": "stop"})
}

func strField(ev Event, key string) string {
	v, ok := ev[key]
	if !ok || v == nil {
		return ""
	}
	switch t := v.(type) {
	case string:
		return t
	default:
		return fmt.Sprint(t)
	}
}

func boolField(ev Event, key string) bool {
	v, ok := ev[key]
	if !ok || v == nil {
		return false
	}
	b, ok := v.(bool)
	return ok && b
}

func intField(ev Event, key string) int {
	v, ok := ev[key]
	if !ok || v == nil {
		return -1
	}
	switch t := v.(type) {
	case float64:
		return int(t)
	case int:
		return t
	default:
		return -1
	}
}

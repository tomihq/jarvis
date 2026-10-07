package addons

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

// WeatherMsg is delivered after an async /weather fetch.
type WeatherMsg struct {
	Text string
	Err  string
}

// HTTPBaseFromWS turns ws://host:port/ws into http://host:port.
func HTTPBaseFromWS(wsURL string) string {
	u, err := url.Parse(wsURL)
	if err != nil || u.Host == "" {
		return "http://127.0.0.1:8765"
	}
	scheme := "http"
	if u.Scheme == "wss" {
		scheme = "https"
	}
	return scheme + "://" + u.Host
}

// FetchWeatherCmd GETs the daemon /api/weather (home city).
func FetchWeatherCmd(httpBase string) func() WeatherMsg {
	base := strings.TrimRight(httpBase, "/")
	return func() WeatherMsg {
		client := &http.Client{Timeout: 8 * time.Second}
		resp, err := client.Get(base + "/api/weather")
		if err != nil {
			return WeatherMsg{Err: "weather: " + err.Error()}
		}
		defer resp.Body.Close()
		body, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
		if err != nil {
			return WeatherMsg{Err: "weather: " + err.Error()}
		}
		var payload map[string]any
		if err := json.Unmarshal(body, &payload); err != nil {
			return WeatherMsg{Err: "weather: bad response"}
		}
		if resp.StatusCode >= 400 {
			msg, _ := payload["error"].(string)
			if msg == "" {
				msg = fmt.Sprintf("HTTP %d", resp.StatusCode)
			}
			return WeatherMsg{Err: "weather: " + msg}
		}
		loc, _ := payload["location"].(string)
		cond, _ := payload["conditions"].(string)
		temp := formatNum(payload["temperature_c"])
		feels := formatNum(payload["feels_like_c"])
		hum := formatNum(payload["humidity_pct"])
		if loc == "" {
			loc = "home"
		}
		line := fmt.Sprintf(
			"· Weather — %s: %s°C (feels %s°C), %s%% humidity, %s",
			loc, temp, feels, hum, cond,
		)
		return WeatherMsg{Text: line}
	}
}

func formatNum(v any) string {
	switch t := v.(type) {
	case float64:
		return fmt.Sprintf("%.0f", t)
	case int:
		return fmt.Sprintf("%d", t)
	case json.Number:
		f, err := t.Float64()
		if err != nil {
			return string(t)
		}
		return fmt.Sprintf("%.0f", f)
	case string:
		return t
	default:
		if v == nil {
			return "?"
		}
		return fmt.Sprint(v)
	}
}

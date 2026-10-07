package addons

import (
	"fmt"
	"strings"

	tea "github.com/charmbracelet/bubbletea"
)

// Default returns the built-in shell addon pack.
func Default() *Registry {
	r := NewRegistry()
	registerBuiltins(r)
	return r
}

func registerBuiltins(r *Registry) {
	r.Register(Addon{
		Name:    "help",
		Aliases: []string{"?"},
		Summary: "List slash commands",
		Run: func(args string, env Env) Result {
			var b strings.Builder
			b.WriteString("· Slash commands\n")
			for _, a := range r.All() {
				usage := a.Usage
				if usage == "" {
					usage = "/" + a.Name
				}
				b.WriteString(fmt.Sprintf("  %-22s %s\n", usage, a.Summary))
			}
			b.WriteString("  (type / for the autocomplete menu)")
			return Result{SystemLine: strings.TrimRight(b.String(), "\n")}
		},
	})

	r.Register(Addon{
		Name:    "clear",
		Aliases: []string{"cls"},
		Summary: "Clear the transcript feed",
		Run: func(args string, env Env) Result {
			return Result{
				ClearTranscript: true,
				Activity:        "Feed cleared.",
			}
		},
	})

	r.Register(Addon{
		Name:     "weather",
		Aliases:  []string{"w"},
		Summary:  "Home-city temperature (daemon API)",
		Usage:    "/weather",
		NeedsArg: false,
		Run: func(args string, env Env) Result {
			if strings.TrimSpace(args) != "" {
				return Result{
					SystemLine: "· /weather uses your configured home city. " +
						"Ask Jarvis in chat for another place.",
				}
			}
			base := env.HTTPBase
			if base == "" {
				base = "http://127.0.0.1:8765"
			}
			return Result{
				Activity: "Fetching weather…",
				Async: tea.Cmd(func() tea.Msg {
					return FetchWeatherCmd(base)()
				}),
			}
		},
	})

	r.Register(Addon{
		Name:     "mode",
		Summary:  "Set input mode: voice, text, or both",
		Usage:    "/mode <voice|text|both>",
		NeedsArg: true,
		Run: func(args string, env Env) Result {
			mode := strings.ToLower(strings.TrimSpace(args))
			switch mode {
			case "voice", "text", "both":
				return Result{
					SetMode:    mode,
					SystemLine: "· Mode → " + mode,
					Activity:   "Mode set to " + mode,
				}
			case "":
				return Result{
					Err:      "usage: /mode <voice|text|both>",
					SetInput: "/mode ",
				}
			default:
				return Result{Err: "mode must be voice, text, or both"}
			}
		},
	})

	r.Register(Addon{
		Name:    "status",
		Summary: "Show uplink / session snapshot",
		Run: func(args string, env Env) Result {
			sess := "standby"
			if env.Session {
				sess = "active"
			}
			busy := "idle"
			if env.Busy {
				busy = "busy"
			}
			line := fmt.Sprintf(
				"· Status — session %s · mode=%s · state=%s · host=%s",
				sess, orDash(env.Mode), orDash(env.State), busy,
			)
			return Result{SystemLine: line}
		},
	})

	r.Register(Addon{
		Name:    "quit",
		Aliases: []string{"exit", "q"},
		Summary: "Disconnect and leave the shell",
		Run: func(args string, env Env) Result {
			return Result{Quit: true}
		},
	})
}

func orDash(s string) string {
	if strings.TrimSpace(s) == "" || s == "?" {
		return "—"
	}
	return s
}

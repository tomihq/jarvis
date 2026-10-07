// Package addons is the slash-command layer for jarvis-chat.
//
// Shell-local commands (clear, help, weather via HTTP) live here so the
// Bubble Tea model stays a thin host. New slash tools register as Addon
// values — no change to the Python daemon required for client-only cmds.
package addons

import (
	"strings"
)

// Addon is one slash command (typed as /name).
type Addon struct {
	Name     string   // without leading slash
	Aliases  []string // optional alternate names
	Summary  string   // one-line help / menu subtitle
	Usage    string   // e.g. "/mode <voice|text|both>"
	NeedsArg bool     // Tab/Enter complete with trailing space
	Run      Handler
}

// Handler runs a parsed slash command.
type Handler func(args string, env Env) Result

// Env is host context passed into handlers.
type Env struct {
	HTTPBase string // http://host:port derived from the WS URL
	Mode     string
	State    string
	Session  bool
	Busy     bool
}

// Result is what the host model applies after Dispatch.
type Result struct {
	Handled bool

	Quit            bool
	ClearTranscript bool
	SystemLine      string
	Activity        string
	Err             string
	SetMode         string
	SetInput        string // replace the prompt (completion)
	// Async, when set, is returned as a tea.Cmd by the host.
	Async any
}

// Registry holds ordered addons for menu + dispatch.
type Registry struct {
	items []Addon
	by    map[string]int // name/alias → index
}

// NewRegistry returns an empty registry.
func NewRegistry() *Registry {
	return &Registry{by: map[string]int{}}
}

// Register adds an addon. Panics on duplicate names (startup only).
func (r *Registry) Register(a Addon) {
	name := strings.ToLower(strings.TrimSpace(a.Name))
	if name == "" {
		panic("addons: empty name")
	}
	a.Name = name
	if a.Usage == "" {
		a.Usage = "/" + name
	}
	idx := len(r.items)
	r.items = append(r.items, a)
	r.index(name, idx)
	for _, al := range a.Aliases {
		r.index(strings.ToLower(strings.TrimSpace(al)), idx)
	}
}

func (r *Registry) index(key string, idx int) {
	if key == "" {
		return
	}
	if _, exists := r.by[key]; exists {
		panic("addons: duplicate command " + key)
	}
	r.by[key] = idx
}

// All returns commands in register order (for /help and full menus).
func (r *Registry) All() []Addon {
	out := make([]Addon, len(r.items))
	copy(out, r.items)
	return out
}

// Filter returns addons whose name/alias starts with query (no slash).
func (r *Registry) Filter(query string) []Addon {
	q := strings.ToLower(strings.TrimSpace(query))
	if q == "" {
		return r.All()
	}
	var out []Addon
	seen := map[int]bool{}
	for _, a := range r.items {
		if strings.HasPrefix(a.Name, q) {
			out = append(out, a)
			seen[r.by[a.Name]] = true
			continue
		}
		for _, al := range a.Aliases {
			if strings.HasPrefix(strings.ToLower(al), q) && !seen[r.by[a.Name]] {
				out = append(out, a)
				seen[r.by[a.Name]] = true
				break
			}
		}
	}
	return out
}

// Lookup finds an addon by exact name or alias.
func (r *Registry) Lookup(name string) (Addon, bool) {
	idx, ok := r.by[strings.ToLower(strings.TrimSpace(name))]
	if !ok {
		return Addon{}, false
	}
	return r.items[idx], true
}

// Parse splits "/cmd args…" into name + args. ok is false if not a slash cmd.
func Parse(text string) (name, args string, ok bool) {
	text = strings.TrimSpace(text)
	if !strings.HasPrefix(text, "/") {
		return "", "", false
	}
	body := strings.TrimSpace(text[1:])
	if body == "" {
		return "", "", true
	}
	parts := strings.SplitN(body, " ", 2)
	name = strings.ToLower(parts[0])
	if len(parts) == 2 {
		args = strings.TrimSpace(parts[1])
	}
	return name, args, true
}

// Dispatch runs a slash line. Handled is false when it is not a slash command.
func (r *Registry) Dispatch(text string, env Env) Result {
	name, args, isSlash := Parse(text)
	if !isSlash {
		return Result{}
	}
	if name == "" {
		return Result{
			Handled:    true,
			SystemLine: "Type /help for slash commands.",
		}
	}
	a, ok := r.Lookup(name)
	if !ok {
		return Result{
			Handled: true,
			Err:     "unknown command /" + name + " — try /help",
		}
	}
	if a.Run == nil {
		return Result{Handled: true, Err: "/" + name + " has no handler"}
	}
	res := a.Run(args, env)
	res.Handled = true
	return res
}

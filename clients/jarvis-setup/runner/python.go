package runner

import (
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
)

// RepoRoot walks up from cwd to find the makefile / jarvis.py.
func RepoRoot() (string, error) {
	cwd, err := os.Getwd()
	if err != nil {
		return "", err
	}
	dir := cwd
	for {
		if _, err := os.Stat(filepath.Join(dir, "makefile")); err == nil {
			return dir, nil
		}
		if _, err := os.Stat(filepath.Join(dir, "jarvis.py")); err == nil {
			return dir, nil
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			break
		}
		dir = parent
	}
	return "", fmt.Errorf("could not find jarvis repo root from %s", cwd)
}

func venvPython(root string) string {
	return filepath.Join(root, ".venv", "bin", "python")
}

func pythonCmd(root string, args ...string) *exec.Cmd {
	py := venvPython(root)
	if _, err := os.Stat(py); err != nil {
		py = "python3"
	}
	cmd := exec.Command(py, args...)
	cmd.Dir = root
	cmd.Env = append(os.Environ(), "PYTHONPATH="+root)
	return cmd
}

// CapState is one capability's installed/enabled flags.
type CapState struct {
	Installed bool `json:"installed"`
	Enabled   bool `json:"enabled"`
}

// Capabilities maps chat/voice capability state.
type Capabilities map[string]CapState

// HasValidInitialConfig returns true when setup + capabilities are ready.
func HasValidInitialConfig(root string) bool {
	cmd := pythonCmd(root, "-m", "jarvis_cli", "setup", "has-valid")
	cmd.Stdin = nil
	cmd.Stdout = nil
	cmd.Stderr = nil
	return cmd.Run() == nil
}

// ConfigureModel gives the Python prompt direct access to the terminal.
func ConfigureModel(root string) error {
	cmd := pythonCmd(root, "-m", "jarvis_cli", "setup", "model")
	cmd.Stdin = os.Stdin
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}

// ShowCapabilities loads capability JSON from Python (quiet JSON on stdout).
func ShowCapabilities(root string) (Capabilities, error) {
	cmd := pythonCmd(root, "-m", "jarvis_cli", "capabilities", "show")
	cmd.Stdin = nil
	out, err := cmd.Output()
	if err != nil {
		return nil, err
	}
	var caps Capabilities
	if err := json.Unmarshal(out, &caps); err != nil {
		return nil, err
	}
	return caps, nil
}

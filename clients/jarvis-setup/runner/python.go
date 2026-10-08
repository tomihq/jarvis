package runner

import (
	"bytes"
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

// HasValidInitialConfig returns true when setup + capabilities are ready.
func HasValidInitialConfig(root string) bool {
	cmd := pythonCmd(root, "-m", "jarvis_cli", "setup", "has-valid")
	return cmd.Run() == nil
}

// RunSetupPhase runs `python -m jarvis_cli setup <phase>` with inherited stdio.
func RunSetupPhase(root, phase string, extra ...string) error {
	args := append([]string{"-m", "jarvis_cli", "setup", phase}, extra...)
	cmd := pythonCmd(root, args...)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	cmd.Stdin = os.Stdin
	if err := cmd.Run(); err != nil {
		return fmt.Errorf("setup %s: %w", phase, err)
	}
	return nil
}

// CapState is one capability's installed/enabled flags.
type CapState struct {
	Installed bool `json:"installed"`
	Enabled   bool `json:"enabled"`
}

// Capabilities maps chat/voice capability state.
type Capabilities map[string]CapState

// ShowCapabilities loads capability JSON from Python.
func ShowCapabilities(root string) (Capabilities, error) {
	cmd := pythonCmd(root, "-m", "jarvis_cli", "capabilities", "show")
	var buf bytes.Buffer
	cmd.Stdout = &buf
	cmd.Stderr = os.Stderr
	if err := cmd.Run(); err != nil {
		return nil, err
	}
	var caps Capabilities
	if err := json.Unmarshal(buf.Bytes(), &caps); err != nil {
		return nil, err
	}
	return caps, nil
}

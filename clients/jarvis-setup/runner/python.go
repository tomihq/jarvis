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

// CapState is one capability's installed/enabled flags.
type CapState struct {
	Installed bool `json:"installed"`
	Enabled   bool `json:"enabled"`
}

// Capabilities maps chat/voice capability state.
type Capabilities map[string]CapState

// ReadSetupProgress reads the active profile and optionally updates the pending plan.
func ReadSetupProgress(root, mode string) (SetupProgress, error) {
	var progress SetupProgress
	args := []string{"-m", "jarvis_cli", "setup-progress"}
	if mode != "" {
		args = append(args, "--mode", mode)
	}
	cmd := pythonCmd(root, args...)
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	out, err := cmd.Output()
	if err != nil {
		return progress, fmt.Errorf("could not read setup progress: %w\n%s", err, stderr.String())
	}
	return progress, json.Unmarshal(out, &progress)
}

// ConfigureModel gives the Python prompt direct access to the terminal.
func ConfigureModel(root string) error {
	return runInTerminal(pythonCmd(root, "-m", "jarvis_cli", "setup", "model"))
}

func RunDoctor(root string, args []string) error {
	return runInTerminal(pythonCmd(root, append([]string{"-m", "jarvis_cli", "doctor"}, args...)...))
}

func Launch(root, target string) error {
	cmd := exec.Command("make", target)
	cmd.Dir = root
	return runInTerminal(cmd)
}

func runInTerminal(cmd *exec.Cmd) error {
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

package runner

import (
	"context"
	"fmt"
	"os/exec"
	"syscall"
)

// WorkerResult is the outcome of a setup worker run.
type WorkerResult struct {
	Err     error
	Message string
	OK      bool
}

// RunSetupWorker starts Python as a child worker with --events.
// The terminal is not inherited: Go owns rendering; Python only emits NDJSON.
func RunSetupWorker(
	ctx context.Context,
	root, phase string,
	extra []string,
	receive func(Event),
) WorkerResult {
	args := append([]string{"-m", "jarvis_cli", "setup", phase, "--events"}, extra...)
	cmd := pythonCmd(root, args...)
	cmd.Env = append(cmd.Env, "JARVIS_SETUP_EVENTS=1")
	cmd.Stdin = nil
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}

	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return WorkerResult{Err: err}
	}
	stderr, err := cmd.StderrPipe()
	if err != nil {
		return WorkerResult{Err: err}
	}

	if err := cmd.Start(); err != nil {
		return WorkerResult{Err: err}
	}

	doneCh := make(chan struct{})
	go func() {
		_ = DecodeEvents(stdout, receive)
		close(doneCh)
	}()
	go func() {
		_ = DecodeEvents(stderr, func(ev Event) {
			if ev.Event == "log" || ev.Event == "" {
				ev.Event = "log"
				if ev.Level == "" {
					ev.Level = "debug"
				}
			}
			receive(ev)
		})
	}()

	waitErr := make(chan error, 1)
	go func() {
		waitErr <- cmd.Wait()
	}()

	var runErr error
	select {
	case <-ctx.Done():
		_ = killProcessGroup(cmd)
		runErr = ctx.Err()
		<-waitErr
	case err := <-waitErr:
		runErr = err
	}
	<-doneCh

	res := WorkerResult{OK: runErr == nil, Err: runErr}
	if runErr != nil && ctx.Err() != nil {
		res.Message = "cancelled"
		res.Err = fmt.Errorf("setup %s cancelled", phase)
		res.OK = false
	} else if runErr != nil {
		res.Message = runErr.Error()
		res.Err = fmt.Errorf("setup %s: %w", phase, runErr)
		res.OK = false
	}
	return res
}

func killProcessGroup(cmd *exec.Cmd) error {
	if cmd.Process == nil {
		return nil
	}
	pgid, err := syscall.Getpgid(cmd.Process.Pid)
	if err == nil {
		return syscall.Kill(-pgid, syscall.SIGKILL)
	}
	return cmd.Process.Kill()
}

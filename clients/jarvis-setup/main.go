// jarvis — product CLI for setup and capability configuration.
//
//	make setup              # bin/jarvis setup
//	./bin/jarvis config
//	./bin/jarvis config voice
package main

import (
	"fmt"
	"os"

	"github.com/tomihq/jarvis/clients/jarvis-setup/runner"
	"github.com/tomihq/jarvis/clients/jarvis-setup/ui"
)

func main() {
	if len(os.Args) < 2 {
		printUsage()
		os.Exit(2)
	}
	root, err := runner.RepoRoot()
	if err != nil {
		fmt.Fprintf(os.Stderr, "jarvis: %v\n", err)
		os.Exit(1)
	}

	switch os.Args[1] {
	case "setup":
		os.Exit(cmdSetup(root))
	case "config":
		os.Exit(cmdConfig(root, os.Args[2:]))
	case "help", "-h", "--help":
		printUsage()
		os.Exit(0)
	default:
		fmt.Fprintf(os.Stderr, "unknown command: %s\n\n", os.Args[1])
		printUsage()
		os.Exit(2)
	}
}

func printUsage() {
	fmt.Print(`Jarvis

Usage:
  jarvis setup              First-run capability wizard
  jarvis config             Configure capabilities
  jarvis config voice       Install / configure Voice
  jarvis config chat        Chat capability status
`)
}

func cmdSetup(root string) int {
	// Base env must exist before has-valid can read profile config via venv.
	// If already valid, skip wizard.
	if markerReady(root) && runner.HasValidInitialConfig(root) {
		fmt.Println("✓ Jarvis is already set up for this profile.")
		fmt.Println()
		fmt.Println("  Configure capabilities:  jarvis config")
		fmt.Println("  Start:                   make start")
		fmt.Println("  Chat:                    make chat")
		return 0
	}

	res, err := ui.RunSelect(
		"Welcome to Jarvis",
		"How do you plan to communicate with your assistant?",
		[]ui.Choice{
			{
				ID:          "voice+chat",
				Label:       "Voice + Chat",
				Tag:         "Recommended",
				Description: "Full assistant: speak and type",
			},
			{
				ID:          "voice",
				Label:       "Voice",
				Description: "Microphone, wake word, and spoken replies",
			},
			{
				ID:          "chat",
				Label:       "Chat",
				Description: "Type in the terminal or HUD — no voice stack",
			},
		},
	)
	if err != nil {
		fmt.Fprintf(os.Stderr, "jarvis: %v\n", err)
		return 1
	}
	if res.Quit {
		fmt.Println("Setup cancelled.")
		return 1
	}

	fmt.Println()
	if err := runner.RunSetupPhase(root, "base"); err != nil {
		fmt.Fprintf(os.Stderr, "✗ %v\n", err)
		return 1
	}
	fmt.Println()

	switch res.Choice.ID {
	case "voice+chat":
		if code := runVoiceWithRetry(root); code != 0 {
			return code
		}
		fmt.Println()
		if err := runner.RunSetupPhase(root, "chat"); err != nil {
			fmt.Fprintf(os.Stderr, "✗ %v\n", err)
			return 1
		}
	case "voice":
		if code := runVoiceWithRetry(root); code != 0 {
			return code
		}
	case "chat":
		if err := runner.RunSetupPhase(root, "chat"); err != nil {
			fmt.Fprintf(os.Stderr, "✗ %v\n", err)
			return 1
		}
	}

	fmt.Println()
	fmt.Println("✓ Setup complete")
	fmt.Println()
	fmt.Println("  Start Jarvis:  make start")
	fmt.Println("  Open chat:     make chat")
	fmt.Println("  Configure:     jarvis config")
	return 0
}

func markerReady(root string) bool {
	_, err := os.Stat(root + string(os.PathSeparator) + ".setup-complete")
	return err == nil
}

func runVoiceWithRetry(root string) int {
	for {
		err := runner.RunSetupPhase(root, "voice")
		if err == nil {
			return 0
		}
		fmt.Println()
		fmt.Println("Chat")
		fmt.Println("✓ Still available")
		fmt.Println()
		fmt.Println("Voice")
		fmt.Println("✗ Installation or configuration failed")
		fmt.Println()
		fmt.Println("Your existing Chat configuration was not modified.")
		fmt.Println()
		ok, quit, cerr := ui.ConfirmYesNo(
			"Voice setup failed",
			"What would you like to do?",
			"Retry",
			"Cancel",
		)
		if cerr != nil {
			fmt.Fprintf(os.Stderr, "jarvis: %v\n", cerr)
			return 1
		}
		if quit || !ok {
			return 1
		}
		fmt.Println()
	}
}

func cmdConfig(root string, args []string) int {
	if !markerReady(root) {
		fmt.Println("Jarvis is not installed yet.")
		fmt.Println()
		fmt.Println("  Run: make setup")
		return 1
	}

	if len(args) == 0 {
		return configHub(root)
	}
	switch args[0] {
	case "voice":
		return configVoice(root)
	case "chat":
		return configChat(root)
	default:
		fmt.Fprintf(os.Stderr, "unknown config target: %s\n", args[0])
		return 2
	}
}

func configHub(root string) int {
	caps, err := runner.ShowCapabilities(root)
	if err != nil {
		fmt.Fprintf(os.Stderr, "jarvis: %v\n", err)
		return 1
	}
	chat := caps["chat"]
	voice := caps["voice"]

	res, err := ui.RunSelect(
		"Jarvis Configuration",
		fmt.Sprintf(
			"Communication\n\n  %s\n  %s\n\nWhat would you like to configure?",
			ui.FormatCapLine("Chat", chat.Enabled),
			ui.FormatCapLine("Voice", voice.Enabled),
		),
		[]ui.Choice{
			{ID: "voice", Label: "Voice"},
			{ID: "chat", Label: "Chat"},
			{ID: "back", Label: "Back"},
		},
	)
	if err != nil {
		fmt.Fprintf(os.Stderr, "jarvis: %v\n", err)
		return 1
	}
	if res.Quit || res.Choice.ID == "back" {
		return 0
	}
	switch res.Choice.ID {
	case "voice":
		return configVoice(root)
	case "chat":
		return configChat(root)
	}
	return 0
}

func configChat(root string) int {
	caps, _ := runner.ShowCapabilities(root)
	chat := caps["chat"]
	fmt.Println()
	fmt.Println("Chat Configuration")
	fmt.Println()
	fmt.Printf("  Status:   %s\n", ui.FormatCapLine("Chat", chat.Enabled))
	fmt.Printf("  Installed: %v\n", chat.Installed)
	fmt.Println()
	if err := runner.RunSetupPhase(root, "chat"); err != nil {
		fmt.Fprintf(os.Stderr, "✗ %v\n", err)
		return 1
	}
	return 0
}

func configVoice(root string) int {
	caps, err := runner.ShowCapabilities(root)
	if err != nil {
		fmt.Fprintf(os.Stderr, "jarvis: %v\n", err)
		return 1
	}
	voice := caps["voice"]

	if !voice.Installed {
		subtitle := `Voice isn't installed on this machine yet.

To enable voice, Jarvis needs to install:

  • Whisper
  • Wake word detection
  • Speaker verification
  • Text-to-speech
  • Audio support

This will download additional dependencies.`
		ok, quit, cerr := ui.ConfirmYesNo(
			"Voice Configuration",
			subtitle,
			"Install and configure Voice",
			"Cancel",
		)
		if cerr != nil {
			fmt.Fprintf(os.Stderr, "jarvis: %v\n", cerr)
			return 1
		}
		if quit || !ok {
			return 0
		}
		fmt.Println()
		return runVoiceWithRetry(root)
	}

	// installed — configure / reconfigure (enable via enroll)
	label := "Configure Voice"
	if voice.Enabled {
		label = "Reconfigure Voice"
	}
	ok, quit, cerr := ui.ConfirmYesNo(
		"Voice Configuration",
		fmt.Sprintf(
			"%s\n\nThis will run voice enrollment.",
			ui.FormatCapLine("Voice", voice.Enabled),
		),
		label,
		"Cancel",
	)
	if cerr != nil {
		fmt.Fprintf(os.Stderr, "jarvis: %v\n", cerr)
		return 1
	}
	if quit || !ok {
		return 0
	}
	fmt.Println()
	return runVoiceWithRetry(root)
}

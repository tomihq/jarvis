// jarvis — product CLI for setup and capability configuration.
//
//	make setup              # bin/jarvis setup
//	./bin/jarvis config
//	./bin/jarvis config voice
package main

import (
	"fmt"
	"os"
	"path/filepath"

	"github.com/tomihq/jarvis/clients/design"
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
		fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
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
		fmt.Fprintln(os.Stderr, design.ErrLine("unknown command: "+os.Args[1]))
		fmt.Fprintln(os.Stderr)
		printUsage()
		os.Exit(2)
	}
}

func printUsage() {
	fmt.Println(design.RenderBrand(56, false, "SETUP // CONFIG"))
	fmt.Println()
	fmt.Println(design.Label.Render("USAGE"))
	fmt.Println(design.DimKeyValue("jarvis setup", "First-run capability wizard"))
	fmt.Println(design.DimKeyValue("jarvis config", "Configure capabilities"))
	fmt.Println(design.DimKeyValue("jarvis config voice", "Install / configure Voice"))
	fmt.Println(design.DimKeyValue("jarvis config chat", "Chat capability status"))
	fmt.Println()
}

func cmdSetup(root string) int {
	if markerReady(root) && runner.HasValidInitialConfig(root) {
		design.PrintOk("Jarvis is already set up for this profile.")
		fmt.Println()
		fmt.Println(design.DimKeyValue("Configure", "jarvis config"))
		fmt.Println(design.DimKeyValue("Start", "make start"))
		fmt.Println(design.DimKeyValue("Chat", "make chat"))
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
		fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
		return 1
	}
	if res.Quit {
		design.PrintInfo("Setup cancelled.")
		return 1
	}

	fmt.Println()
	if err := runner.RunSetupPhase(root, "base"); err != nil {
		fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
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
			fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
			return 1
		}
	case "voice":
		if code := runVoiceWithRetry(root); code != 0 {
			return code
		}
	case "chat":
		if err := runner.RunSetupPhase(root, "chat"); err != nil {
			fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
			return 1
		}
	}

	fmt.Println()
	design.PrintOk("Setup complete")
	fmt.Println()
	fmt.Println(design.DimKeyValue("Start Jarvis", "make start"))
	fmt.Println(design.DimKeyValue("Open chat", "make chat"))
	fmt.Println(design.DimKeyValue("Configure", "jarvis config"))
	return 0
}

func markerReady(root string) bool {
	_, err := os.Stat(filepath.Join(root, ".setup-complete"))
	return err == nil
}

func runVoiceWithRetry(root string) int {
	for {
		err := runner.RunSetupPhase(root, "voice")
		if err == nil {
			return 0
		}
		fmt.Println()
		fmt.Println(design.SectionTitle("Chat"))
		design.PrintOk("Still available")
		fmt.Println()
		fmt.Println(design.SectionTitle("Voice"))
		design.PrintErr("Installation or configuration failed")
		fmt.Println()
		design.PrintInfo("Your existing Chat configuration was not modified.")
		fmt.Println()
		ok, quit, cerr := ui.ConfirmYesNo(
			"Voice setup failed",
			"What would you like to do?",
			"Retry",
			"Cancel",
		)
		if cerr != nil {
			fmt.Fprintln(os.Stderr, design.ErrLine(cerr.Error()))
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
		design.PrintInfo("Jarvis is not installed yet.")
		fmt.Println()
		fmt.Println(design.DimKeyValue("Run", "make setup"))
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
		fmt.Fprintln(os.Stderr, design.ErrLine("unknown config target: "+args[0]))
		return 2
	}
}

func configHub(root string) int {
	caps, err := runner.ShowCapabilities(root)
	if err != nil {
		fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
		return 1
	}
	chat := caps["chat"]
	voice := caps["voice"]

	res, err := ui.RunSelect(
		"Jarvis Configuration",
		fmt.Sprintf(
			"Communication\n\n  %s\n  %s\n\nWhat would you like to configure?",
			design.FormatCapLine("Chat", chat.Enabled),
			design.FormatCapLine("Voice", voice.Enabled),
		),
		[]ui.Choice{
			{ID: "voice", Label: "Voice"},
			{ID: "chat", Label: "Chat"},
			{ID: "back", Label: "Back"},
		},
	)
	if err != nil {
		fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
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
	fmt.Println(design.RenderBrand(56, true, "SETUP // CHAT"))
	fmt.Println()
	fmt.Println(design.SectionTitle("Chat Configuration"))
	fmt.Println()
	fmt.Println("  " + design.RenderCapLine("Chat", chat.Enabled))
	fmt.Println(design.DimKeyValue("Installed", fmt.Sprintf("%v", chat.Installed)))
	fmt.Println()
	if err := runner.RunSetupPhase(root, "chat"); err != nil {
		fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
		return 1
	}
	return 0
}

func configVoice(root string) int {
	caps, err := runner.ShowCapabilities(root)
	if err != nil {
		fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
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
			fmt.Fprintln(os.Stderr, design.ErrLine(cerr.Error()))
			return 1
		}
		if quit || !ok {
			return 0
		}
		fmt.Println()
		return runVoiceWithRetry(root)
	}

	label := "Configure Voice"
	if voice.Enabled {
		label = "Reconfigure Voice"
	}
	ok, quit, cerr := ui.ConfirmYesNo(
		"Voice Configuration",
		fmt.Sprintf(
			"%s\n\nThis will run voice enrollment.",
			design.FormatCapLine("Voice", voice.Enabled),
		),
		label,
		"Cancel",
	)
	if cerr != nil {
		fmt.Fprintln(os.Stderr, design.ErrLine(cerr.Error()))
		return 1
	}
	if quit || !ok {
		return 0
	}
	fmt.Println()
	return runVoiceWithRetry(root)
}

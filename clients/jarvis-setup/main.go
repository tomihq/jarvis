// jarvis — product CLI for setup and capability configuration.
//
//	make setup              # bin/jarvis setup
//	./bin/jarvis config
//	./bin/jarvis config voice
package main

import (
	"fmt"
	"io"
	"os"
	"os/exec"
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
	fmt.Println(design.DimKeyValue("jarvis config model", "Choose a local or cloud model"))
	fmt.Println()
}

func cmdSetup(root string) int {
	if markerReady(root) && runner.HasValidInitialConfig(root) {
		design.PrintOk("Jarvis is already set up for this profile.")
		showSetupNextSteps(root)
		return 0
	}

	res, err := ui.RunSelect(
		"Welcome to Jarvis",
		"How do you plan to communicate with your assistant?",
		[]ui.Choice{
			{
				ID:          "chat",
				Label:       "Chat",
				Tag:         "Recommended",
				Description: "Try Jarvis in the terminal without setting up a microphone",
			},
			{
				ID:          "voice+chat",
				Label:       "Voice + Chat",
				Description: "Speak and type",
			},
			{
				ID:          "voice",
				Label:       "Voice",
				Description: "Microphone, wake word, and spoken replies",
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

	phases := runner.SetupPhases(res.Choice.ID)
	if len(phases) == 0 {
		fmt.Fprintln(os.Stderr, design.ErrLine("unknown setup choice: "+res.Choice.ID))
		return 1
	}
	for _, phase := range phases {
		switch phase {
		case "core":
			if err := ui.RunSetupPhase(root, "core", "Installing core"); err != nil {
				fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
				return 1
			}
			if code := configModel(root); code != 0 {
				return code
			}
		case "voice":
			if code := runVoiceWithRetry(root); code != 0 {
				return code
			}
		case "chat":
			if err := ui.RunSetupPhase(root, "chat", "Configuring Chat"); err != nil {
				fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
				return 1
			}
		default:
			fmt.Fprintln(os.Stderr, design.ErrLine("unknown setup phase: "+phase))
			return 1
		}
	}

	fmt.Println()
	design.PrintOk("Setup complete")
	showSetupNextSteps(root)
	return 0
}

func showSetupNextSteps(root string) {
	caps, err := runner.ShowCapabilities(root)
	if err != nil {
		fmt.Fprintln(os.Stderr, design.ErrLine("Could not read enabled modes. See Quick start in README.md."))
	}
	writeSetupNextSteps(os.Stdout, caps)
}

func writeSetupNextSteps(out io.Writer, caps runner.Capabilities) {
	fmt.Fprintln(out)
	if caps["chat"].Enabled {
		fmt.Fprintln(out, design.DimKeyValue("Open terminal chat", "make chat"))
		fmt.Fprintln(out, `Type "Hi Jarvis, what can you do?" and press Enter.`)
	} else if caps["voice"].Enabled {
		fmt.Fprintln(out, design.DimKeyValue("Start Jarvis", "make start"))
	}
	if caps["voice"].Enabled {
		fmt.Fprintln(out, `Once Jarvis is ready, say "Hey Jarvis", then "What's your name?"`)
	}
	fmt.Fprintln(out, design.DimKeyValue("Model setup and help", "Quick start in README.md"))
	fmt.Fprintln(out, design.DimKeyValue("Configure", "make config"))
}

func markerReady(root string) bool {
	_, err := os.Stat(filepath.Join(root, ".setup-complete"))
	return err == nil
}

func runVoiceWithRetry(root string) int {
	for {
		err := ui.RunSetupPhase(root, "voice", "Configuring Voice")
		if err == nil {
			return 0
		}
		if err.Error() == "cancelled" {
			design.PrintInfo("Voice setup cancelled.")
			return 1
		}
		ok, quit, cerr := ui.ConfirmYesNo(
			"Voice setup failed",
			"Chat\n✓ Still available\n\nVoice\n✗ Installation or configuration failed\n\nYour existing Chat configuration was not modified.\n\nWhat would you like to do?",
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
	case "model":
		return configModel(root)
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
			{ID: "model", Label: "Model"},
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
	case "model":
		return configModel(root)
	}
	return 0
}

func configModel(root string) int {
	if err := runner.ConfigureModel(root); err != nil {
		if _, ok := err.(*exec.ExitError); !ok {
			fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
		}
		return 1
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
	if err := ui.RunSetupPhase(root, "chat", "Configuring Chat"); err != nil {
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

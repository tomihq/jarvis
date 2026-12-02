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
	case "doctor":
		if err := runner.RunDoctor(root, os.Args[2:]); err != nil {
			if _, ok := err.(*exec.ExitError); !ok {
				fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
			}
			os.Exit(1)
		}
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
	fmt.Println(design.DimKeyValue("jarvis setup", "Set up and test Jarvis"))
	fmt.Println(design.DimKeyValue("jarvis doctor", "Diagnose the active profile"))
	fmt.Println(design.DimKeyValue("jarvis config", "Configure capabilities"))
	fmt.Println(design.DimKeyValue("jarvis config voice", "Install / configure Voice"))
	fmt.Println(design.DimKeyValue("jarvis config chat", "Chat capability status"))
	fmt.Println(design.DimKeyValue("jarvis config model", "Choose a local or cloud model"))
	fmt.Println()
}

func cmdSetup(root string) int {
	progress, err := runner.ReadSetupProgress(root, "")
	if err != nil {
		fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
		return 1
	}
	if progress.Mode == "" && progress.CoreReady && (progress.ChatEnabled || progress.VoiceEnabled) {
		design.PrintOk("Jarvis is already set up for this profile.")
		showSetupNextSteps(root)
		return 0
	}

	if progress.Mode == "" || len(progress.PendingPhases()) > 0 {
		mode, err := chooseMode(progress.Mode)
		if err != nil {
			fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
			return 1
		}
		if mode == "" {
			design.PrintInfo("Setup cancelled.")
			return 1
		}
		progress, err = runner.ReadSetupProgress(root, mode)
		if err != nil {
			fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
			return 1
		}
	} else {
		design.PrintInfo("Resuming setup. Completed steps are saved.")
	}

	stages := progress.PendingPhases()
	for _, phase := range stages {
		switch phase {
		case "core":
			if err := ui.RunSetupPhase(root, "core", "Installing core"); err != nil {
				return setupInterrupted(err)
			}
		case "model":
			if code := setupModel(root); code != 0 {
				return code
			}
		case "chat":
			if err := ui.RunSetupPhase(root, "chat", "Enabling Chat"); err != nil {
				return setupInterrupted(err)
			}
		case "voice":
			if code := runVoiceWithRetry(root, progress.ChatEnabled || progress.Mode == "voice+chat", "make setup"); code != 0 {
				return code
			}
		}
	}
	progress, err = runner.ReadSetupProgress(root, "complete")
	if err != nil {
		return setupInterrupted(err)
	}
	fmt.Println()
	design.PrintOk("Setup complete")
	return offerFirstConversation(root, progress.ChatEnabled, progress.VoiceEnabled)
}

func chooseMode(pending string) (string, error) {
	title := "Welcome to Jarvis"
	subtitle := "How do you plan to communicate with your assistant?"
	choices := []ui.Choice{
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
	}
	if pending != "" {
		title = "Resume Jarvis setup"
		subtitle = "Continue where you left off or change how you use Jarvis."
		for i, choice := range choices {
			if choice.ID == pending {
				copy(choices[1:i+1], choices[:i])
				choices[0] = ui.Choice{
					ID: pending, Label: "Resume " + choice.Label,
					Description: "Skip the steps you already completed",
				}
				break
			}
		}
	}
	res, err := ui.RunSelect(
		title, subtitle, choices,
	)
	if err != nil {
		return "", err
	}
	if res.Quit {
		return "", nil
	}
	return res.Choice.ID, nil
}

func setupInterrupted(err error) int {
	if err != nil {
		fmt.Fprintln(os.Stderr, design.ErrLine(err.Error()))
	}
	design.PrintInfo("Run make setup to resume, or ./bin/jarvis doctor to diagnose.")
	return 1
}

func setupModel(root string) int {
	for {
		if configModel(root) == 0 {
			return 0
		}
		retry, quit, err := ui.ConfirmYesNo(
			"Model setup paused",
			"Try again to change the model or provider. Installation progress is saved.",
			"Try again", "Finish later",
		)
		if err != nil || quit || !retry {
			return setupInterrupted(err)
		}
	}
}

func offerFirstConversation(root string, chat, voice bool) int {
	target, label, prompt := "chat", "Open chat", `Type "Hi Jarvis, what can you do?" and press Enter.`
	if !chat && voice {
		target, label, prompt = "start", "Start Jarvis", `Say "Hey Jarvis", then "What's your name?"`
	}
	open, quit, err := ui.ConfirmYesNo("First conversation", prompt, label, "Later")
	if err != nil {
		return setupInterrupted(err)
	}
	if quit || !open {
		showSetupNextSteps(root)
		return 0
	}

	if target == "chat" {
		fmt.Println(prompt)
	}
	if err := runner.Launch(root, target); err != nil {
		fmt.Fprintln(os.Stderr, design.ErrLine("Could not start Jarvis. Run ./bin/jarvis doctor and make logs."))
		return 1
	}
	if target == "start" {
		fmt.Println(prompt)
	}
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

func runVoiceWithRetry(root string, chatAvailable bool, resumeCommand string) int {
	for {
		err := ui.RunSetupPhase(root, "voice", "Configuring Voice")
		if err == nil {
			return 0
		}
		subtitle := err.Error()
		if chatAvailable {
			subtitle += "\n\nChat is ready. Run make chat to use it."
		}
		subtitle += fmt.Sprintf("\n\nRun %s later to finish Voice.", resumeCommand)
		ok, quit, cerr := ui.ConfirmYesNo(
			"Voice setup paused",
			subtitle,
			"Retry",
			"Finish later",
		)
		if cerr != nil {
			fmt.Fprintln(os.Stderr, design.ErrLine(cerr.Error()))
			return 1
		}
		if quit || !ok {
			design.PrintInfo(fmt.Sprintf("Run %s to finish Voice.", resumeCommand))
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
	chatAvailable := caps["chat"].Enabled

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
		return runVoiceWithRetry(root, chatAvailable, "make voice")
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
	return runVoiceWithRetry(root, chatAvailable, "make voice")
}

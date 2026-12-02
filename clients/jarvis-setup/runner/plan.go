package runner

import "slices"

// SetupPhases returns ordered worker phases for a wizard capability choice.
func SetupPhases(choice string) []string {
	switch choice {
	case "chat":
		return []string{"core", "model", "chat"}
	case "voice":
		return []string{"core", "model", "voice"}
	case "voice+chat":
		return []string{"core", "model", "chat", "voice"}
	default:
		return nil
	}
}

type SetupProgress struct {
	Mode          string `json:"mode"`
	CoreReady     bool   `json:"core_ready"`
	ModelVerified bool   `json:"model_verified"`
	ChatEnabled   bool   `json:"chat_enabled"`
	VoiceEnabled  bool   `json:"voice_enabled"`
}

func (p SetupProgress) PendingPhases() []string {
	return slices.DeleteFunc(SetupPhases(p.Mode), func(phase string) bool {
		switch phase {
		case "core":
			return p.CoreReady
		case "model":
			return p.ModelVerified
		case "chat":
			return p.ChatEnabled
		case "voice":
			return p.VoiceEnabled
		default:
			return false
		}
	})
}

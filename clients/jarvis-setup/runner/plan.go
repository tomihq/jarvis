package runner

// SetupPhases returns ordered worker phases for a wizard capability choice.
//
//	chat       → core + chat
//	voice      → core + voice
//	voice+chat → core + voice + chat
func SetupPhases(choice string) []string {
	switch choice {
	case "chat":
		return []string{"core", "chat"}
	case "voice":
		return []string{"core", "voice"}
	case "voice+chat":
		return []string{"core", "voice", "chat"}
	default:
		return nil
	}
}

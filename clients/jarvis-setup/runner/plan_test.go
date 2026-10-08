package runner

import (
	"reflect"
	"testing"
)

func TestSetupPhasesMatrix(t *testing.T) {
	cases := []struct {
		choice string
		want   []string
	}{
		{"chat", []string{"core", "chat"}},
		{"voice", []string{"core", "voice"}},
		{"voice+chat", []string{"core", "voice", "chat"}},
		{"unknown", nil},
	}
	for _, tc := range cases {
		got := SetupPhases(tc.choice)
		if !reflect.DeepEqual(got, tc.want) {
			t.Fatalf("SetupPhases(%q)=%v want %v", tc.choice, got, tc.want)
		}
	}
}

func TestSetupPhasesChatNeverIncludesVoice(t *testing.T) {
	for _, p := range SetupPhases("chat") {
		if p == "voice" {
			t.Fatal("chat choice must not install voice")
		}
	}
}

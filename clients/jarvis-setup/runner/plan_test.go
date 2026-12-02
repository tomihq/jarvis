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
		{"chat", []string{"core", "model", "chat"}},
		{"voice", []string{"core", "model", "voice"}},
		{"voice+chat", []string{"core", "model", "chat", "voice"}},
		{"unknown", nil},
	}
	for _, tc := range cases {
		got := SetupPhases(tc.choice)
		if !reflect.DeepEqual(got, tc.want) {
			t.Fatalf("SetupPhases(%q)=%v want %v", tc.choice, got, tc.want)
		}
	}
}

func TestPendingPhasesResumeAfterVoiceCancellation(t *testing.T) {
	p := SetupProgress{Mode: "voice+chat", CoreReady: true, ModelVerified: true, ChatEnabled: true}
	want := []string{"voice"}
	if got := p.PendingPhases(); !reflect.DeepEqual(got, want) {
		t.Fatalf("resuming would run %v; want %v", got, want)
	}
}

func TestSetupPhasesChatNeverIncludesVoice(t *testing.T) {
	for _, p := range SetupPhases("chat") {
		if p == "voice" {
			t.Fatal("chat choice must not install voice")
		}
	}
}

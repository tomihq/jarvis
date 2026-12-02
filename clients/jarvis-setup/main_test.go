package main

import (
	"bytes"
	"strings"
	"testing"

	"github.com/tomihq/jarvis/clients/jarvis-setup/runner"
)

func TestWriteSetupNextSteps(t *testing.T) {
	tests := []struct {
		name    string
		caps    runner.Capabilities
		want    []string
		exclude []string
	}{
		{
			name:    "chat only",
			caps:    runner.Capabilities{"chat": {Installed: true, Enabled: true}, "voice": {Installed: true}},
			want:    []string{"make chat", "press Enter"},
			exclude: []string{"make start", "Hey Jarvis"},
		},
		{
			name:    "voice only",
			caps:    runner.Capabilities{"voice": {Installed: true, Enabled: true}},
			want:    []string{"make start", "Hey Jarvis"},
			exclude: []string{"make chat", "press Enter"},
		},
		{
			name: "chat and voice",
			caps: runner.Capabilities{
				"chat":  {Installed: true, Enabled: true},
				"voice": {Installed: true, Enabled: true},
			},
			want:    []string{"make chat", "press Enter", "Hey Jarvis"},
			exclude: []string{"make start"},
		},
		{
			name:    "no enabled modes",
			exclude: []string{"make chat", "make start", "Hey Jarvis", "press Enter"},
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			var out bytes.Buffer
			writeSetupNextSteps(&out, tt.caps)
			got := out.String()

			for _, want := range append(tt.want, "README.md", "make config") {
				if !strings.Contains(got, want) {
					t.Errorf("expected %q in %q", want, got)
				}
			}
			for _, exclude := range tt.exclude {
				if strings.Contains(got, exclude) {
					t.Errorf("unexpected %q in %q", exclude, got)
				}
			}
		})
	}
}

package runner

import (
	"strings"
	"testing"
)

func TestDecodeEvents(t *testing.T) {
	input := strings.Join([]string{
		`{"event":"phase_started","id":"core_deps","label":"Core dependencies"}`,
		`{"event":"progress","id":"core_deps","value":0.5,"message":"Downloading torch…","eta_seconds":90}`,
		`not-json-line`,
		`{"event":"done","ok":true}`,
		"",
	}, "\n")

	var got []Event
	err := DecodeEvents(strings.NewReader(input), func(ev Event) {
		got = append(got, ev)
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 4 {
		t.Fatalf("got %d events, want 4", len(got))
	}
	if got[0].Event != "phase_started" || got[0].ID != "core_deps" {
		t.Fatalf("unexpected first event: %+v", got[0])
	}
	if got[1].Value == nil || *got[1].Value != 0.5 {
		t.Fatalf("unexpected progress: %+v", got[1])
	}
	if got[1].EtaSeconds == nil || *got[1].EtaSeconds != 90 {
		t.Fatalf("unexpected eta: %+v", got[1])
	}
	if got[2].Event != "log" || got[2].Message != "not-json-line" {
		t.Fatalf("unexpected fallback log: %+v", got[2])
	}
	if got[3].OK == nil || !*got[3].OK {
		t.Fatalf("unexpected done: %+v", got[3])
	}
}

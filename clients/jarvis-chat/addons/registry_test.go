package addons

import "testing"

func TestFilterAndDispatch(t *testing.T) {
	r := Default()
	hits := r.Filter("we")
	if len(hits) != 1 || hits[0].Name != "weather" {
		t.Fatalf("filter we: %+v", hits)
	}
	res := r.Dispatch("/clear", Env{})
	if !res.Handled || !res.ClearTranscript {
		t.Fatalf("clear: %+v", res)
	}
	res = r.Dispatch("/mode both", Env{})
	if res.SetMode != "both" {
		t.Fatalf("mode: %+v", res)
	}
	res = r.Dispatch("hello", Env{})
	if res.Handled {
		t.Fatal("plain text should not be handled")
	}
	res = r.Dispatch("/nope", Env{})
	if !res.Handled || res.Err == "" {
		t.Fatalf("unknown: %+v", res)
	}
}

func TestMenuComplete(t *testing.T) {
	r := Default()
	var m Menu
	m.Sync("/c", r)
	if !m.Visible() {
		t.Fatal("expected menu for /c")
	}
	// Prefer clear over… only clear matches "c" among builtins? 
	// clear, and that's it for prefix c (quit has no c). cls is alias.
	found := false
	for _, a := range m.Items {
		if a.Name == "clear" {
			found = true
		}
	}
	if !found {
		t.Fatalf("items: %+v", m.Items)
	}
	m.Sync("/mode x", r)
	if m.Visible() {
		t.Fatal("menu should hide once args start")
	}
}

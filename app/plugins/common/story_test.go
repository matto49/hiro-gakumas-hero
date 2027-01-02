package common

import "testing"

// 存着的写法 ↔ 要等的类：旧的 skip / stop 照旧，没设和认不出按默认（凑数剧情跳过，其余等）。
func TestStorySetting(t *testing.T) {
	for in, want := range map[string]StoryWaits{"": StoryDefault, "skip": StoryNone, "stop": StoryAll, "S,A,B,X": StoryDefault, " x, s ": "SX", "S,Q": StoryDefault, "S,": StoryDefault} {
		if got := ParseStory(in); got != want {
			t.Errorf("%q：%q，要 %q", in, got, want)
		}
	}
	for w, want := range map[StoryWaits]string{StoryDefault: "S,A,B,X", StoryAll: "stop", StoryNone: "skip", "S": "S"} {
		if got := w.Setting(); got != want || ParseStory(got) != w {
			t.Errorf("%q 存成 %q，要 %q", w, got, want)
		}
	}
	if got := StoryDefault.With("C", true).With("S", false); got != "ABCX" {
		t.Errorf("%q", got)
	}
	for w, want := range map[StoryWaits]string{StoryAll: "全部暂停等待", StoryNone: "全部自动跳过", StoryDefault: "自动跳过凑数剧情，其余暂停等待"} {
		if got := w.Text(); got != want {
			t.Errorf("%q：%q", w, got)
		}
	}
}

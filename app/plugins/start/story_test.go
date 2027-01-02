package start

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/matto49/hiro-gakumas-hero/app/hiroapi"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/common"
)

func withStory(t *testing.T, saved string) {
	t.Helper()
	old := common.StorySetting
	common.StorySetting = func() string { return saved }
	t.Cleanup(func() { common.StorySetting = old })
}

// 未读剧情：初始值照设置；改了只管这一局，发 --unread-story，和默认一样时不带；红字跟着出、恢复默认会清掉。
func TestStoryOnlyThisRun(t *testing.T) {
	withStory(t, "")
	h, p, tt := startPage(t, "")
	const red, unsure = "将跳过重要未读剧情", "可能跳过重要未读剧情"
	if tt.HasText(red) || tt.HasText(unsure) || tt.HasText("恢复默认") {
		t.Fatalf("默认不该有红字：%q", tt.Texts())
	}
	if got := startWith(t, h, tt, "篠澤広"); strings.Contains(got, "unread-story") {
		t.Errorf("没改不带：%q", got)
	}
	tap(t, tt, "重要剧情：等待", "未识别剧情：等待")
	if !tt.HasText(red) || !tt.HasText(unsure) || !tt.HasText("已修改") {
		t.Errorf("%q", tt.Texts())
	}
	if got := startWith(t, h, tt, ""); !strings.Contains(got, "--unread-story A,B ") {
		t.Errorf("%q", got)
	}
	tap(t, tt, "继续培育") // 继续培育也有这一组
	if got := startWith(t, h, tt, ""); !strings.Contains(got, "--command resume") || !strings.Contains(got, "--unread-story A,B ") {
		t.Errorf("%q", got)
	}
	tap(t, tt, "恢复默认")
	if tt.HasText(red) || strings.Contains(startWith(t, h, tt, ""), "unread-story") {
		t.Errorf("恢复默认：%q", tt.Texts())
	}
	tap(t, tt, "凑数剧情：跳过")
	if got := startWith(t, h, tt, ""); !strings.Contains(got, "--unread-story stop") {
		t.Errorf("%q", got)
	}
	p.OnJobEnd(h, "a", &plugin.JobView{Job: &plugin.Job{Kind: "hajime"}})
	tt.Frame()
	if got := startWith(t, h, tt, ""); strings.Contains(got, "unread-story") {
		t.Errorf("只管一局：%q", got)
	}
}

// 以前设成全部跳过的：打开就是全跳，改一类只发这一类。
func TestStoryFollowsSavedSetting(t *testing.T) {
	withStory(t, "skip")
	h, _, tt := startPage(t, "")
	tap(t, tt, "一般剧情：跳过")
	if got := startWith(t, h, tt, "篠澤広"); !strings.Contains(got, "--unread-story B ") {
		t.Errorf("%q", got)
	}
}

func TestStoryRowOnCard(t *testing.T) {
	if _, ok := storyRow(map[string]string{}); ok {
		t.Error("没带就不出这一行")
	}
	if row, ok := storyRow(map[string]string{"unread-story": "A,B"}); !ok || row != [2]string{"未读剧情", "自动跳过重要剧情、凑数剧情、未识别剧情，其余暂停等待"} {
		t.Errorf("%v", row)
	}
}

// 首页「再打一把」：上一局单独改的未读剧情不带过来。
func TestReplayDropsStoryOverride(t *testing.T) {
	h, s := host(), &state{}
	h.HomeDir = t.TempDir()
	h.Resp["run status"] = hiroapi.Result{OK: true, Data: json.RawMessage(`{"current":null,"recent":[{"id":"j1","kind":"hajime","state":"done","started_at":1763900000,"params":{"idol":"i_card-skin-ttmr-3-0012","difficulty":"pro","unread_story":"skip"}}]}`)}
	cat := common.Shared
	cat.Reset()
	for range 3 {
		for _, r := range s.replays(h, cat) {
			r.run(h)
		}
	}
	if len(h.RunArgs_) == 0 || strings.Contains(strings.Join(h.RunArgs_[0], " "), "unread-story") {
		t.Errorf("%v", h.RunArgs_)
	}
}

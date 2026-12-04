package start

import (
	"path/filepath"
	"strings"
	"testing"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/plugins/plugintest"
)

// 开局页「使用双倍券」（12-04）：缺省用；取消勾选后发 --boost off，并且下次打开照旧；接着打不出这一项。
func TestBoostCheckboxDefaultsOnAndPersists(t *testing.T) {
	h, p := host(), New()
	h.HomeDir = t.TempDir()
	tt := ui.NewTester(plugintest.PageView(p, h, ""), 560, 760)
	if err := tt.Click("初"); err != nil {
		t.Fatal(err)
	}
	if !tt.HasText("使用双倍券") {
		t.Fatalf("新开一局要有「使用双倍券」：%q", tt.Texts())
	}
	if err := tt.Click("篠澤広"); err != nil {
		t.Fatalf("偶像列表：%v %q", err, tt.Texts())
	}
	if err := tt.Click("使用双倍券"); err != nil {
		t.Fatal(err)
	}
	if err := tt.Click("开始"); err != nil {
		t.Fatal(err)
	}
	if len(h.RunArgs_) != 1 || !strings.Contains(strings.Join(h.RunArgs_[0], " "), "--boost off") {
		t.Fatalf("取消勾选后要发 --boost off：%v", h.RunArgs_)
	}
	ss := searchState{}
	ss.load(h)
	if ss.useBoost() || filepath.Base(ss.path) != "start-prefs.json" {
		t.Errorf("「不用」要存下来：%+v", ss)
	}
	if err := tt.Click("接着游戏里正在进行的培育"); err != nil {
		t.Fatal(err)
	}
	if tt.HasText("使用双倍券") {
		t.Error("接着打不选双倍券")
	}
}

func TestBoostDefaultArgsAndRow(t *testing.T) {
	var ss searchState
	if got := strings.Join(ss.boostArgs(), " "); got != "--boost on" {
		t.Errorf("缺省 %q", got)
	}
	if row, ok := boostRow(map[string]string{"boost": "off"}); !ok || row != [2]string{"双倍券", "不用"} {
		t.Errorf("确认卡 %v %v", row, ok)
	}
	if _, ok := boostRow(map[string]string{}); ok {
		t.Error("没带 --boost 不出这一行")
	}
	p := ss.withBoost(map[string]any{"idol": "x"})
	if p["boost"] != "on" || p["idol"] != "x" {
		t.Errorf("再打一把带上选择：%v", p)
	}
}

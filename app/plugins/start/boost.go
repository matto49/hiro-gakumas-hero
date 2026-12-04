package start

import (
	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/plugin"
)

// 开局页「使用双倍券」（12-04 用户）：開始確認页「獲得量上昇アイテム」两项（ノート数 / 支援強化Pt）勾不勾「使う」。
// 原来程序写死「不勾」，玩家事先勾上的也被点掉。发起新的一局时总是带 --boost on / off；缺省勾上。
// 选择和「考试出牌」一起记在 HIRO_HOME/start-prefs.json。

// useBoost 是现在选的「使用双倍券」（没选过按缺省：用）。
func (ss *searchState) useBoost() bool {
	return ss.boost == nil || *ss.boost
}

// boostArgs 是 --boost 参数。
func (ss *searchState) boostArgs() []string {
	if ss.useBoost() {
		return []string{"--boost", "on"}
	}
	return []string{"--boost", "off"}
}

// drawBoost 画「使用双倍券」那一行（只在新开一局时出现）。
func (ss *searchState) drawBoost(c *ui.Context, h plugin.Host) {
	ss.load(h)
	on := ss.useBoost()
	ui.Row(c).Key("boost").Children(func() {
		ui.Checkbox(c, &on, "使用双倍券")
	}).Tooltip("開始確認页「獲得量上昇アイテム」两项（ノート数 / 支援強化Pt）都勾上「使う」；不勾就都不用。")
	if on != ss.useBoost() {
		ss.boost = &on
		ss.save()
	}
}

// boostRow 是确认卡上「双倍券」那一行。没带 --boost 时 ok=false。
func boostRow(flags map[string]string) ([2]string, bool) {
	switch flags["boost"] {
	case "on":
		return [2]string{"双倍券", "使用"}, true
	case "off":
		return [2]string{"双倍券", "不用"}, true
	}
	return [2]string{}, false
}

// withBoost 是带上现在「使用双倍券」选择的一份参数（首页「再打一把」按上次参数重开时用：旧记录没有 boost）。
func (ss *searchState) withBoost(params map[string]any) map[string]any {
	out := make(map[string]any, len(params)+1)
	for k, v := range params {
		out[k] = v
	}
	out["boost"] = ss.boostArgs()[1]
	return out
}

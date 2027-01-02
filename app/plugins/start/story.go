package start

import (
	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/kit"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/common"
)

// 开局页「本局设置」里的未读剧情：五类各一个小按钮，点一下换「等待 / 跳过」，只管这一局。

// waits 是这一局要暂停等待的类：默认值加上这一局改的。
func (ss *searchState) waits() common.StoryWaits {
	w := common.Story()
	for id, wait := range ss.story {
		w = w.With(id, wait)
	}
	return w
}

// storyArgs 是 --unread-story；和默认一样时不带（任务启动时按设置）。
func (ss *searchState) storyArgs() []string {
	if w := ss.waits(); w != common.Story() {
		return []string{"--unread-story", w.Setting()}
	}
	return nil
}

func (s *state) storyRows(c *ui.Context, h plugin.Host) {
	ss, w := &s.search, s.search.waits()
	group(c, "未读剧情", func() {
		if w != common.Story() {
			kit.Tag(c, "已修改", kit.BrandInk, kit.BrandT).Shrink(0)
		}
		if link(c, "run-story-help", "类别说明 ›") {
			h.OpenPanel("settings", "story")
		}
	})
	ui.Row(c).Key("run-story").Gap(kit.S2).Padding(kit.S3, kit.S4, kit.S2, kit.S4).Children(func() {
		for _, k := range common.StoryKinds {
			wait := w.Has(k.ID)
			if storyButton(c, k, &wait) {
				if ss.story == nil {
					ss.story = map[string]bool{}
				}
				ss.story[k.ID] = wait
			}
		}
	})
	for _, k := range common.StoryKinds {
		common.StoryWarning(c, w, k.ID)
	}
	optNote(c, "仅针对游戏本身未自动跳过的剧情，一般为未读剧情")
}

// storyButton 是一类：字母、短名、现在等还是跳；点了返回 true（*wait 已换）。
func storyButton(c *ui.Context, k common.StoryKind, wait *bool) bool {
	bg, line, ink, does := kit.Surface2, kit.Line, kit.Ink2, "跳过"
	if *wait {
		bg, line, ink, does = kit.BrandT, kit.Warn, kit.BrandInk, "等待"
	}
	return ui.ToggleBase(c.Key("story-"+k.ID), wait).Label(k.Name+"："+does).Tooltip(k.Name+"："+k.Note).
		Grow(1).Shrink(1).Basis(0).Padding(kit.S2, 0).Radius(kit.R8).Background(bg).Border(kit.Hair, line).Children(func() {
		ui.Column(c).AlignItems(ui.Center).Children(func() {
			ui.Text(c, k.ID).FontSize(kit.FBody).FontWeight(700).TextColor(kit.InkOf(ink))
			ui.Text(c, k.Short).FontSize(kit.FNote).TextColor(kit.InkOf(ink)).SingleLine()
			ui.Text(c, does).FontSize(kit.FNote).TextColor(kit.InkOf(ink)).SingleLine()
		})
	}).Changed()
}

// storyRow 是确认卡上「未读剧情」那一行；没带 --unread-story（按设置）时 ok=false。
func storyRow(flags map[string]string) ([2]string, bool) {
	v, has := flags["unread-story"]
	if !has {
		return [2]string{}, false
	}
	return [2]string{"未读剧情", common.ParseStory(v).Text()}, true
}

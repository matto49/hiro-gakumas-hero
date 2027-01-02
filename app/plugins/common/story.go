package common

import (
	"slices"
	"strings"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/kit"
)

// 未读剧情按类「暂停等待 / 自动跳过」（12-30）：默认值在设置页（settings.json 的 unread_story），开局页可以只改这一局（--unread-story）。
// 写法、各类归哪些剧情和缺省值都要和 hiro.story_kind 一致。

// StoryKind 是一类未读剧情。
type StoryKind struct{ ID, Name, Short, Note string }

var StoryKinds = []StoryKind{
	{"S", "重要剧情", "重要", "偶像卡（P 卡）、支援卡（S 卡）、好感度剧情"},
	{"A", "次要剧情", "次要", "考试未通过时的剧情，以及「初」的考试结果"},
	{"B", "一般剧情", "一般", "外出、结局、培育课题、考试前后的谈话、赛制与课程讲解，以及「初」的上课"},
	{"C", "凑数剧情", "凑数", "H.I.F 的上课和考前提示、N.I.A 的营业，以及一两句的过场"},
	{"X", "未识别剧情", "未识别", "无法判断类别的剧情"},
}

// StoryWaits 是要暂停等待的类，按 S A B C X 的顺序连起来（"SABX"）；其余自动跳过。
type StoryWaits string

const (
	StoryNone    StoryWaits = ""
	StoryDefault StoryWaits = "SABX"
	StoryAll     StoryWaits = "SABCX"
)

// StorySetting 由 main 接上设置缓存（开局页每帧问，要快）：settings.json 的 unread_story；没接（测试）= 没设置过。
var StorySetting func() string

// Story 是设置里的默认值。
func Story() StoryWaits {
	if StorySetting == nil {
		return StoryDefault
	}
	return ParseStory(StorySetting())
}

// ParseStory 读存着的写法：skip = 都跳，stop = 都等，其余是要等的类（"S,A,B,X"）。没设、认不出 = 默认。
func ParseStory(v string) StoryWaits {
	switch v = strings.ToLower(strings.TrimSpace(v)); v {
	case "skip":
		return StoryNone
	case "stop":
		return StoryAll
	}
	w := StoryNone
	for _, x := range strings.Split(v, ",") {
		x = strings.ToUpper(strings.TrimSpace(x))
		if !slices.ContainsFunc(StoryKinds, func(k StoryKind) bool { return k.ID == x }) {
			return StoryDefault
		}
		w = w.With(x, true)
	}
	return w
}

// Setting 是存进设置、发给 hiro 的写法。
func (w StoryWaits) Setting() string {
	switch w {
	case StoryNone:
		return "skip"
	case StoryAll:
		return "stop"
	}
	return strings.Join(strings.Split(string(w), ""), ",")
}

func (w StoryWaits) Has(id string) bool { return strings.Contains(string(w), id) }

// With 是改了这一类的一份。
func (w StoryWaits) With(id string, wait bool) StoryWaits {
	next := StoryNone
	for _, k := range StoryKinds {
		if (k.ID == id && wait) || (k.ID != id && w.Has(k.ID)) {
			next += StoryWaits(k.ID)
		}
	}
	return next
}

// Text 是确认卡上的一句话。
func (w StoryWaits) Text() string {
	var skip []string
	for _, k := range StoryKinds {
		if !w.Has(k.ID) {
			skip = append(skip, k.Name)
		}
	}
	switch len(skip) {
	case 0:
		return "全部暂停等待"
	case len(StoryKinds):
		return "全部自动跳过"
	}
	return "自动跳过" + strings.Join(skip, "、") + "，其余暂停等待"
}

var storyWarnings = map[string][2]string{
	"S": {"将跳过重要未读剧情", "偶像卡、支援卡和好感度的未读剧情将自动跳过，不再暂停等待。"},
	"X": {"可能跳过重要未读剧情", "重要剧情未能识别时，也将自动跳过。"},
}

// StoryWarning 是这一类设为跳过时的红字提示（只有重要、未识别两类有）。
func StoryWarning(c *ui.Context, w StoryWaits, id string) {
	text, ok := storyWarnings[id]
	if !ok || w.Has(id) {
		return
	}
	ui.Column(c).Key("story-warn-"+id).Role(ui.RoleAlert).Padding(kit.S1, kit.S4, kit.S3, kit.S4).Children(func() {
		ui.Column(c).Gap(kit.S0).Padding(kit.S3, kit.S4).Radius(kit.R8).Background(kit.BadT).Border(kit.Hair, kit.BadLine).Children(func() {
			ui.Text(c, text[0]).FontSize(kit.FSmall).FontWeight(650).TextColor(kit.BadInk).Wrap()
			ui.Text(c, text[1]).FontSize(kit.FNote).TextColor(kit.BadInk).Wrap()
		})
	})
}

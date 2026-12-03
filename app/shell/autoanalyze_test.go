package shell

import (
	"context"
	"errors"
	"strings"
	"testing"

	"github.com/matto49/hiro-gakumas-hero/app/hiroapi"
)

// 设计 2026-12-04「出错时自动分析」：任务出错、通用助手开着、配了模型 → 自动问一轮 AI（每个任务只一次）；
// 没模型 / 关了通用助手 / AI 出错 → 贴固定修复建议（hiro job advise）。

type askLog struct{ texts []string }

func (l *askLog) ask(reply string, err error) Asker {
	return func(ctx context.Context, history []Turn, text, extra string, onTool func(name, summary string)) (Reply, error) {
		l.texts = append(l.texts, text)
		return Reply{Text: reply}, err
	}
}

const failedStatus = `{"current":null,"recent":[{"id":"j7","kind":"hajime","state":"failed","summary":"初 · 月村手毬","reason":"SELECT_DRINK：饮料候选都没认出","started_at":1}]}`

func failJob(a *App, call *fakeCall, run *SyncRunner) {
	a.PollJobs()
	run.Drain()
	call.resp["run status"] = ok(failedStatus)
	call.resp["run events"] = ok(`{"state":"failed","events":[]}`)
	for i := 0; i < 3; i++ {
		a.PollJobs()
		run.Drain()
	}
}

func advise() hiroapi.Result {
	return ok(`{"job":"j7","matches":[{"id":"game_images","why":"识别用的游戏原图没装全","fix":"去「设置 → 运行环境」点「重装运行环境」"}]}`)
}

func autoApp(t *testing.T, reply string, askErr error, model, assistant bool) (*App, *fakeCall, *SyncRunner, *askLog) {
	t.Helper()
	call := liveCall("running")
	call.resp["job advise j7"] = advise()
	log := &askLog{}
	a, run := newTestApp(newMem(), call, log.ask(reply, askErr), nil)
	a.d.HasModel = func() bool { return model }
	a.d.AssistantOn = func() bool { return assistant }
	return a, call, run, log
}

func texts(th *Thread) string {
	var b strings.Builder
	for _, m := range th.Messages {
		b.WriteString(m.Text + "\n")
	}
	return b.String()
}

func TestFailedChatJobAutoAnalyzedOnce(t *testing.T) {
	a, call, run, log := autoApp(t, "饮料没认出来是因为原图没装全。", nil, true, true)
	th := a.NewThread()
	ownJob(a, "j7")
	failJob(a, call, run)
	if len(log.texts) != 1 || !strings.Contains(log.texts[0], "j7") || !strings.Contains(log.texts[0], "饮料候选都没认出") {
		t.Fatalf("出错后应自动问一次 AI，带任务编号和原因：%q", log.texts)
	}
	if !strings.Contains(texts(th), "原图没装全") {
		t.Fatalf("AI 的分析应贴回原对话：%q", texts(th))
	}
	for i := 0; i < 3; i++ {
		a.PollJobs()
		run.Drain()
	}
	if len(log.texts) != 1 {
		t.Fatalf("同一个任务只自动分析一次：%d", len(log.texts))
	}
}

func TestFailedPageJobGetsAnalysisThread(t *testing.T) {
	a, call, run, log := autoApp(t, "分析结果", nil, true, true)
	failJob(a, call, run)
	if len(log.texts) != 1 {
		t.Fatalf("对话外的任务也要分析：%q", log.texts)
	}
	var th *Thread
	for _, x := range a.Threads() {
		if x.Title == "出错分析 · 初 · 月村手毬" {
			th = x
		}
	}
	if th == nil || !strings.Contains(texts(th), "分析结果") {
		t.Fatalf("应新建「出错分析 · 任务名」对话放分析：%+v", a.Threads())
	}
	found := false
	for _, ts := range a.toasts {
		if ts.Action == "看 AI 分析" {
			found = true
			ts.OnAction()
		}
	}
	if !found || a.Current() != th {
		t.Fatalf("提示条上要有「看 AI 分析」，点了切到那个对话：%+v", a.toasts)
	}
}

func TestFailedJobFixedAdviceWithoutModel(t *testing.T) {
	a, call, run, log := autoApp(t, "", nil, false, true)
	th := a.NewThread()
	ownJob(a, "j7")
	failJob(a, call, run)
	if len(log.texts) != 0 {
		t.Fatalf("没配模型不该问 AI：%q", log.texts)
	}
	if s := texts(th); !strings.Contains(s, "原图没装全") || !strings.Contains(s, "重装运行环境") {
		t.Fatalf("没模型时贴固定修复建议：%q", s)
	}
}

func TestFailedJobFixedAdviceWhenAssistantOffOrAIErrors(t *testing.T) {
	a, call, run, log := autoApp(t, "", nil, true, false)
	th := a.NewThread()
	ownJob(a, "j7")
	failJob(a, call, run)
	if len(log.texts) != 0 || !strings.Contains(texts(th), "重装运行环境") {
		t.Fatalf("关了通用助手：不问 AI、贴固定建议：%q %q", log.texts, texts(th))
	}
	b, call2, run2, log2 := autoApp(t, "", errors.New("模型服务返回异常"), true, true)
	th2 := b.NewThread()
	ownJob(b, "j7")
	failJob(b, call2, run2)
	if len(log2.texts) != 1 || !strings.Contains(texts(th2), "重装运行环境") {
		t.Fatalf("AI 出错时退回固定建议：%q %q", log2.texts, texts(th2))
	}
}

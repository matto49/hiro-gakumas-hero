package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// 换数据目录（设计稿 2026-12-07-data-dir-setting-design.md 2.2，12-08 改为只改路径）：
// 定目标目录 → 写指向文件 → 旧目录留「已搬走」标记 → 停服务、重启到新目录。不复制任何数据。

type switchLog struct {
	steps    []string
	relaunch string
	held     []bool
}

func testSwitcher(l *switchLog, home, def, sys string) homeSwitcher {
	return homeSwitcher{
		Home:     home,
		Default:  def,
		SysDir:   sys,
		Hold:     func(on bool) { l.held = append(l.held, on) },
		Shutdown: func() { l.steps = append(l.steps, "shutdown") },
		Relaunch: func(h string) {
			l.steps = append(l.steps, "relaunch")
			l.relaunch = h
		},
	}
}

func mkHome(t *testing.T, dir string) string {
	t.Helper()
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "settings.json"), []byte("{}"), 0o644); err != nil {
		t.Fatal(err)
	}
	return dir
}

func TestSwitchHomeEmptyFolderWritesPointerAndRelaunches(t *testing.T) {
	root := t.TempDir()
	sys := mkHome(t, filepath.Join(root, "Roaming", "hiro-console"))
	dest := filepath.Join(root, "D", "初星助手 数据") // 不存在：建出来
	l := &switchLog{}
	got, err := testSwitcher(l, sys, sys, sys).Switch(dest)
	if err != nil {
		t.Fatal(err)
	}
	if got != dest || l.relaunch != dest || strings.Join(l.steps, ",") != "shutdown,relaunch" {
		t.Fatalf("got=%q relaunch=%q steps=%v", got, l.relaunch, l.steps)
	}
	if p, _ := readHomePointer(sys); filepath.FromSlash(p) != dest {
		t.Fatalf("指向文件：%q", p)
	}
	if st, err := os.Stat(dest); err != nil || !st.IsDir() {
		t.Fatal("新目录要建出来")
	}
	if entries, _ := os.ReadDir(dest); len(entries) != 0 {
		t.Fatalf("不复制任何东西：%v", entries)
	}
	if _, err := os.Stat(filepath.Join(sys, "settings.json")); err != nil {
		t.Fatal("旧数据不动")
	}
	mark, err := os.ReadFile(filepath.Join(sys, oldHomeMark))
	if err != nil || !strings.Contains(string(mark), dest) {
		t.Fatalf("旧目录要留「已搬走」标记（卸载程序看它）：%q %v", mark, err)
	}
}

func TestSwitchHomeReusesFolderThatHasData(t *testing.T) {
	// 用户自己把数据拷过去了、或者换回以前用过的目录：直接用，并去掉那边的旧标记
	root := t.TempDir()
	sys := mkHome(t, filepath.Join(root, "sys"))
	old := mkHome(t, filepath.Join(root, "old"))
	if err := os.WriteFile(filepath.Join(old, oldHomeMark), []byte("x"), 0o644); err != nil {
		t.Fatal(err)
	}
	cur := mkHome(t, filepath.Join(root, "cur"))
	l := &switchLog{}
	got, err := testSwitcher(l, cur, cur, sys).Switch(old)
	if err != nil || got != old {
		t.Fatalf("got=%q err=%v", got, err)
	}
	if _, err := os.Stat(filepath.Join(old, oldHomeMark)); err == nil {
		t.Fatal("换回去的目录要去掉「已搬走」标记，否则卸载时当成旧副本")
	}
}

func TestSwitchHomeNonEmptyFolderGetsSubfolder(t *testing.T) {
	root := t.TempDir()
	cur := mkHome(t, filepath.Join(root, "cur"))
	games := filepath.Join(root, "Games")
	_ = os.MkdirAll(games, 0o755)
	_ = os.WriteFile(filepath.Join(games, "other.txt"), []byte("x"), 0o644)
	got, err := testSwitcher(&switchLog{}, cur, cur, cur).Switch(games)
	if err != nil || got != filepath.Join(games, homeSwitchSubdir) {
		t.Fatalf("got=%q err=%v", got, err)
	}
}

func TestSwitchHomeCustomHomeLeavesPointer(t *testing.T) {
	// 自定义 HIRO_HOME 的环境（验收环境）：不改默认那份的指向文件，只重启到新目录
	root := t.TempDir()
	sys := mkHome(t, filepath.Join(root, "sys"))
	cur := mkHome(t, filepath.Join(root, "custom"))
	l := &switchLog{}
	dest := filepath.Join(root, "new")
	if _, err := testSwitcher(l, cur, sys, sys).Switch(dest); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(sys, homePointerFile)); err == nil {
		t.Fatal("不该写指向文件")
	}
	if l.relaunch != dest {
		t.Fatalf("relaunch=%q", l.relaunch)
	}
}

func TestSwitchHomeRefusesWithoutTouchingAnything(t *testing.T) {
	root := t.TempDir()
	cur := mkHome(t, filepath.Join(root, "cur"))
	app := filepath.Join(root, "Programs", "初星助手")
	_ = os.MkdirAll(app, 0o755)
	full := filepath.Join(root, "full")
	_ = os.MkdirAll(filepath.Join(full, homeSwitchSubdir), 0o755)
	_ = os.WriteFile(filepath.Join(full, "a.txt"), []byte("x"), 0o644)
	_ = os.WriteFile(filepath.Join(full, homeSwitchSubdir, "b.txt"), []byte("x"), 0o644)
	file := filepath.Join(root, "f.txt")
	_ = os.WriteFile(file, []byte("x"), 0o644)
	cases := map[string]string{
		"same":        cur,
		"inside":      filepath.Join(cur, "jobs"),
		"not dir":     file,
		"sub busy":    full,
		"install dir": filepath.Join(app, "mine"),
	}
	for name, dest := range cases {
		l := &switchLog{}
		s := testSwitcher(l, cur, cur, cur)
		s.AppDir = app
		if _, err := s.Switch(dest); err == nil {
			t.Errorf("%s：要拒绝 %s", name, dest)
		}
		if len(l.steps) != 0 || len(l.held) != 0 {
			t.Errorf("%s：拒绝时不停服务、不重启：%v", name, l.steps)
		}
		if _, err := os.Stat(filepath.Join(cur, homePointerFile)); err == nil {
			t.Errorf("%s：拒绝时不写指向文件", name)
		}
		if _, err := os.Stat(filepath.Join(cur, oldHomeMark)); err == nil {
			t.Errorf("%s：拒绝时不写标记", name)
		}
	}
	if _, err := os.Stat(filepath.Join(app, "mine")); err == nil {
		t.Error("安装目录里不建文件夹")
	}
	// <安装目录>/data 是新装缺省，可以换回去
	s := testSwitcher(&switchLog{}, cur, cur, cur)
	s.AppDir = app
	if got, err := s.Switch(filepath.Join(app, "data")); err != nil || got != filepath.Join(app, "data") {
		t.Fatalf("安装目录下 data 要允许：%q %v", got, err)
	}
}

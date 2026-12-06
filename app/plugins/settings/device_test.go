package settings

import (
	"strings"
	"testing"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/plugins/plugintest"
)

const deviceInventoryJSON = `{"current":{"backend":"dmm","serial":""},"backends":[{"id":"scrcpy","name":"Android · scrcpy 虚拟屏","available":true},{"id":"adb","name":"Android · ADB 主屏","available":true},{"id":"mumu","name":"MuMu 模拟器","available":true},{"id":"leidian","name":"雷电模拟器","available":true},{"id":"dmm","name":"Windows · DMM","available":true},{"id":"maatools","name":"Mac · PlayCover MaaTools","available":false}],"devices":[{"serial":"PHONE","name":"小米 14","state":"device"},{"serial":"TABLET","name":"三星平板","state":"unauthorized"},{"serial":"OFFLINE","name":"旧设备","state":"offline"}]}`

func TestSelectDiscoveredDevicePersistsExplicitSerial(t *testing.T) {
	h := plugintest.New(map[string]string{"device list": deviceInventoryJSON, "device select": `{"current":{"backend":"scrcpy","serial":"PHONE"}}`, "device prepare": `{"confirmation_required":true,"message":"检测到已有游戏，建议在虚拟屏重建游戏。"}`})
	s := &S{}
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { s.deviceSelection(c, h) }), 960, 1000)
	if !tt.HasText("未授权 USB 调试") || !tt.HasText("离线") {
		t.Fatal(tt.Texts())
	}
	if err := plugintest.ClickButton(tt, "小米 14 · PHONE"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if s.devices.draft.Backend != "scrcpy" || s.devices.draft.Serial != "PHONE" {
		t.Fatal(s.devices.draft)
	}
	if err := plugintest.ClickButton(tt, "使用此设备"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if !h.Called("device select --backend scrcpy --serial PHONE") {
		t.Fatal(h.Calls)
	}
	if !tt.HasText("建议重建游戏") {
		t.Fatal(tt.Texts())
	}

}

func TestDevicePickerDisablesUnauthorizedUnsupportedAndLiveSwitch(t *testing.T) {
	h := plugintest.New(map[string]string{"device list": deviceInventoryJSON})
	s := &S{}
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { s.deviceSelection(c, h) }), 520, 1200)
	for _, label := range []string{"三星平板 · TABLET", "Mac · PlayCover MaaTools"} {
		button, ok := tt.AccessByRole(ui.RoleButton, label)
		if !ok || !button.Disabled {
			t.Fatalf("%s must be disabled: %+v", label, button)
		}
	}
	s.devices.query = "PHONE"
	tt.Frame()
	if strings.Contains(strings.Join(tt.Texts(), " "), "三星平板") {
		t.Fatal("search did not filter devices")
	}
	h.Live = "active-job"
	tt.Frame()
	button, _ := tt.AccessByRole(ui.RoleButton, "使用此设备")
	if !button.Disabled {
		t.Fatal("must not switch a live task's device")
	}
}

func TestDevicePickerCanAssignSameLibraryToTwoDevices(t *testing.T) {
	data := strings.Replace(deviceInventoryJSON, `"state":"unauthorized"`, `"state":"device"`, 1)
	data = strings.TrimSuffix(data, "}") + `,"libraries":[{"id":"LIB0001","name":"主号"}]}`
	h := plugintest.New(map[string]string{
		"device list": data,
		"device select --backend scrcpy --serial PHONE --library LIB0001":  `{"current":{"backend":"scrcpy","serial":"PHONE"}}`,
		"device select --backend scrcpy --serial TABLET --library LIB0001": `{"current":{"backend":"scrcpy","serial":"TABLET"}}`,
		"device prepare": `{"prepared":false}`,
	})
	s := &S{}
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { s.deviceSelection(c, h) }), 520, 1050)
	for _, label := range []string{"小米 14 · PHONE", "三星平板 · TABLET"} {
		if err := plugintest.ClickButton(tt, label); err != nil {
			t.Fatal(err)
		}
		tt.Frame()
		tt.Click("选择账号资料库")
		tt.Click("主号 · LIB0001")
		tt.Frame()
		if err := plugintest.ClickButton(tt, "使用此设备"); err != nil {
			t.Fatal(err)
		}
		tt.Frame()
	}
	for _, serial := range []string{"PHONE", "TABLET"} {
		if !h.Called("device select --backend scrcpy --serial "+serial+" --library LIB0001") ||
			s.devices.data.LibraryBindings["serial:"+serial] != "LIB0001" {
			t.Fatalf("binding not saved for %s: calls=%v", serial, h.Calls)
		}
	}
}

func TestUsingCurrentConnectedDeviceClearsOldErrorWithoutReconnect(t *testing.T) {
	data := strings.Replace(deviceInventoryJSON, `"current":{"backend":"dmm","serial":""}`,
		`"current":{"backend":"scrcpy","serial":"PHONE"},"configured":true`, 1)
	h := plugintest.New(map[string]string{"device list": data})
	connected := true
	s := &S{device: "Android · scrcpy 已连接", deviceOK: &connected}
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { s.deviceSelection(c, h) }), 520, 1000)
	s.devices.err = "上一次设备操作失败"
	tt.Frame()
	if !tt.HasText("设备操作失败") {
		t.Fatal(tt.Texts())
	}
	if err := plugintest.ClickButton(tt, "使用此设备"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if tt.HasText("设备操作失败") || !tt.HasText("已在使用此设备") || !s.deviceConnected() {
		t.Fatal(tt.Texts())
	}
	if h.Called("device select --backend scrcpy --serial PHONE") || h.Called("device prepare") {
		t.Fatal(h.Calls)
	}
}

func TestStartupDefaultStillRequiresSaving(t *testing.T) {
	h := plugintest.New(map[string]string{
		"device list":                           deviceInventoryJSON,
		"device select --backend dmm --serial ": `{"current":{"backend":"dmm","serial":""}}`,
	})
	s := &S{}
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { s.deviceSelection(c, h) }), 520, 1000)
	if err := plugintest.ClickButton(tt, "使用此设备"); err != nil {
		t.Fatal(err)
	}
	if !h.Called("device select --backend dmm --serial ") || !s.devices.data.Configured {
		t.Fatal(h.Calls)
	}
}

func TestOnlyLegacyADBIsCollapsedByDefault(t *testing.T) {
	h := plugintest.New(map[string]string{"device list": deviceInventoryJSON})
	s := &S{}
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { s.deviceSelection(c, h) }), 960, 1000)
	for _, label := range []string{"MuMu 模拟器", "雷电模拟器"} {
		if _, ok := tt.AccessByRole(ui.RoleButton, label); !ok {
			t.Fatalf("%s must remain visible", label)
		}
	}
	if _, ok := tt.AccessByRole(ui.RoleButton, "Android · ADB 主屏"); ok {
		t.Fatal("legacy ADB should be collapsed")
	}
	if err := plugintest.ClickButton(tt, "ADB 采集（不推荐） · 速度较慢，兼容旧设备"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if _, ok := tt.AccessByRole(ui.RoleButton, "Android · ADB 主屏"); !ok {
		t.Fatal("legacy option missing after expanding")
	}
}

func TestExistingGamePromptWaitsForUserConfirmation(t *testing.T) {
	h := plugintest.New(map[string]string{
		"device list":                      deviceInventoryJSON,
		"device prepare":                   `{"confirmation_required":true,"message":"检测到已有游戏，建议在虚拟屏重建游戏。"}`,
		"device prepare --confirm-restart": `{"prepared":true}`,
		"doctor":                           `{"items":[{"id":"platform","ok":true,"detail":"Android · scrcpy：已连接"}]}`,
	})
	s := &S{}
	s.connectDevice(h)
	if !s.devices.prompt.Required || h.Called("device prepare --confirm-restart") {
		t.Fatal("must ask before rebuilding")
	}
	tt := ui.NewTester(plugintest.PanelView(func(c *ui.Context) { s.deviceSelection(c, h) }), 960, 1200)
	if err := plugintest.ClickButton(tt, "取消"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if h.Called("device prepare --confirm-restart") {
		t.Fatal("cancel rebuilt game")
	}
	s.connectDevice(h)
	tt.Frame()
	if err := plugintest.ClickButton(tt, "重建游戏"); err != nil {
		t.Fatal(err)
	}
	tt.Frame()
	if !h.Called("device prepare --confirm-restart") {
		t.Fatal(h.Calls)
	}
	if !s.deviceConnected() {
		t.Fatal("confirmed startup did not run read-only probe")
	}
}

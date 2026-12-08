package settings

import (
	"context"
	"slices"
	"strconv"
	"strings"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/kit"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/common"
)

type accountLibrary struct {
	ID     string `json:"id"`
	Name   string `json:"name"`
	Alias  string `json:"alias"`
	PLv    *int   `json:"plv"`
	AP     *int   `json:"ap"`
	APMax  *int   `json:"ap_max"`
	Counts map[string]struct {
		Count     int    `json:"count"`
		ScannedAt string `json:"scanned_at"`
	} `json:"counts"`
}

func (l accountLibrary) label() string {
	if l.Alias != "" {
		return l.Alias
	}
	if l.Name != "" {
		return l.Name
	}
	return l.ID
}

func (d *deviceSearch) deviceName(key string) string {
	if alias := d.DeviceAliases[key]; alias != "" {
		return alias
	}
	kind, id, _ := strings.Cut(key, ":")
	if kind == "serial" {
		for _, device := range d.Devices {
			if device.Serial == id {
				return device.Name
			}
		}
	} else {
		for _, backend := range d.Backends {
			if backend.ID == id {
				return backend.Name
			}
		}
	}
	return id
}

func (d *deviceSearch) library(id string) accountLibrary {
	for _, library := range d.Libraries {
		if library.ID == id {
			return library
		}
	}
	return accountLibrary{ID: id}
}

func (d *deviceSearch) accountFor(key string) string {
	if id := d.LibraryBindings[key]; id != "" {
		return id
	}
	return d.AutoAccounts[key]
}

func (d *deviceSearch) knownDevices() []string {
	var keys []string
	if d.Configured {
		keys = append(keys, libraryDeviceKey(d.Current))
	}
	for _, device := range d.Devices {
		keys = append(keys, "serial:"+device.Serial)
	}
	for _, backend := range d.Backends {
		if backend.Available && backend.ID != "scrcpy" && backend.ID != "adb" {
			keys = append(keys, "backend:"+backend.ID)
		}
	}
	for key := range d.LibraryBindings {
		keys = append(keys, key)
	}
	for key := range d.AutoAccounts {
		keys = append(keys, key)
	}
	for key := range d.DeviceAliases {
		keys = append(keys, key)
	}
	slices.Sort(keys)
	return slices.Compact(keys)
}

func (p *devicePicker) setBinding(key, library string) {
	if library == "" {
		delete(p.data.LibraryBindings, key)
	} else {
		p.data.LibraryBindings[key] = library
	}
	p.libraryTarget = ""
}

func (p *devicePicker) aliasButton(c *ui.Context, slot, value, label string) {
	if ui.ButtonBase(c).Label(label).Key(slot + "-alias").Disabled(p.busy).Padding(kit.S2).
		Radius(kit.R8).AlignItems(ui.Center).Gap(kit.S1).Children(func() {
		ui.Icon(c, kit.IcEdit).FontSize(kit.IconS)
		ui.Text(c, label).FontSize(kit.FSmall).TextColor(kit.BrandInk)
	}).Clicked() {
		p.aliasSlot, p.aliasText = slot, value
	}
}

func (p *devicePicker) aliasForm(c *ui.Context, h plugin.Host, slot, kind, key string) {
	if p.aliasSlot != slot {
		return
	}
	ui.Row(c).Key(slot + "-alias-form").Gap(kit.S2).Wrap().AlignItems(ui.Center).Children(func() {
		ui.TextInput(c, &p.aliasText).Label("别名").Placeholder("留空则恢复原名").Grow(1)
		if kit.Secondary(c, "保存别名").Disabled(p.busy).Clicked() {
			p.saveAlias(h, kind, key, p.aliasText)
		}
		if kit.Ghost(c, "恢复原名").Disabled(p.busy).Clicked() {
			p.saveAlias(h, kind, key, "")
		}
		if kit.Ghost(c, "取消编辑").Disabled(p.busy).Clicked() {
			p.aliasSlot = ""
		}
	})
}

func (p *devicePicker) saveAlias(h plugin.Host, kind, key, name string) {
	p.busy, p.err, p.note = true, "", ""
	h.Go(func() func() {
		var result struct {
			Alias string `json:"alias"`
		}
		err := h.Call(context.Background(), []string{"device", "alias", "--kind", kind, "--id", key, "--name=" + name}).Decode(&result)
		return func() {
			p.busy = false
			if err != nil {
				p.err = err.Error()
				return
			}
			if kind == "device" {
				if result.Alias == "" {
					delete(p.data.DeviceAliases, key)
				} else {
					p.data.DeviceAliases[key] = result.Alias
				}
			} else {
				for i := range p.data.Libraries {
					if p.data.Libraries[i].ID == key {
						p.data.Libraries[i].Alias = result.Alias
					}
				}
			}
			p.aliasSlot = ""
			common.DeviceNamesRevision.Add(1)
		}
	})
}

func (p *devicePicker) bindingDisabled(h plugin.Host, key string) bool {
	return p.busy || (p.data.Configured && libraryDeviceKey(p.data.Current) == key && (h.LiveJob() != "" || h.Pending()))
}

func (p *devicePicker) bind(h plugin.Host, key, account string) {
	p.busy, p.err, p.note = true, "", ""
	h.Go(func() func() {
		var result struct {
			Library string `json:"library"`
		}
		err := h.Call(context.Background(), []string{"device", "bind", "--id", key, "--library", account}).Decode(&result)
		return func() {
			p.busy = false
			if err != nil {
				p.err = err.Error()
				return
			}
			p.setBinding(key, result.Library)
			p.bindSlot, p.attachAccount = "", ""
			if p.data.Configured && libraryDeviceKey(p.data.Current) == key {
				p.revision = common.LibraryRevision.Add(1)
			}
		}
	})
}

func (p *devicePicker) bindingLine(c *ui.Context, h plugin.Host, slot, key string) {
	bound := p.data.LibraryBindings[key]
	label := "自动识别"
	if account := p.data.accountFor(key); account != "" {
		label += " · " + p.data.library(account).label()
		if bound != "" {
			label = "手动绑定 · " + p.data.library(bound).label()
		}
	}
	disabled := p.bindingDisabled(h, key)
	ui.Row(c).Gap(kit.S2).Wrap().AlignItems(ui.Center).Children(func() {
		if slot == "active" {
			if bound != "" {
				kit.Tag(c, "手动绑定", kit.BrandInk, kit.BrandT)
			} else {
				kit.Tag(c, "自动识别", kit.Ink2, kit.Surface2)
			}
		} else {
			kit.Note(c, label)
		}
		if len(p.data.Libraries) > 0 && kit.Ghost(c, "换绑").Key(slot+"-bind").Disabled(disabled).Clicked() {
			if p.bindSlot == slot {
				p.bindSlot = ""
			} else {
				p.bindSlot = slot
			}
		}
		if bound != "" && kit.Ghost(c, "解绑").Key(slot+"-unbind").Disabled(disabled).Clicked() {
			p.bind(h, key, "")
		}
	})
	if p.bindSlot != slot {
		return
	}
	ui.Row(c).Wrap().Gap(kit.S2).Children(func() {
		for _, library := range p.data.Libraries {
			if kit.Secondary(c, library.label()+" · "+library.ID).Key(slot + "-lib-" + library.ID).
				Disabled(disabled || bound == library.ID).Clicked() {
				p.bind(h, key, library.ID)
			}
		}
	})
}

func (s *S) activePairing(c *ui.Context, h plugin.Host, wizard bool) {
	p := &s.devices
	kit.Card(c).Key("active-pairing").Gap(kit.S3).Padding(kit.S4).Children(func() {
		ui.Text(c, "当前生效配属").FontSize(kit.FLead).FontWeight(650).TextColor(kit.Ink)
		if p.data != nil && p.data.Configured {
			key := libraryDeviceKey(p.data.Current)
			lib := p.data.library(p.data.accountFor(key))
			ui.Row(c).Wrap().Gap(kit.S3).Children(func() {
				kit.Card(c).Key("current-device").Grow(1).Width(190).Gap(kit.S2).Padding(kit.S3).Background(kit.Surface2).Children(func() {
					ui.Row(c).Wrap().AlignItems(ui.Center).Gap(kit.S1).Children(func() {
						kit.Note(c, "育成设备").Grow(1)
						p.aliasButton(c, "active-device", p.data.DeviceAliases[key], "改设备别名")
					})
					ui.Text(c, p.data.deviceName(key)).FontSize(kit.FHead).FontWeight(700).TextColor(kit.Ink).Wrap()
				})
				kit.Card(c).Key("current-account").Grow(1).Width(190).Gap(kit.S2).Padding(kit.S3).Background(kit.Surface2).Children(func() {
					ui.Row(c).Wrap().AlignItems(ui.Center).Gap(kit.S1).Children(func() {
						kit.Note(c, "账号资料库").Grow(1)
						if lib.ID != "" {
							p.aliasButton(c, "active-account", lib.Alias, "改资料库别名")
						}
					})
					if lib.ID == "" {
						kit.Note(c, "尚未识别账号 · 使用本设备资料库")
					} else {
						ui.Text(c, lib.label()).FontSize(kit.FHead).FontWeight(700).TextColor(kit.Ink).Wrap()
					}
				})
			})
			p.aliasForm(c, h, "active-device", "device", key)
			p.aliasForm(c, h, "active-account", "account", lib.ID)
			p.bindingLine(c, h, "active", key)
		} else {
			kit.Note(c, "选择育成设备后，这里会显示当前使用的账号资料库。")
		}
		s.deviceLine(c, h)
		if p.prompt.View(c, h, func() { s.Probe(h) }, func() {
			s.devMu.Lock()
			s.device = "已取消连接，游戏保持原样"
			s.devMu.Unlock()
		}) {
			return
		}
		ui.Row(c).Gap(kit.S2).Wrap().Children(func() {
			busy := p.busy || s.probing || h.LiveJob() != ""
			if !wizard {
				ui.Box(c).Grow(1)
			}
			probe, label := kit.Secondary, "检测连接"
			if wizard && !s.deviceConnected() {
				probe = kit.Primary
				if s.probing {
					label = "检测中…"
				}
			} else if wizard {
				label = "重新检测"
			}
			if probe(c, label).Key("probe").Disabled(busy).Clicked() {
				s.Probe(h)
			}
			connect := kit.Primary
			if wizard {
				connect = kit.Secondary
			}
			if p.data != nil && p.data.Current.Backend == "scrcpy" &&
				connect(c, "连接虚拟屏游戏").Disabled(busy).Clicked() {
				s.connectDevice(h)
			}
		})
	})
}

func (s *S) accountLibraries(c *ui.Context, h plugin.Host) {
	p := &s.devices
	if p.data == nil {
		return
	}
	kit.Card(c).Key("account-libraries").Gap(kit.S3).Padding(kit.S4).Children(func() {
		ui.Row(c).Wrap().Gap(kit.S2).AlignItems(ui.Center).Children(func() {
			ui.Text(c, "账号与所属资料库").FontSize(kit.FLead).FontWeight(650).TextColor(kit.Ink).Grow(1)
			if kit.Ghost(c, "打开资料库").Clicked() {
				h.OpenPanel("library", "")
			}
		})
		if len(p.data.Libraries) == 0 {
			kit.Note(c, "在「资料库 → 扫描」读取首页数值后，可以给账号起别名并绑定设备。")
			return
		}
		keys := p.data.knownDevices()
		for _, library := range p.data.Libraries {
			slot := "account-" + library.ID
			kit.Card(c).Key(slot).Gap(kit.S2).Padding(kit.S3).Children(func() {
				ui.Row(c).Wrap().Gap(kit.S2).AlignItems(ui.Center).Children(func() {
					ui.Text(c, library.label()).Grow(1).FontSize(kit.FBody).FontWeight(650).TextColor(kit.Ink).Wrap()
					if p.data.Configured && p.data.accountFor(libraryDeviceKey(p.data.Current)) == library.ID {
						kit.Tag(c, "当前资料库", kit.GoodInk, kit.GoodT)
					}
					p.aliasButton(c, slot, library.Alias, "改资料库别名")
				})
				detail := "制作人 ID：" + library.ID
				if library.Name != "" && library.Name != library.label() {
					detail += " · " + library.Name
				}
				if library.PLv != nil {
					detail += " · PLv " + strconv.Itoa(*library.PLv)
				}
				if library.AP != nil && library.APMax != nil {
					detail += " · AP " + strconv.Itoa(*library.AP) + "/" + strconv.Itoa(*library.APMax)
				}
				kit.Note(c, detail)
				p.aliasForm(c, h, slot, "account", library.ID)
				ui.Row(c).Gap(kit.S3).Wrap().Children(func() {
					for i, kind := range []string{"supports", "memories", "idols"} {
						label := []string{"支援卡", "回忆", "偶像"}[i]
						if count, has := library.Counts[kind]; has {
							date, _, _ := strings.Cut(count.ScannedAt, "T")
							kit.Note(c, label+" "+strconv.Itoa(count.Count)).Tooltip("上次扫描：" + date)
						} else {
							kit.Note(c, label+" · 未扫描")
						}
					}
				})
				for _, key := range keys {
					if p.data.accountFor(key) != library.ID {
						continue
					}
					ui.Row(c).Gap(kit.S2).Wrap().AlignItems(ui.Center).Children(func() {
						if p.data.LibraryBindings[key] == library.ID {
							kit.Tag(c, p.data.deviceName(key)+" · 手动绑定", kit.BrandInk, kit.BrandT)
							if kit.Ghost(c, "解绑").Key(slot + "-unbind-" + key).Disabled(p.bindingDisabled(h, key)).Clicked() {
								p.bind(h, key, "")
							}
						} else {
							kit.Tag(c, p.data.deviceName(key)+" · 自动识别", kit.Ink2, kit.Surface2)
						}
					})
				}
				if len(keys) > 0 && kit.Ghost(c, "绑定设备到此资料库").Key(slot+"-attach").Disabled(p.busy).Clicked() {
					if p.attachAccount == library.ID {
						p.attachAccount = ""
					} else {
						p.attachAccount = library.ID
					}
				}
				if p.attachAccount == library.ID {
					ui.Row(c).Gap(kit.S2).Wrap().Children(func() {
						for _, key := range keys {
							if p.data.LibraryBindings[key] != library.ID &&
								kit.Secondary(c, p.data.deviceName(key)).Key(slot+"-attach-"+key).Disabled(p.bindingDisabled(h, key)).Clicked() {
								p.bind(h, key, library.ID)
							}
						}
					})
				}
			})
		}
	})
}

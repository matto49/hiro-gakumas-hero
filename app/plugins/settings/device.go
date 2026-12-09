package settings

import (
	"context"
	"strings"

	"github.com/egoist/mygo/ui"

	"github.com/matto49/hiro-gakumas-hero/app/kit"
	"github.com/matto49/hiro-gakumas-hero/app/plugin"
	"github.com/matto49/hiro-gakumas-hero/app/plugins/common"
)

type deviceTarget struct {
	Backend string `json:"backend"`
	Serial  string `json:"serial"`
}

type deviceSearch struct {
	Current    deviceTarget `json:"current"`
	Configured bool         `json:"configured"`
	Backends   []struct {
		ID        string `json:"id"`
		Name      string `json:"name"`
		Available bool   `json:"available"`
	} `json:"backends"`
	Devices []struct {
		Serial string `json:"serial"`
		Name   string `json:"name"`
		State  string `json:"state"`
	} `json:"devices"`
	SearchError     string            `json:"search_error"`
	Libraries       []accountLibrary  `json:"libraries"`
	LibraryBindings map[string]string `json:"library_bindings"`
	DeviceAliases   map[string]string `json:"device_aliases"`
	AutoAccounts    map[string]string `json:"auto_accounts"`
}

type devicePicker struct {
	data          *deviceSearch
	revision      uint64
	draft         deviceTarget
	query         string
	busy          bool
	legacy        bool
	manualAddress bool
	prompt        virtualDisplayPrompt
	err           string
	note          string
	libraryTarget string
	library       string
	aliasSlot     string
	aliasText     string
	bindSlot      string
	attachAccount string
}

func (s *S) searchDevices(h plugin.Host) {
	if s.devices.busy {
		return
	}
	s.devices.busy, s.devices.err = true, ""
	s.devices.revision = common.LibraryRevision.Load()
	h.Go(func() func() {
		var data deviceSearch
		err := h.Call(context.Background(), []string{"device", "list"}).Decode(&data)
		return func() {
			s.devices.busy = false
			if err != nil {
				s.devices.err = err.Error()
				return
			}
			s.devices.data, s.devices.draft = &data, data.Current
			s.devices.libraryTarget = ""
			s.devices.aliasSlot, s.devices.bindSlot, s.devices.attachAccount = "", "", ""
		}
	})
}

func (s *S) saveDevice(h plugin.Host) {
	target := s.devices.draft
	if !androidBackend(target.Backend) {
		target.Serial = ""
	}
	args := []string{"device", "select", "--backend", target.Backend, "--serial", target.Serial}
	deviceChanged := !s.devices.data.Configured || target != s.devices.data.Current
	key := libraryDeviceKey(target)
	library := s.devices.library
	bindingChanged := key == s.devices.libraryTarget && library != s.devices.data.LibraryBindings[key]
	if !deviceChanged && !bindingChanged {
		s.devices.err, s.devices.note = "", "已在使用此设备。"
		return
	}
	if bindingChanged {
		args = append(args, "--library", library)
	}
	s.devices.busy, s.devices.err, s.devices.note = true, "", ""
	h.Go(func() func() {
		var saved struct {
			Current deviceTarget `json:"current"`
		}
		err := h.Call(context.Background(), args).Decode(&saved)
		return func() {
			s.devices.busy = false
			if err != nil {
				s.devices.err = err.Error()
				return
			}
			s.devices.data.Current, s.devices.draft = saved.Current, saved.Current
			s.devices.data.Configured = true
			s.devices.revision = common.LibraryRevision.Add(1)
			if bindingChanged {
				s.devices.setBinding(key, library)
				if !deviceChanged {
					s.devices.note = "设备的资料库绑定已保存。"
					return
				}
			}
			s.devices.note = "育成设备已保存。"
			s.devMu.Lock()
			s.device, s.deviceOK, s.lastProbeOK = "设备已切换，等待检测连接", nil, nil
			s.doctor = nil
			s.devices.prompt = virtualDisplayPrompt{}
			s.probedAt = h.Now()
			s.devMu.Unlock()
			if saved.Current.Backend == "scrcpy" {
				s.connectDevice(h)
			}
		}
	})
}

func androidBackend(id string) bool {
	return id == "scrcpy" || id == "adb" || id == "mumu" || id == "leidian"
}

func libraryDeviceKey(target deviceTarget) string {
	if androidBackend(target.Backend) && target.Serial != "" {
		return "serial:" + target.Serial
	}
	return "backend:" + target.Backend
}

func (p *devicePicker) librarySelection(c *ui.Context) {
	if p.draft.Backend == "" || p.draft.Backend == "auto" {
		return
	}
	key := libraryDeviceKey(p.draft)
	if key != p.libraryTarget {
		p.libraryTarget, p.library = key, p.data.LibraryBindings[key]
	}
	ui.Text(c, "账号资料库").FontSize(kit.FSmall).FontWeight(600).TextColor(kit.Ink)
	if len(p.data.Libraries) == 0 {
		kit.Note(c, "先在「资料库 → 扫描」读取首页数值，识别过的账号才可绑定。")
		return
	}
	labels, ids := []string{"自动识别（不绑定）"}, []string{""}
	selected := labels[0]
	for _, library := range p.data.Libraries {
		label := library.ID
		if name := library.label(); name != library.ID {
			label = name + " · " + library.ID
		}
		labels, ids = append(labels, label), append(ids, library.ID)
		if library.ID == p.library {
			selected = label
		}
	}
	ui.Select(c, &selected, labels).Label("选择账号资料库").FillWidth()
	for i, label := range labels {
		if label == selected {
			p.library = ids[i]
			break
		}
	}
}

func (s *S) deviceSelection(c *ui.Context, h plugin.Host, wizard bool) {
	p := &s.devices
	if !p.busy && p.err == "" && (p.data == nil || p.revision != common.LibraryRevision.Load()) {
		s.searchDevices(h)
	}
	s.activePairing(c, h, wizard)
	kit.Card(c).Key("device-selection").Gap(kit.S3).Padding(kit.S4).Children(func() {
		ui.Row(c).Gap(kit.S3).AlignItems(ui.Center).Children(func() {
			ui.Text(c, "育成设备").FontSize(kit.FLead).FontWeight(650).TextColor(kit.Ink).Grow(1)
			if kit.Secondary(c, "搜索设备").Disabled(p.busy || p.prompt.Busy).Clicked() {
				s.searchDevices(h)
			}
		})
		if p.busy && p.data == nil {
			kit.Loading(c, "正在读取设备…")
		}
		if p.err != "" {
			kit.Callout(c, "device-error", kit.CalloutBad, "设备操作失败", p.err, false)
		}
		if p.data == nil {
			return
		}
		ui.Text(c, "连接方式").FontSize(kit.FSmall).FontWeight(600).TextColor(kit.Ink)
		showBackends := func(legacy bool) {
			ui.Row(c).Wrap().Gap(kit.S2).Children(func() {
				for _, backend := range p.data.Backends {
					if (backend.ID == "adb") != legacy {
						continue
					}
					b := kit.Secondary(c, backend.Name).Key("backend-" + backend.ID).Disabled(!backend.Available || p.busy)
					if p.draft.Backend == backend.ID {
						b = b.Background(kit.BrandT).TextColor(kit.BrandInk)
					}
					if b.Clicked() {
						p.draft.Backend = backend.ID
						if !androidBackend(backend.ID) {
							p.draft.Serial = ""
						}
					}
				}
			})
		}
		showBackends(false)
		kit.Disclosure(c, "legacy-adb", "ADB 采集（不推荐）", "速度较慢，兼容旧设备", &p.legacy, func() { showBackends(true) })
		ui.SearchField(c, &p.query).Placeholder("按别名、型号或序列号筛选").FillWidth()
		q := strings.ToLower(strings.TrimSpace(p.query))
		for _, device := range p.data.Devices {
			key := "serial:" + device.Serial
			name := p.data.deviceName(key)
			if q != "" && !strings.Contains(strings.ToLower(name+" "+device.Name+" "+device.Serial), q) {
				continue
			}
			current := p.data.Configured && libraryDeviceKey(p.data.Current) == key
			row := kit.Card(c).Key(key).Gap(kit.S2).Padding(kit.S3)
			if current {
				row = row.Background(kit.Surface2)
			}
			row.Children(func() {
				ui.Row(c).Gap(kit.S2).Wrap().AlignItems(ui.Center).Children(func() {
					label := name + " · " + device.Serial
					if kit.RowButton(c, key+"-select", label, device.Serial == p.draft.Serial).
						Disabled(p.busy || device.State != "device").Grow(1).Padding(kit.S2).Children(func() {
						ui.Column(c).Grow(1).Shrink(1).Children(func() {
							ui.Text(c, name).FontSize(kit.FSmall).FontWeight(650).TextColor(kit.Ink).Wrap()
							detail := device.Serial
							if device.Name != name && device.Name != device.Serial {
								detail = device.Name + " · " + detail
							}
							kit.Note(c, detail)
						})
					}).Clicked() {
						p.draft.Serial = device.Serial
						if !androidBackend(p.draft.Backend) {
							p.draft.Backend = "scrcpy"
						}
					}
					if current {
						kit.Tag(c, "当前设备", kit.GoodInk, kit.GoodT)
					} else if device.State != "device" {
						kit.Note(c, map[string]string{"unauthorized": "未授权 USB 调试", "offline": "离线", "no": "无访问权限"}[device.State])
					}
					p.aliasButton(c, "device-"+key, p.data.DeviceAliases[key], "改设备别名")
				})
				p.aliasForm(c, h, "device-"+key, "device", key)
				p.bindingLine(c, h, "device-"+key, key)
			})
		}
		if len(p.data.Devices) == 0 {
			kit.Note(c, "未发现 Android 设备。可连接并授权 USB 调试后重搜，或选择其他连接方式。")
		}
		if p.data.SearchError != "" {
			kit.Note(c, p.data.SearchError)
		}
		if androidBackend(p.draft.Backend) {
			if p.draft.Backend == "mumu" && p.draft.Serial == "" {
				kit.Note(c, "请选择 MuMu 实例，或手动输入它的 ADB 地址，例如 127.0.0.1:16384。")
			}
			kit.Disclosure(c, "manual-device-address", "手动输入设备地址", "", &p.manualAddress, func() {
				ui.TextInput(c, &p.draft.Serial).Placeholder("ADB 序列号或已配对的无线地址，例如 192.168.1.10:5555").FillWidth()
			})
		}
		if !p.data.Configured || p.draft != p.data.Current {
			if p.draft.Serial == "" && (p.draft.Backend == "dmm" || p.draft.Backend == "maatools" ||
				p.draft.Backend == "mumu" || p.draft.Backend == "leidian") {
				key := libraryDeviceKey(p.draft)
				ui.Row(c).Gap(kit.S2).AlignItems(ui.Center).Children(func() {
					kit.Note(c, p.data.deviceName(key))
					p.aliasButton(c, "draft-"+key, p.data.DeviceAliases[key], "改设备别名")
				})
				p.aliasForm(c, h, "draft-"+key, "device", key)
			}
			p.librarySelection(c)
		}

		ui.Row(c).Gap(kit.S3).Wrap().Children(func() {
			ready := p.draft.Backend != "" && p.draft.Backend != "auto" &&
				(p.draft.Serial != "" || p.draft.Backend == "leidian" || !androidBackend(p.draft.Backend))
			if kit.Secondary(c, "使用此设备").Disabled(!ready || p.busy || p.prompt.Busy || s.probing || h.LiveJob() != "" || h.Pending()).Clicked() {
				s.saveDevice(h)
			}
			if p.note != "" {
				kit.Note(c, p.note)
			}
		})
	})
	if !wizard {
		s.accountLibraries(c, h)
	}
}

func (s *S) connectDevice(h plugin.Host) {
	if s.devices.busy || s.devices.prompt.Busy || s.probing || h.LiveJob() != "" {
		return
	}
	s.devices.busy, s.devices.err, s.devices.note = true, "", ""
	h.Go(func() func() {
		var result struct {
			Prepared             bool   `json:"prepared"`
			ConfirmationRequired bool   `json:"confirmation_required"`
			Message              string `json:"message"`
		}
		err := h.Call(context.Background(), []string{"device", "prepare"}).Decode(&result)
		return func() {
			s.devices.busy = false
			if err != nil {
				s.devices.err = err.Error()
				return
			}
			s.devices.prompt = virtualDisplayPrompt{Required: result.ConfirmationRequired, Message: result.Message}
			if result.Prepared {
				s.devices.note = "游戏已在虚拟屏启动。"
				s.Probe(h)
			}
		}
	})
}

type virtualDisplayPrompt struct {
	Required bool   `json:"confirmation_required"`
	Message  string `json:"message"`
	Busy     bool
	Error    string
}

func (p *virtualDisplayPrompt) View(c *ui.Context, h plugin.Host, ready, cancel func()) bool {
	if !p.Required {
		return false
	}
	kit.Callout(c, "virtual-restart", kit.CalloutWarn, "建议重建游戏", p.Message, false)
	if p.Error != "" {
		kit.Note(c, p.Error)
	}
	ui.Row(c).Wrap().Gap(kit.S2).Children(func() {
		if kit.Primary(c, "重建游戏").Disabled(p.Busy).Clicked() {
			p.Busy, p.Error = true, ""
			h.Go(func() func() {
				var result struct {
					Prepared bool `json:"prepared"`
				}
				err := h.Call(context.Background(), []string{"device", "prepare", "--confirm-restart"}).Decode(&result)
				return func() {
					p.Busy = false
					if err != nil {
						p.Error = err.Error()
						return
					}
					p.Required = false
					ready()
				}
			})
		}
		if kit.Secondary(c, "取消").Disabled(p.Busy).Clicked() {
			p.Required = false
			cancel()
		}
	})
	return true
}

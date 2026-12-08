package common

import (
	"context"
	"sync/atomic"

	"github.com/matto49/hiro-gakumas-hero/app/plugin"
)

// DeviceNamesRevision 在设备或资料库别名变化时递增，仅刷新显示名。
var DeviceNamesRevision atomic.Uint64

// DeviceIdentity 供侧栏和开局入口读取当前设备与资料库的显示名。
type DeviceIdentity struct {
	home           string
	profile, names uint64
	loaded         bool
	label          string
}

func (p *DeviceIdentity) Label(h plugin.Host) string {
	home, profile, names := h.Home(), LibraryRevision.Load(), DeviceNamesRevision.Load()
	if !p.loaded || p.home != home || p.profile != profile || p.names != names {
		if p.home != home || p.profile != profile {
			p.label = ""
		}
		p.home, p.profile, p.names, p.loaded = home, profile, names, true
		if home == "" {
			p.label = ""
			return ""
		}
		h.Go(func() func() {
			var identity struct {
				Device  string `json:"device"`
				Account string `json:"account"`
			}
			err := h.Call(context.Background(), []string{"device", "current"}).Decode(&identity)
			return func() {
				if p.home != home || p.profile != profile || p.names != names {
					return
				}
				p.label = ""
				if err == nil {
					p.label = identity.Device
					if identity.Account != "" {
						p.label += " · " + identity.Account
					}
				}
			}
		})
	}
	return p.label
}

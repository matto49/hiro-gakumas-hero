package main

import (
	"context"
	"encoding/json"
	"errors"
	"net"
	"net/http"
	"os"
)

// prepareStartViaService 只申请待确认记录，不执行真正开局的 confirm。
func prepareStartViaService(ctx context.Context, args []string) (Result, bool) {
	if len(args) < 2 || args[0] != "run" || args[1] != "start" ||
		os.Getenv("HIRO_CLI") != "" || os.Getenv("HIRO_AGENT_SANDBOX") != "" {
		return Result{}, false
	}
	req := serviceRequest(ctx, "run/prepare-start", map[string]any{"args": args[2:]})
	if req == nil {
		return Result{}, false
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		var dial *net.OpError
		if ctx.Err() == nil && errors.As(err, &dial) && dial.Op == "dial" {
			return Result{}, false // 没有连上，服务不可能已写待确认记录
		}
		return uncertainStart(), true
	}
	defer resp.Body.Close()
	switch resp.StatusCode {
	case http.StatusNotFound, http.StatusUnauthorized: // 旧服务或令牌失效，都在执行前拒绝
		return Result{}, false
	case http.StatusOK:
		var r Result
		if json.NewDecoder(resp.Body).Decode(&r) == nil {
			decodePending(&r)
			if r.OK && r.Pending != nil && r.Pending.ID != "" || !r.OK && r.Error != nil {
				return r, true
			}
		}
	}
	return uncertainStart(), true
}

func uncertainStart() Result {
	// 服务可能已完成预检和写盘；断线后自动重发会生成第二份记录。
	return Result{Exit: 1, Error: &CliError{Code: "prepare_start_interrupted", Message: "没有收到开局确认结果，请重新发起"}}
}

package main

import (
	"context"
	"encoding/json"
	"net/http"
	"os"
)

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
		return Result{}, false
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return Result{}, false
	}
	var r Result
	if json.NewDecoder(resp.Body).Decode(&r) != nil {
		return Result{}, false
	}
	decodePending(&r)
	if r.OK && r.Pending != nil && r.Pending.ID != "" || !r.OK && r.Error != nil {
		return r, true
	}
	return Result{}, false
}

// Offline test adapter. Build inside a disposable ToolHive v0.81.0 module.
// Only names, descriptions and synthetic search text enter the tool store.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"time"

	"github.com/stacklok/toolhive-core/mcpcompat/mcp"
	"github.com/stacklok/toolhive-core/mcpcompat/server"
	"github.com/stacklok/toolhive/pkg/vmcp/optimizer/internal/toolstore"
	"github.com/stacklok/toolhive/pkg/vmcp/optimizer/internal/types"
)

func replay() error {
	var input struct {
		Tools   []struct{ Name, Description string }
		Queries []string
	}
	if err := json.NewDecoder(os.Stdin).Decode(&input); err != nil {
		return err
	}
	if len(input.Tools) != 200 || len(input.Queries) == 0 {
		return fmt.Errorf("missing benchmark tools or queries")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	limit := 5
	store, err := toolstore.NewSQLiteToolStore(nil, &types.OptimizerConfig{MaxToolsToReturn: &limit})
	if err != nil {
		return err
	}
	defer store.Close()
	var tools []server.ServerTool
	var allowed []string
	for _, t := range input.Tools {
		tool := mcp.Tool{Name: t.Name, Description: t.Description}
		tools = append(tools, server.ServerTool{Tool: tool})
		allowed = append(allowed, t.Name)
	}
	if err := store.UpsertTools(ctx, tools); err != nil {
		return err
	}
	results := make([][]string, len(input.Queries))
	for i, text := range input.Queries {
		tools, err := store.Search(ctx, types.SearchQuery{Description: text}, allowed)
		if err != nil {
			return err
		}
		results[i] = []string{}
		for _, tool := range tools {
			results[i] = append(results[i], tool.Name)
		}
	}
	return json.NewEncoder(os.Stdout).Encode(results)
}

func main() {
	if err := replay(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

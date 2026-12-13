#!/usr/bin/env bash
# Builds leaka.mcpb, the one-file bundle for Claude Desktop and the MCP registry.
set -euo pipefail
cd "$(dirname "$0")/.."
out=${1:-leaka.mcpb}
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
mkdir "$dir/cli"
cp manifest.json package.json LICENSE "$dir/"
cp cli/leaka.mjs cli/engines.mjs cli/mcp.mjs cli/prompts.mjs cli/report.mjs "$dir/cli/"
npx -y @anthropic-ai/mcpb@2.1.2 validate "$dir/manifest.json"
npx -y @anthropic-ai/mcpb@2.1.2 pack "$dir" "$out"

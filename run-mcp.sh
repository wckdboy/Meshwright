#!/bin/bash
# Meshwright's MCP server for AI assistants, on macOS and Linux.
HERE=$(cd "$(dirname "$(readlink "$0" || echo "$0")")" && pwd) || exit 1
exec "$HERE/start.sh" --mcp

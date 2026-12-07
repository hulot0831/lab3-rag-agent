#!/bin/bash
# 启动 Lab3 RAG 推理服务（llama-server + Qwen3.5-2B-Q4_K_M，OpenAI 兼容接口）
set -euo pipefail
LAB3_DIR="$(cd "$(dirname "$0")/.." && pwd)"
AIOT_DIR="$(cd "$LAB3_DIR/.." && pwd)"
mkdir -p "$LAB3_DIR/evidence"
exec "$AIOT_DIR/.tools/llama/bin/llama-server" \
  -m "$AIOT_DIR/models/Qwen3.5-2B-Q4_K_M.gguf" \
  --alias qwen3.5-2b \
  --host 127.0.0.1 --port 8080 -c 4096 -ngl 99 \
  --jinja --reasoning off \
  --log-file "$LAB3_DIR/evidence/llama-server.log"

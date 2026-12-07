# Lab 3 - TRAE IDE 开发 RAG Agent

基于本地 llama.cpp + Qwen3.5-2B + Chroma 的 RAG Agent 实验，包含基础实验与延伸实验（LLM Wiki、GraphRAG、向量 RAG 三方案对比）。

## 目录结构

- `rag-agent/`：基础实验完整目录（文档加载、分块、Chroma 向量库、检索、提示模板、问答）
- `rag-agent-ext/`：延伸实验完整目录（LLM Wiki、GraphRAG 图谱构建与检索、三方案对比）
- `rag-agent-ext/graph/graph.json`：本组用同一份知识库重建的实体关系图谱
- `rag-agent-ext/results/comparison.md`：三方案同题对比的回答原文与耗时
- `crawl/`：知识库抓取脚本、抓取清单与原始页面
- `evidence/`：关键测试与延伸实验的原始终端输出
- `截图/`：构建、库内问答、库外拒答及三方案同题对比截图
- `实测汇总表.xlsx`：功能测试、参数对比、三方案耗时、图检索验证、三元组与实体抽查
- `提交说明.txt`：提交材料清单与复现步骤

## 复现步骤

```bash
cd rag-agent
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
bash ../scripts/start-rag-server.sh   # llama-server + Qwen3.5-2B-Q4_K_M，端口 8080
./.venv/bin/python main.py build
./.venv/bin/python main.py query "ESP32-S3 支持哪些功能？"
cd ../rag-agent-ext
../.venv/bin/python main_ext.py compare
```

## 说明

- 模型权重 `Qwen3.5-2B-Q4_K_M.gguf` 未上传，需从 ModelScope 下载后放入本地模型目录。
- 实验报告文档不包含在本仓库中，按课程要求单独提交。

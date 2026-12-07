#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lab3 知识库爬取脚本：从官方站点抓取并清洗文档，生成 rag-agent/data/*.txt。

抓取来源（均为官方站点）：
  1. 乐鑫 ESP-IDF 中文文档（ESP32-S3 快速入门、DevKitC-1 开发板、构建系统）
  2. llama.cpp 官方仓库（README、llama-server 文档）
  3. Chroma 官方文档（Introduction / Manage Collections / Query and Get）
  4. ModelScope Qwen3.5-2B-GGUF 官方模型卡

运行：python3 crawl/crawl_kb.py
产物：rag-agent/data/*.txt、rag-agent-ext/data/knowledge_base.txt、crawl/manifest.json
"""

import hashlib
import json
import os
import re
import time
from datetime import datetime

import requests
from bs4 import BeautifulSoup

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
RAW = os.path.join(BASE, "raw")
DATA_MAIN = os.path.join(ROOT, "rag-agent", "data")
DATA_EXT = os.path.join(ROOT, "rag-agent-ext", "data")
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"}

os.makedirs(RAW, exist_ok=True)
os.makedirs(DATA_MAIN, exist_ok=True)
os.makedirs(DATA_EXT, exist_ok=True)


def fetch(url, binary=False):
    r = requests.get(url, headers=UA, timeout=40)
    r.raise_for_status()
    if binary:
        return r.content
    r.encoding = "utf-8"
    return r.text


def html_main(url, stop_heading=None):
    """抓取 Sphinx 文档页面 <div role=main> 的正文。"""
    r = requests.get(url, headers=UA, timeout=40)
    r.raise_for_status()
    r.encoding = "utf-8"
    s = BeautifulSoup(r.text, "lxml")
    main = s.find("div", attrs={"role": "main"})
    if main is None:
        raise RuntimeError("未找到正文节点: " + url)
    for tag in main.find_all(["script", "style", "nav", "footer"]):
        tag.decompose()
    lines = []
    for el in main.find_all(["h1", "h2", "h3", "p", "li", "pre", "table", "dt", "dd"]):
        if el.name in ("p", "dt", "dd") and el.find_parent("li"):
            continue
        txt = el.get_text(" ", strip=True)
        if not txt:
            continue
        txt = re.sub(r"\s+", " ", txt).replace("\u200b", "").strip()
        if txt in ("[English]", "编辑本页", "在 GitHub 上编辑"):
            continue
        if el.name in ("h1", "h2", "h3"):
            if stop_heading and txt.startswith(stop_heading):
                break
            lines.append("\n## " + txt if el.name == "h2" else ("\n# " + txt if el.name == "h1" else "\n### " + txt))
        elif el.name == "li":
            lines.append("- " + txt)
        elif el.name == "pre":
            lines.append("```\n" + el.get_text("\n").strip() + "\n```")
        else:
            lines.append(txt)
    dedup = []
    for line in lines:
        if dedup and line.strip() == dedup[-1].strip():
            continue
        dedup.append(line)
    text = "\n".join(dedup)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def md_section(path, start_line, end_line=None):
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    end = end_line if end_line else len(lines)
    chunk = "\n".join(lines[start_line - 1:end])
    chunk = re.sub(r"\n{3,}", "\n\n", chunk)
    return chunk.strip()


def table_rows(path, names):
    """从 llama-server README 的参数表中抽取指定参数行。"""
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.startswith("| `"):
                continue
            arg = line.split("`")[1]
            if any(arg.startswith(n) or ("," in arg and n in arg.split(",")) for n in names):
                out.append(line.strip())
    return "\n".join(out)


def trim(text, max_chars):
    """按段落边界截断，避免把代码块/句子截半。"""
    if len(text) <= max_chars:
        return text
    cut = text.rfind("\n\n", 0, max_chars)
    if cut < max_chars * 0.6:
        cut = max_chars
    return text[:cut].rstrip() + "\n（以下内容略）"


def save(name, url, text, note):
    text = text.strip()
    header = (f"# 文档：{name}\n"
              f"# 来源：{url}\n"
              f"# 抓取时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
              f"# 说明：{note}\n\n")
    body = header + text + "\n"
    path = os.path.join(DATA_MAIN, name + ".txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    sha = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]
    print(f"[OK] {name}: {len(body)} 字符, sha256={sha}")
    return {"file": name + ".txt", "url": url, "chars": len(body),
            "sha256_16": sha, "crawled_at": datetime.now().isoformat(timespec="seconds")}


def main():
    manifest = {"crawled_at": datetime.now().isoformat(timespec="seconds"), "docs": []}

    # 1. ESP32-S3 快速入门
    u = "https://docs.espressif.com/projects/esp-idf/zh_CN/latest/esp32s3/get-started/index.html"
    txt = html_main(u).split("此文档对您有帮助吗")[0]
    manifest["docs"].append(save("esp32s3_getstarted", u, txt,
                                 "乐鑫 ESP-IDF 中文文档，含 ESP32-S3 SoC 功能概述与开发环境搭建流程"))

    # 2. ESP32-S3-DevKitC-1 开发板
    u = "https://docs.espressif.com/projects/esp-idf/zh_CN/latest/esp32s3/hw-reference/esp32s3/user-guide-devkitc-1.html"
    txt = html_main(u).split("此文档对您有帮助吗")[0]
    manifest["docs"].append(save("esp32s3_devkitc", u, txt,
                                 "乐鑫官方开发板用户指南，介绍 ESP32-S3-DevKitC-1 板载模组与接口"))

    # 3. ESP-IDF 构建系统（节选到“组件依赖”）
    u = "https://docs.espressif.com/projects/esp-idf/zh_CN/latest/esp32s3/api-guides/build-system.html"
    txt = html_main(u, stop_heading="覆盖项目的部分设置").split("此文档对您有帮助吗")[0]
    txt = trim(txt, 6500)
    manifest["docs"].append(save("esp_idf_build", u, txt,
                                 "ESP-IDF 构建系统官方文档节选，说明组件、CMakeLists、组件依赖等概念"))

    # 4. llama.cpp README
    u = "https://github.com/ggml-org/llama.cpp"
    p = os.path.join(RAW, "llama_readme.md")
    txt = open(p, encoding="utf-8").read()
    txt = re.split(r"\n## Contributing", txt)[0]
    txt = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", txt)
    txt = re.sub(r"<[^>]+>", "", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    manifest["docs"].append(save("llama_cpp_readme", u, txt,
                                 "llama.cpp 官方 README，介绍项目定位、快速开始与 OpenAI 兼容服务启动方式"))

    # 5. llama-server 文档（关键参数 + 快速开始 + 接口）
    u = "https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md"
    p = os.path.join(RAW, "llama_server.md")
    key_args = ["-m", "-c", "-t", "-ngl", "-fa", "--host", "--port", "--jinja",
                "--reasoning-format", "--reasoning-budget", "--api-key", "-cb", "--parallel"]
    quickref = """## 常用启动参数速查

- `-m, --model FNAME`：指定要加载的 GGUF 模型文件路径。
- `-c, --ctx-size N`：设置上下文窗口大小，例如 4096。
- `--host HOST`：服务监听地址，默认 127.0.0.1。
- `--port PORT`：服务监听端口，默认 9931。
- `-ngl, --n-gpu-layers N`：卸载到 GPU 的模型层数，可用 99 表示尽量全部卸载。
- `-t, --threads N`：生成阶段使用的 CPU 线程数。
- `--jinja`：启用 Jinja 对话模板。
- `--reasoning off`：关闭模型的思考（推理）模式。
- `--api-key KEY`：设置接口访问密钥。
- `--log-file FNAME`：把服务日志写入指定文件。

例如：`llama-server -m model.gguf -c 4096 --host 127.0.0.1 --port 8080 --jinja --reasoning off`。
"""
    parts = [
        "# LLaMA.cpp HTTP Server",
        "llama-server 是 llama.cpp 自带的轻量 HTTP 服务，提供 /completion、/v1/chat/completions 等接口。",
        quickref,
        "\n## 参数表（摘自官方文档）\n\n| 参数 | 说明 |\n| --- | --- |\n" + table_rows(p, key_args),
        "\n## Quick Start\n\n" + md_section(p, 448, 471),
        "\n## API 端点\n\n" + md_section(p, 487, 501),
        "\n## OpenAI 兼容接口\n\n" + md_section(p, 1367, 1380),
    ]
    manifest["docs"].append(save("llama_server", u, "\n".join(parts),
                                 "llama.cpp 官方 server 文档节选：常用启动参数、快速开始、健康检查与 OpenAI 兼容接口"))

    # 6. Chroma 文档
    u = "https://docs.trychroma.com/docs/overview/introduction"
    intro = md_section(os.path.join(RAW, "chroma_introduction.md"), 5)
    manage = md_section(os.path.join(RAW, "chroma_manage-collections.md"), 5, 340)
    query = md_section(os.path.join(RAW, "chroma_query-and-get.md"), 5, 140)
    query2 = md_section(os.path.join(RAW, "chroma_query-and-get.md"), 244, 330)
    chroma = intro + "\n\n" + manage + "\n\n" + query + "\n\n" + query2
    chroma = re.sub(r"\[card\]\s*", "", chroma)
    chroma = re.sub(r"\n{3,}", "\n\n", chroma)
    chroma = trim(chroma, 9000)
    manifest["docs"].append(save("chroma_docs", u, chroma,
                                 "Chroma 官方文档节选：定位与能力、集合创建/获取/删除、数据查询与返回结果结构"))

    # 7. Qwen3.5-2B 模型卡
    u = "https://modelscope.cn/models/unsloth/Qwen3.5-2B-GGUF"
    p = os.path.join(RAW, "qwen35_2b_readme.md")
    with open(p, encoding="utf-8") as f:
        lines = f.read().splitlines()
    quickref = """## Qwen3.5-2B 规格速查

- 模型名称：Qwen3.5-2B，参数量 2B（20 亿）。
- 网络结构：24 层，隐藏维度 2048，前馈网络中间维度 6144。
- 上下文长度：原生支持 262,144 个 token。
- 语言能力：支持 201 种语言和方言。
- 能力特点：统一的视觉-语言基础模型，支持思考（thinking）模式。
- 思考模式通过 API 参数 `enable_thinking` 控制，而不是 `/think`、`/nothink` 软切换。
- 许可证：Apache 2.0。
"""
    body = quickref + "\n" + "\n".join(lines[51:91]) + "\n\n" + "\n".join(lines[848:880])
    body = re.sub(r"```.*?```", "", body, flags=re.S)
    body = re.sub(r"\n{3,}", "\n\n", body)
    manifest["docs"].append(save("qwen35_2b_modelcard", u, body,
                                 "ModelScope 官方模型卡节选：Qwen3.5-2B 参数规模、网络结构、上下文长度与思考模式"))

    # 合并为延伸实验用的单一知识库（按“一、二、…”分节，便于 GraphRAG 逐节抽取）
    cn = "一二三四五六七八九十"
    merged = []
    for i, d in enumerate(manifest["docs"]):
        content = open(os.path.join(DATA_MAIN, d["file"]), encoding="utf-8").read()
        merged.append(f"{cn[i]}、{d['file'].replace('.txt', '')}（来源：{d['url']}）\n\n{content}")
    kb = "\n\n".join(merged)
    kb_path = os.path.join(DATA_EXT, "knowledge_base.txt")
    with open(kb_path, "w", encoding="utf-8") as f:
        f.write(kb)
    print(f"[OK] knowledge_base.txt: {len(kb)} 字符")

    with open(os.path.join(BASE, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()

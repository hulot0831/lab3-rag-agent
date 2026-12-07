# -*- coding: utf-8 -*-
"""Lab3 RAG Agent 主程序：文档加载 → 分块 → 向量化入库 → 语义检索 → 提示模板 → 本地大模型生成。

子命令：
    python main.py build            构建/重建向量库
    python main.py query "问题"     单次问答（打印检索片段与来源）
    python main.py chat             交互式多轮问答

环境变量：
    LLM_BASE_URL  默认 http://localhost:8080/v1
    LLM_MODEL     默认 qwen3.5-2b
    TOP_K         检索片段数，默认 3
    CHUNK_SIZE    分块字符数，默认 500
    CHUNK_OVERLAP 分块重叠字符数，默认 80
"""

import os
import sys
import time
from pathlib import Path

import chromadb
from openai import OpenAI
from pypdf import PdfReader

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_DIR = BASE_DIR / "chroma_db"
PROMPT_PATH = Path(os.environ.get("PROMPT_PATH", str(BASE_DIR / "prompts" / "rag_prompt.txt")))

CHUNK_SIZE = int(os.environ.get("CHUNK_SIZE", 500))
CHUNK_OVERLAP = int(os.environ.get("CHUNK_OVERLAP", 80))
TOP_K = int(os.environ.get("TOP_K", 3))
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "http://localhost:8080/v1")
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen3.5-2b")
COLLECTION_NAME = "rag_kb"


def strip_crawl_header(text):
    """去掉爬虫写入的来源/时间注释行，避免干扰向量检索（来源仍保存在 metadata）。"""
    lines = text.splitlines()
    if lines and lines[0].startswith("# 文档："):
        i = 0
        while i < len(lines) and lines[i].startswith("# "):
            i += 1
        return "\n".join(lines[i:]).lstrip("\n")
    return text


def load_documents():
    """读取 data 目录下的 TXT / PDF，返回 [(文件名, 文本)]。"""
    docs = []
    for path in sorted(DATA_DIR.iterdir()):
        if path.name.startswith("."):
            continue
        if path.suffix.lower() == ".txt":
            docs.append((path.name, strip_crawl_header(path.read_text(encoding="utf-8"))))
        elif path.suffix.lower() == ".pdf":
            reader = PdfReader(str(path))
            docs.append((path.name, "\n".join((p.extract_text() or "") for p in reader.pages)))
    if not docs:
        raise SystemExit(f"data 目录中没有可加载的 TXT/PDF 文档：{DATA_DIR}")
    print(f"[文档] 共加载 {len(docs)} 个文件: {[d[0] for d in docs]}")
    return docs


def split_text(text, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    """滑动窗口分块，优先在段落边界切断，保持语义完整。"""
    chunks, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            boundary = text.rfind("\n", start + size // 2, end)
            if boundary > start:
                end = boundary + 1
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        start = end - overlap if end < len(text) else end
    return chunks


def build_vector_db():
    t0 = time.time()
    docs = load_documents()
    client = chromadb.PersistentClient(path=str(DB_DIR))
    try:
        client.delete_collection(COLLECTION_NAME)
        print("[入库] 已删除旧向量库集合，重新构建")
    except Exception:
        pass
    collection = client.get_or_create_collection(COLLECTION_NAME)

    ids, documents, metadatas = [], [], []
    for filename, text in docs:
        chunks = split_text(text)
        print(f"[分块] {filename}: {len(text)} 字符 -> {len(chunks)} 块")
        for i, chunk in enumerate(chunks):
            ids.append(f"{filename}::{i}")
            documents.append(chunk)
            metadatas.append({"source": filename, "chunk": i})

    collection.add(ids=ids, documents=documents, metadatas=metadatas)
    elapsed = time.time() - t0
    print(f"[入库] 共 {len(ids)} 个文本块已写入向量库 -> {DB_DIR}")
    print(f"[完成] 构建耗时 {elapsed:.1f}s")
    return len(docs), len(ids), elapsed


def get_collection():
    client = chromadb.PersistentClient(path=str(DB_DIR))
    collections = [c.name for c in client.list_collections()]
    if COLLECTION_NAME not in collections:
        raise SystemExit("向量库不存在，请先执行：python main.py build")
    return client.get_collection(COLLECTION_NAME)


def retrieve(collection, query, top_k=TOP_K):
    t0 = time.time()
    result = collection.query(query_texts=[query], n_results=top_k)
    docs = result["documents"][0]
    metas = result["metadatas"][0]
    dists = result.get("distances", [[None] * len(docs)])[0]
    elapsed = time.time() - t0
    print(f"\n[检索] 命中 {len(docs)} 个片段，耗时 {elapsed*1000:.0f} ms")
    for i, (doc, meta, dist) in enumerate(zip(docs, metas, dists), 1):
        preview = doc.replace("\n", " ")[:120]
        print(f"  [{i}] 来源={meta['source']} 块#{meta['chunk']} 距离={dist:.4f} | {preview}...")
    return docs, metas, dists, elapsed


def render_prompt(context, query):
    """填充 {context} 与 {query}。"""
    template = PROMPT_PATH.read_text(encoding="utf-8")
    return template.replace("{context}", context).replace("{query}", query)


def generate(prompt):
    client = OpenAI(base_url=LLM_BASE_URL, api_key="not-needed", timeout=1800)  # CPU 推理慢，显式放宽超时
    resp = client.chat.completions.create(
        model=LLM_MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.1,   # RAG 强调忠实上下文，温度调低
        max_tokens=1024,
        extra_body={"chat_template_kwargs": {"enable_thinking": False}},
    )
    return resp.choices[0].message.content


def answer(query, top_k=TOP_K, verbose=True):
    collection = get_collection()
    docs, metas, dists, retrieve_s = retrieve(collection, query, top_k)
    context = "\n\n".join(
        f"[片段{i} | 来源: {m['source']} | 块#{m['chunk']}]\n{d}"
        for i, (d, m) in enumerate(zip(docs, metas), 1)
    )
    prompt = render_prompt(context, query)
    t0 = time.time()
    text = generate(prompt)
    gen_s = time.time() - t0
    if verbose:
        print("\n[回答]\n" + text.strip())
        print(f"\n[耗时] 检索 {retrieve_s*1000:.0f} ms + 生成 {gen_s:.1f} s")
    return text, docs, metas, dists, gen_s


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("build", "query", "chat"):
        print(__doc__)
        return
    cmd = sys.argv[1]
    if cmd == "build":
        build_vector_db()
    elif cmd == "query":
        if len(sys.argv) < 3:
            raise SystemExit('用法：python main.py query "你的问题"')
        answer(sys.argv[2])
    elif cmd == "chat":
        print("交互式 RAG 问答，输入 exit 退出。")
        while True:
            try:
                q = input("\n问题> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not q:
                continue
            if q.lower() in ("exit", "quit"):
                break
            answer(q)


if __name__ == "__main__":
    main()

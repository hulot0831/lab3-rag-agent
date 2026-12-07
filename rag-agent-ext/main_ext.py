# -*- coding: utf-8 -*-
"""Lab3 延伸实验主程序：LLM Wiki（全文直读）与 GraphRAG（图检索增强）对比。

子命令：
    python main_ext.py wiki "问题"            方案A：全文直读
    python main_ext.py graph-build [--force]  方案B：构建知识图谱（断点续传）
    python main_ext.py graph "问题"           方案B：局部图检索
    python main_ext.py graph-global "问题"    方案B：全局社区摘要
    python main_ext.py compare                三方案（含向量RAG）同题对比
"""

import json
import os
import re
import sys
import time
from pathlib import Path

import chromadb
import networkx as nx
from openai import OpenAI

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
PROMPT_DIR = BASE_DIR / "prompts"
GRAPH_DIR = BASE_DIR / "graph"
RESULT_DIR = BASE_DIR / "results"
GRAPH_PATH = GRAPH_DIR / "graph.json"
PARTIAL_PATH = GRAPH_DIR / "_partial.json"
STATE_PATH = RESULT_DIR / "_compare_state.json"
CHROMA_DIR = BASE_DIR / "chroma_db_ext"

LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "http://localhost:8080/v1")
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen3.5-2b")
TOP_K = 3
CHUNK_SIZE = 500
CHUNK_OVERLAP = 80

client = OpenAI(base_url=LLM_BASE_URL, api_key="not-needed", timeout=1800)


def llm_call(prompt, max_tokens=512, temperature=0.1):
    t0 = time.time()
    resp = client.chat.completions.create(
        model=LLM_MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=temperature,
        max_tokens=max_tokens,
        extra_body={"chat_template_kwargs": {"enable_thinking": False}},
    )
    text = resp.choices[0].message.content.strip()
    return text, time.time() - t0


def read_prompt(name):
    return (PROMPT_DIR / name).read_text(encoding="utf-8")


def load_kb():
    return (DATA_DIR / "knowledge_base.txt").read_text(encoding="utf-8")


def split_sections(kb):
    """按“一、二、…”标题分节。"""
    pattern = re.compile(r"(?m)^[一二三四五六七八九十]+、.*$")
    matches = list(pattern.finditer(kb))
    sections = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(kb)
        sections.append(kb[m.start():end].strip())
    return sections


def parse_json_array(text):
    """容错解析模型输出的 JSON 数组（可能夹带解释或被截断）。"""
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    start = text.find("[")
    if start == -1:
        return []
    body = text[start:]
    try:
        return json.loads(body)
    except Exception:
        pass
    # 截断容错：保留到最后一个完整对象，再补 ] 闭合
    last = body.rfind("}")
    if last != -1:
        try:
            return json.loads(body[:last + 1] + "]")
        except Exception:
            return []
    return []


# ---------------- 方案A：LLM Wiki ----------------

def wiki(query):
    kb = load_kb()
    prompt = read_prompt("wiki_prompt.txt").replace("{kb}", kb).replace("{query}", query)
    text, cost = llm_call(prompt, max_tokens=512)
    print(f"\n[方案A LLM Wiki] 全文 {len(kb)} 字符，耗时 {cost:.1f}s")
    print("\n[回答]\n" + text)
    return text, cost


# ---------------- 方案B：GraphRAG ----------------

def graph_build(force=False):
    GRAPH_DIR.mkdir(exist_ok=True)
    kb = load_kb()
    sections = split_sections(kb)
    print(f"[分节] 知识库共 {len(sections)} 节，开始逐节抽取三元组（每节一次 LLM 调用）...")

    cache = {}
    if PARTIAL_PATH.exists() and not force:
        cache = json.loads(PARTIAL_PATH.read_text(encoding="utf-8"))
        print(f"[续传] 已从 {PARTIAL_PATH.name} 恢复 {len(cache)} 节结果")

    extract_tpl = read_prompt("extract_prompt.txt")
    for i, sec in enumerate(sections):
        title = sec.splitlines()[0]
        if str(i) in cache:
            print(f"节{i} 「{title}」已完成，跳过")
            continue
        prompt = extract_tpl.replace("{text}", sec)
        text, cost = llm_call(prompt, max_tokens=1200, temperature=0)
        triples = parse_json_array(text)
        if not triples:
            # temperature=0 时重试必须改写输入，附加纠正性说明
            fix = prompt + "\n\n注意：上次输出无法解析。请只输出 JSON 数组，不要解释，不要 markdown 代码块。"
            text, cost2 = llm_call(fix, max_tokens=1200, temperature=0.2)
            triples = parse_json_array(text)
            cost += cost2
        triples = [t for t in triples if isinstance(t, dict) and {"s", "r", "o"} <= set(t)]
        cache[str(i)] = {"title": title, "triples": triples}
        PARTIAL_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"节{i} 「{title}」抽取 {len(triples)} 条三元组，耗时 {cost:.1f}s")

    all_triples = []
    for i, item in sorted(cache.items(), key=lambda x: int(x[0])):
        for t in item["triples"]:
            all_triples.append({"s": t["s"], "r": t["r"], "o": t["o"], "source": f"节{item['title'].split('、')[0]}"})

    G = nx.Graph()
    for t in all_triples:
        G.add_edge(t["s"], t["o"])
    communities = list(nx.community.greedy_modularity_communities(G)) if G.number_of_edges() else []
    print(f"[建图] 实体 {G.number_of_nodes()} 个，三元组 {len(all_triples)} 条，社区 {len(communities)} 个")

    community_tpl = read_prompt("community_prompt.txt")
    comm_out = []
    for cid, nodes in enumerate(communities):
        nodes = set(nodes)
        rel = [t for t in all_triples if t["s"] in nodes or t["o"] in nodes]
        triples_text = "\n".join(f"{t['s']}——[{t['r']}]--> {t['o']}" for t in rel)
        prompt = community_tpl.replace("{triples}", triples_text)
        summary, cost = llm_call(prompt, max_tokens=256, temperature=0.2)
        comm_out.append({"id": cid, "entities": sorted(nodes), "n_triples": len(rel), "summary": summary})
        print(f"社区{cid}: {len(nodes)} 个实体, {len(rel)} 条三元组, 摘要耗时 {cost:.1f}s")

    graph = {"entities": sorted(G.nodes()), "triples": all_triples, "communities": comm_out}
    GRAPH_PATH.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[完成] 图谱已保存 -> {GRAPH_PATH}")


def load_graph():
    if not GRAPH_PATH.exists():
        raise SystemExit("图谱不存在，请先执行：python main_ext.py graph-build")
    return json.loads(GRAPH_PATH.read_text(encoding="utf-8"))


def _bigrams(text):
    return {text[i:i + 2] for i in range(len(text) - 1)}


def match_entities(graph, query, top=5):
    ents = [e for e in graph["entities"] if e and e in query]
    if ents:
        return ents
    qb = _bigrams(query)
    scored = []
    for e in graph["entities"]:
        if not e:
            continue
        overlap = len(_bigrams(e) & qb)
        if overlap:
            scored.append((overlap, e))
    scored.sort(reverse=True)
    return [e for _, e in scored[:top]]


def graph_query(query, use_global=False):
    graph = load_graph()
    if use_global:
        summaries = "\n\n".join(
            f"[社区{c['id']} | 实体 {len(c['entities'])} 个 | 三元组 {c['n_triples']} 条]\n{c['summary']}"
            for c in graph["communities"]
        )
        print(f"[检索] 使用全部 {len(graph['communities'])} 个社区摘要")
        prompt = read_prompt("global_prompt.txt").replace("{summaries}", summaries).replace("{query}", query)
        text, cost = llm_call(prompt, max_tokens=512)
        print(f"\n[回答]\n{text}\n\n[耗时] {cost:.1f}s")
        return text, cost

    ents = match_entities(graph, query)
    if not ents:
        print("[检索] 未命中实体，确定性拒答（0 次 LLM 调用）")
        text = "抱歉，知识图谱中未找到该问题的相关答案。"
        print("\n[回答]\n" + text)
        return text, 0.0

    rel = [t for t in graph["triples"] if t["s"] in ents or t["o"] in ents]
    print(f"[检索] 命中实体{ents}, 召回 {len(rel)} 条三元组")
    context = "\n".join(f"{t['s']}——[{t['r']}]--> {t['o']}（来源: {t['source']}）" for t in rel)
    prompt = read_prompt("graph_prompt.txt").replace("{context}", context).replace("{query}", query)
    text, cost = llm_call(prompt, max_tokens=512)
    print(f"\n[回答]\n{text}\n\n[耗时] {cost:.1f}s")
    return text, cost


# ---------------- 方案C：向量RAG（同一知识库） ----------------

def split_text(text, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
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


def get_vector_collection():
    c = chromadb.PersistentClient(path=str(CHROMA_DIR))
    names = [x.name for x in c.list_collections()]
    if "rag_kb_ext" in names and c.get_collection("rag_kb_ext").count() > 0:
        return c.get_collection("rag_kb_ext")
    col = c.get_or_create_collection("rag_kb_ext")
    chunks = [x for x in split_text(load_kb()) if not x.startswith("#")]
    col.add(ids=[f"ext::{i}" for i in range(len(chunks))], documents=chunks,
            metadatas=[{"source": "knowledge_base.txt", "chunk": i} for i in range(len(chunks))])
    print(f"[方案C] 已构建延伸实验向量库，共 {len(chunks)} 块")
    return col


def vector_query(query):
    col = get_vector_collection()
    t0 = time.time()
    r = col.query(query_texts=[query], n_results=TOP_K)
    context = "\n\n".join(r["documents"][0])
    prompt = read_prompt("rag_prompt.txt").replace("{context}", context).replace("{query}", query)
    text, cost = llm_call(prompt, max_tokens=512)
    total = cost + (time.time() - t0 - cost)
    print(f"\n[方案C 向量RAG] 召回 {len(r['documents'][0])} 个片段，耗时 {total:.1f}s")
    print("\n[回答]\n" + text)
    return text, total


# ---------------- 一键对比 ----------------

def compare():
    RESULT_DIR.mkdir(exist_ok=True)
    questions = json.loads((DATA_DIR / "test_questions.json").read_text(encoding="utf-8"))
    state = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {}

    for item in questions:
        qid, qtype, q = item["id"], item["type"], item["q"]
        for scheme, fn in (
            ("A", lambda: wiki(q)),
            ("B", lambda: graph_query(q, use_global=(qtype == "global"))),
            ("C", lambda: vector_query(q)),
        ):
            key = f"{qid}-{scheme}"
            if key in state:
                print(f"[跳过] 问题{qid} 方案{scheme} 已完成")
                continue
            print(f"\n===== 问题{qid} [{qtype}] 方案{scheme} =====")
            text, cost = fn()
            state[key] = {"id": qid, "type": qtype, "q": q, "scheme": scheme,
                          "answer": text, "seconds": round(cost, 1)}
            STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            write_comparison(state, questions)

    write_comparison(state, questions)
    print(f"\n[完成] 对比结果 -> {RESULT_DIR / 'comparison.md'}")


def write_comparison(state, questions):
    lines = ["# Lab3 延伸实验：知识增强方案对比结果", "", "## 汇总表", "",
             "| 问题 | 类型 | 方案 | 耗时(s) |", "| --- | --- | --- | --- |"]
    names = {"A": "A LLM Wiki（全文直读）", "B": "B GraphRAG（图检索增强）", "C": "C 向量RAG（top_k=3）"}
    for item in questions:
        for s in "ABC":
            e = state.get(f"{item['id']}-{s}")
            if e:
                lines.append(f"| 问题{item['id']} | {item['type']} | {names[s]} | {e['seconds']} |")
    lines += ["", "## 分题详细回答"]
    for item in questions:
        lines += ["", f"## 问题{item['id']} [{item['type']}] {item['q']}"]
        for s in "ABC":
            e = state.get(f"{item['id']}-{s}")
            if e:
                lines += [f"### 方案{s}（{e['seconds']}s）", "", e["answer"].strip(), ""]
    (RESULT_DIR / "comparison.md").write_text("\n".join(lines), encoding="utf-8")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd = sys.argv[1]
    if cmd == "wiki":
        wiki(sys.argv[2])
    elif cmd == "graph-build":
        graph_build(force="--force" in sys.argv)
    elif cmd == "graph":
        graph_query(sys.argv[2])
    elif cmd == "graph-global":
        graph_query(sys.argv[2], use_global=True)
    elif cmd == "vector":
        vector_query(sys.argv[2])
    elif cmd == "compare":
        compare()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()

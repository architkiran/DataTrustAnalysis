"""Blast radius: map a failing source table to every downstream dbt model and dashboard exposure."""
from __future__ import annotations

import json
import os
import pathlib
from collections import deque

DEFAULT_MANIFEST = pathlib.Path(os.environ.get("DBT_MANIFEST", "dbt/target/manifest.json"))


def load_manifest(path: str | pathlib.Path | None = None, conn=None) -> dict | None:
    """Prefer the dbt manifest file; fall back to the latest snapshot stored in the database."""
    p = pathlib.Path(path or DEFAULT_MANIFEST)
    if p.exists():
        return json.loads(p.read_text())
    if conn is not None:
        row = conn.execute("SELECT manifest FROM dq.lineage_snapshots ORDER BY id DESC LIMIT 1").fetchone()
        return row["manifest"] if row else None
    return None


def slim(manifest: dict) -> dict:
    return {
        "sources": {k: {"name": v["name"]} for k, v in manifest.get("sources", {}).items()},
        "nodes": {k: {"name": v["name"]} for k, v in manifest.get("nodes", {}).items()
                  if k.split(".")[0] in ("model", "seed", "snapshot")},
        "exposures": {k: {"name": v["name"], "label": v.get("label"), "owner": v.get("owner")}
                      for k, v in manifest.get("exposures", {}).items()},
        "child_map": manifest.get("child_map", {}),
    }


def store_manifest(conn, path: str | pathlib.Path | None = None) -> bool:
    p = pathlib.Path(path or DEFAULT_MANIFEST)
    if not p.exists():
        return False
    conn.execute("INSERT INTO dq.lineage_snapshots (manifest) VALUES (%s)", (json.dumps(slim(json.loads(p.read_text()))),))
    conn.execute("DELETE FROM dq.lineage_snapshots WHERE id < (SELECT max(id) - 4 FROM dq.lineage_snapshots)")
    return True


def _source_id(manifest: dict, table: str) -> str | None:
    for uid, node in manifest.get("sources", {}).items():
        if node["name"] == table:
            return uid
    return None


def downstream(manifest: dict | None, table: str) -> list[dict]:
    """Breadth-first walk of child_map from the source node. Tests are skipped, exposures kept."""
    if not manifest:
        return []
    start = _source_id(manifest, table)
    if not start:
        return []
    seen, out, queue = {start}, [], deque([(start, 0)])
    while queue:
        uid, depth = queue.popleft()
        for child in manifest.get("child_map", {}).get(uid, []):
            if child in seen:
                continue
            seen.add(child)
            kind = child.split(".")[0]
            if kind == "test":
                continue
            node = manifest.get("nodes", {}).get(child) or manifest.get("exposures", {}).get(child) or {}
            out.append({"id": child, "name": node.get("name", child.split(".")[-1]), "type": kind,
                        "depth": depth + 1,
                        "label": node.get("label") or node.get("name", ""),
                        "owner": (node.get("owner") or {}).get("name") if kind == "exposure" else None})
            queue.append((child, depth + 1))
    return out


def graph(manifest: dict | None) -> dict:
    """Nodes and edges for the demo's lineage view."""
    if not manifest:
        return {"nodes": [], "edges": []}
    nodes, edges = [], []
    for section in ("sources", "nodes", "exposures"):
        for uid, n in manifest.get(section, {}).items():
            kind = uid.split(".")[0]
            if kind in ("test", "seed", "analysis", "operation"):
                continue
            nodes.append({"id": uid, "name": n["name"], "type": kind})
    ids = {n["id"] for n in nodes}
    for parent, kids in manifest.get("child_map", {}).items():
        for k in kids:
            if parent in ids and k in ids:
                edges.append({"from": parent, "to": k})
    return {"nodes": nodes, "edges": edges}

# -*- coding: utf-8 -*-
"""
sync_kg.py — генератор плана синхронизации KG для агента (MCP light-режим).

Архитектура (с 24.12.2026): локальный mempalace НЕ используется.
Извлечение фактов (AST + курируемый CHECK_KG.py) выполняется локально,
дифф против последнего состояния пишется в .kg_sync_plan.json,
а применение плана — агентом через MCP-инструменты `mempalace`
(mempalace-light-mcp на сервере 192.168.10.217): palace_query / palace_exec.
Полный порядок — docs/kg_sync_workflow.md.

Запуск:
    python3 sync_kg.py [корень_проекта]
Результат: .kg_sync_plan.json + сводка в stdout.
"""
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from kg_scanner import build_payload

BASE_DIR = Path(__file__).resolve().parent
DRAWERS_STATE_FILE = BASE_DIR / ".kg_drawers_state.json"
TRIPLES_STATE_FILE = BASE_DIR / ".kg_triples_state.json"
PLAN_FILE = BASE_DIR / ".kg_sync_plan.json"

WING = "sbp_mq"
SINGLETON_PREDICATES = {"total_lines", "total_files", "purpose", "has_methods", "endpoint"}
MAX_KG_VALUE_LEN = 128  # mempalace config.MAX_NAME_LENGTH

_truncated = 0


def _clip(value: str) -> str:
    """Обрезает значение KG до лимита mempalace (128 символов)."""
    global _truncated
    if len(value) <= MAX_KG_VALUE_LEN:
        return value
    _truncated += 1
    return value[: MAX_KG_VALUE_LEN - 1] + "…"


def _load_json(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
    return default


def _save_json(path: Path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def build_kg_plan(payload: dict) -> dict:
    """Дифф triples против .kg_triples_state.json -> ops для palace_exec."""
    prev_tuples = [tuple(t) for t in _load_json(TRIPLES_STATE_FILE, [])]
    existing = {f"{s}||{p}||{o}" for s, p, o in prev_tuples}
    existing_by_sp: dict[tuple[str, str], list[str]] = {}
    for s, p, o in prev_tuples:
        existing_by_sp.setdefault((s, p), []).append(o)

    desired_tuples = [tuple(t) for t in payload["triples"]]
    desired_set = {f"{s}||{p}||{o}" for s, p, o in desired_tuples}

    add_ops, supersede_ops = [], []
    superseded_old = set()
    for subj, pred, obj in desired_tuples:
        if f"{subj}||{pred}||{obj}" in existing:
            continue
        if pred in SINGLETON_PREDICATES and (subj, pred) in existing_by_sp:
            old_objs = [o for o in existing_by_sp[(subj, pred)] if f"{subj}||{pred}||{o}" not in desired_set]
            if old_objs:
                old_obj = old_objs[0]
                supersede_ops.append([_clip(subj), _clip(pred), _clip(old_obj), _clip(obj)])
                superseded_old.add(f"{subj}||{pred}||{old_obj}")
                continue
        add_ops.append([_clip(subj), _clip(pred), _clip(obj)])

    invalidate_ops = []
    stale_tuples = [t for t in prev_tuples if f"{t[0]}||{t[1]}||{t[2]}" not in desired_set]
    for subj, pred, obj in set(stale_tuples + [tuple(t) for t in payload["deprecated"]]):
        key = f"{subj}||{pred}||{obj}"
        if key not in superseded_old and key not in desired_set:
            invalidate_ops.append([_clip(subj), _clip(pred), _clip(obj)])

    return {"add": add_ops, "supersede": supersede_ops, "invalidate": invalidate_ops}


def build_drawer_plan(payload: dict) -> dict:
    """Дифф drawers против .kg_drawers_state.json -> ops для palace_exec.

    ВАЖНО: prev_drawer_id в стейте может указывать на старую (локальную) базу —
    агент обязан перепроверить id на удалённом palace по content drawer'а.
    """
    state = _load_json(DRAWERS_STATE_FILE, {})
    desired_keys = {d["key"] for d in payload["drawers"]}
    upsert, delete = [], []

    for item in payload["drawers"]:
        key = item["key"]
        content = item["content"]
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
        prev = state.get(key)
        if prev and prev.get("hash") == digest:
            continue
        upsert.append({
            "key": key,
            "room": item["room"],
            "content": content,
            "digest": digest,
            "prev_drawer_id": (prev or {}).get("drawer_id"),
        })

    for stale_key, prev in state.items():
        if stale_key not in desired_keys:
            delete.append({"key": stale_key, "prev_drawer_id": prev.get("drawer_id")})

    return {"upsert": upsert, "delete": delete}


def build_plan(root_dir: str = ".") -> dict:
    payload = build_payload(root_dir)
    kg = build_kg_plan(payload)
    drawers = build_drawer_plan(payload)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "wing": WING,
        "kg": kg,
        "drawers": drawers,
        "triples_desired": [list(t) for t in payload["triples"]],
        "stats": {
            "kg_add": len(kg["add"]),
            "kg_supersede": len(kg["supersede"]),
            "kg_invalidate": len(kg["invalidate"]),
            "drawer_upsert": len(drawers["upsert"]),
            "drawer_delete": len(drawers["delete"]),
            "truncated_values": _truncated,
        },
    }


if __name__ == "__main__":
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    plan = build_plan(root)
    _save_json(PLAN_FILE, plan)
    print(json.dumps({"plan_file": str(PLAN_FILE), **plan["stats"]}, ensure_ascii=False, indent=2))
    print("Применение — через docs/kg_sync_workflow.md (MCP light, wing sbp_mq).", file=sys.stderr)
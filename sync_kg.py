# -*- coding: utf-8 -*-
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from kg_scanner import build_payload

BASE_DIR = Path(__file__).resolve().parent
DRAWERS_STATE_FILE = BASE_DIR / ".kg_drawers_state.json"
TRIPLES_STATE_FILE = BASE_DIR / ".kg_triples_state.json"
SINGLETON_PREDICATES = {"total_lines", "total_files", "purpose", "has_methods", "endpoint"}
DEFAULT_MEMPALACE_MCP = (
    os.path.expandvars(r"%USERPROFILE%\AppData\Roaming\uv\tools\mempalace\Scripts\mempalace-mcp.exe")
    if os.name == "nt"
    else os.path.expanduser("~/.local/bin/mempalace-mcp")
)


class MemPalaceMcpClient:
    def __init__(self, mcp_bin: str = DEFAULT_MEMPALACE_MCP):
        exe = mcp_bin if os.path.exists(mcp_bin) else (shutil.which("mempalace-mcp") or mcp_bin)
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env.setdefault("MEMPALACE_WING", "sbp_mq")
        self.proc = subprocess.Popen(
            [exe],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
            bufsize=1,
        )
        self._req_id = 0
        self._initialize()

    def _send(self, msg: dict):
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def _recv(self) -> dict:
        assert self.proc.stdout is not None
        while True:
            line = self.proc.stdout.readline()
            if not line:
                err = self.proc.stderr.read() if self.proc.stderr else ""
                raise RuntimeError(f"MemPalace MCP завершился неожиданно: {err}")
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "id" in data:
                return data

    def _initialize(self):
        self._req_id += 1
        self._send({
            "jsonrpc": "2.0",
            "id": self._req_id,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "sync_kg", "version": "4.0"},
            },
        })
        self._recv()
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def call_tool(self, name: str, arguments: dict) -> dict:
        self._req_id += 1
        self._send({
            "jsonrpc": "2.0",
            "id": self._req_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        })
        resp = self._recv()
        if "error" in resp:
            raise RuntimeError(resp["error"])
        result = resp.get("result", {})
        if result.get("isError"):
            content = result.get("content", [])
            err_text = content[0].get("text", str(result)) if content else str(result)
            raise RuntimeError(err_text)
        if "structuredContent" in result:
            return result["structuredContent"]
        content = result.get("content", [])
        if content and isinstance(content, list) and "text" in content[0]:
            try:
                return json.loads(content[0]["text"])
            except Exception:
                return {"raw": content[0]["text"]}
        return result

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=5)


def _load_json(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
    return default


def _save_json(path: Path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def sync_drawers(client: MemPalaceMcpClient, drawers: list[dict], wing: str = "sbp_mq") -> dict:
    state = _load_json(DRAWERS_STATE_FILE, {})
    desired_keys = {d["key"] for d in drawers}
    added, updated, deleted, failed = 0, 0, 0, 0

    for item in drawers:
        key = item["key"]
        room = item["room"]
        content = item["content"]
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
        prev = state.get(key)

        if prev and prev.get("hash") == digest and prev.get("drawer_id"):
            continue

        if prev and prev.get("drawer_id"):
            try:
                client.call_tool("mempalace_update_drawer", {
                    "drawer_id": prev["drawer_id"],
                    "content": content,
                    "wing": wing,
                    "room": room,
                })
                state[key] = {"drawer_id": prev["drawer_id"], "hash": digest, "room": room}
                updated += 1
                continue
            except Exception:
                pass

        try:
            res = client.call_tool("mempalace_add_drawer", {
                "content": content,
                "wing": wing,
                "room": room,
            })
            drawer_id = res.get("drawer_id") or res.get("id") if isinstance(res, dict) else None
            state[key] = {"drawer_id": drawer_id, "hash": digest, "room": room}
            added += 1
        except Exception as e:
            failed += 1
            print(f"Ошибка drawer ({key}): {e}", file=sys.stderr)

    for stale_key in list(state.keys()):
        if stale_key not in desired_keys:
            drawer_id = state[stale_key].get("drawer_id")
            if drawer_id:
                try:
                    client.call_tool("mempalace_delete_drawer", {"drawer_id": drawer_id})
                except Exception:
                    pass
            del state[stale_key]
            deleted += 1

    _save_json(DRAWERS_STATE_FILE, state)
    return {"total": len(drawers), "added": added, "updated": updated, "deleted": deleted, "failed": failed}


def sync_direct(payload: dict):
    try:
        client = MemPalaceMcpClient()
    except RuntimeError as e:
        if "Peer MCP writer active" in str(e):
            print(json.dumps({"status": "skipped_locked", "reason": str(e)}, ensure_ascii=False))
            return
        raise

    try:
        prev_tuples = [tuple(t) for t in _load_json(TRIPLES_STATE_FILE, [])]
        existing = {f"{s}||{p}||{o}" for s, p, o in prev_tuples}
        existing_by_sp: dict[tuple[str, str], list[str]] = {}
        for s, p, o in prev_tuples:
            existing_by_sp.setdefault((s, p), []).append(o)

        desired_tuples = [tuple(t) for t in payload["triples"]]
        desired_set = {f"{s}||{p}||{o}" for s, p, o in desired_tuples}
        superseded_old = set()
        superseded, added, invalidated, failed = 0, 0, 0, 0

        for subj, pred, obj in desired_tuples:
            if f"{subj}||{pred}||{obj}" in existing:
                continue

            if pred in SINGLETON_PREDICATES and (subj, pred) in existing_by_sp:
                old_objs = [o for o in existing_by_sp[(subj, pred)] if f"{subj}||{pred}||{o}" not in desired_set]
                if old_objs:
                    old_obj = old_objs[0]
                    try:
                        client.call_tool("mempalace_kg_supersede", {
                            "subject": subj,
                            "predicate": pred,
                            "old_object": old_obj,
                            "new_object": obj,
                        })
                        superseded += 1
                        superseded_old.add(f"{subj}||{pred}||{old_obj}")
                        existing_by_sp[(subj, pred)].remove(old_obj)
                        continue
                    except Exception:
                        pass

            try:
                client.call_tool("mempalace_kg_add", {"subject": subj, "predicate": pred, "object": obj})
                added += 1
            except Exception as e:
                failed += 1
                print(f"Ошибка add ({subj}, {pred}, {obj}): {e}", file=sys.stderr)

        stale_tuples = [t for t in prev_tuples if f"{t[0]}||{t[1]}||{t[2]}" not in desired_set]
        for subj, pred, obj in set(stale_tuples + [tuple(t) for t in payload["deprecated"]]):
            key = f"{subj}||{pred}||{obj}"
            if key not in superseded_old and key not in desired_set:
                try:
                    client.call_tool("mempalace_kg_invalidate", {"subject": subj, "predicate": pred, "object": obj})
                    invalidated += 1
                except Exception:
                    pass

        if failed == 0:
            _save_json(TRIPLES_STATE_FILE, [list(t) for t in desired_tuples])

        drawers_stats = sync_drawers(client, payload.get("drawers", []))

        print(json.dumps({
            "total_in_checklist": len(desired_tuples),
            "already_in_kg": len(existing),
            "superseded": superseded,
            "invalidated": invalidated,
            "added_new": added,
            "failed": failed,
            "drawers": drawers_stats,
        }, ensure_ascii=False, indent=2))
    finally:
        client.close()


if __name__ == "__main__":
    sync_direct(build_payload("."))

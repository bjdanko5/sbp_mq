# -*- coding: utf-8 -*-
import ast
from pathlib import Path
from CHECK_KG import GLOBAL_PROPS, MODULES_KG, SCRIPTS

DEPRECATED_TRIPLES = []

IGNORE_DIRS = {".venv", "__pycache__", ".git", "tests", "logs", ".pytest_cache", ".ruff_cache"}
IGNORE_FILES = {"CHECK_KG.py", "sync_kg.py", "kg_scanner.py"}


def _first_doc_line(node: ast.AST, limit: int = 140) -> str:
    doc = ast.get_docstring(node)
    if not doc:
        return ""
    lines = doc.strip().splitlines()
    return lines[0][:limit] if lines else ""


def _extract_route(dec: ast.expr) -> tuple[str, str] | None:
    if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
        return None
    method = dec.func.attr.upper()
    if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "WEBSOCKET", "API_ROUTE"}:
        return None
    if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
        return method, dec.args[0].value
    return method, ""


def scan_modules_metrics(root: Path) -> list[tuple[str, str, str]]:
    triples = []
    modules_dir = root / "modules"
    if not modules_dir.is_dir():
        return triples
    for mod_dir in sorted(modules_dir.iterdir()):
        if not mod_dir.is_dir() or mod_dir.name.startswith((".", "_")):
            continue
        py_files = [f for f in mod_dir.rglob("*.py") if not any(p in f.parts for p in IGNORE_DIRS)]
        if not py_files:
            continue
        total_lines = sum(
            len(f.read_text(encoding="utf-8", errors="ignore").splitlines()) for f in py_files
        )
        triples.append((mod_dir.name, "part_of", "sbp_mq"))
        triples.append((mod_dir.name, "total_files", str(len(py_files))))
        triples.append((mod_dir.name, "total_lines", str(total_lines)))
        for f in sorted(py_files):
            triples.append((mod_dir.name, "contains_file", f.relative_to(root).as_posix()))
    return triples


def scan_docs_and_root(root: Path) -> list[tuple[str, str, str]]:
    triples = []
    for f in sorted(root.iterdir()):
        if f.is_file() and f.name not in IGNORE_FILES and not f.name.startswith("."):
            if f.suffix in {".py", ".sh", ".json", ".txt", ".md"}:
                triples.append(("sbp_mq", "has_root_file", f.name))
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        for md in sorted(docs_dir.rglob("*.md")):
            rel = md.relative_to(root).as_posix()
            title = next(
                (f" ({l.lstrip('#').strip()[:120]})" for l in md.read_text(encoding="utf-8", errors="ignore").splitlines() if l.strip().startswith("#")),
                "",
            )
            triples.append(("sbp_mq", "has_resource", f"{rel}{title}"))
    for folder in ("static", "templates"):
        d = root / folder
        if d.is_dir():
            for asset in sorted(d.rglob("*")):
                if asset.is_file():
                    triples.append(("sbp_mq", "has_resource", asset.relative_to(root).as_posix()))
    return triples


def scan_codebase_ast(root: Path) -> list[tuple[str, str, str]]:
    auto_triples = []
    for py_file in sorted(root.rglob("*.py")):
        if any(p in py_file.parts for p in IGNORE_DIRS) or py_file.name in IGNORE_FILES:
            continue
        rel_path = py_file.relative_to(root).as_posix()
        try:
            tree = ast.parse(py_file.read_text(encoding="utf-8", errors="ignore"), filename=rel_path)
        except SyntaxError:
            continue
        mod_doc = _first_doc_line(tree, 180)
        if mod_doc:
            auto_triples.append((rel_path, "purpose", mod_doc))
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                auto_triples.append((rel_path, "defines_class", node.name))
                cls_doc = _first_doc_line(node, 180)
                if cls_doc:
                    auto_triples.append((node.name, "purpose", cls_doc))
                methods = [m.name for m in node.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and not m.name.startswith("_")]
                if methods:
                    auto_triples.append((node.name, "has_methods", ", ".join(methods)))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                route_info = next((_extract_route(d) for d in node.decorator_list if _extract_route(d)), None)
                doc_short = _first_doc_line(node, 160)
                if route_info:
                    m, url = route_info
                    desc = f"{m} {url} -> {rel_path}:{node.name}" + (f" ({doc_short})" if doc_short else "")
                    auto_triples.append(("sbp_mq", "has_route", desc))
                    auto_triples.append((f"{rel_path}:{node.name}", "endpoint", f"{m} {url}"))
                if not node.name.startswith("_"):
                    auto_triples.append((rel_path, "defines_func", node.name))
                    if doc_short:
                        auto_triples.append((f"{rel_path}:{node.name}", "purpose", doc_short))
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith(("modules.", "routes.", "models.", "config", "db")):
                    auto_triples.append((rel_path, "imports", node.module))
    return auto_triples


def build_search_drawers(root: Path) -> list[dict]:
    """Формирует компактные выжимки модулей и роутов для векторного поиска MemPalace."""
    drawers = []

    modules_dir = root / "modules"
    if modules_dir.is_dir():
        for mod_dir in sorted(modules_dir.iterdir()):
            if not mod_dir.is_dir() or mod_dir.name.startswith((".", "_")):
                continue
            py_files = sorted(
                f for f in mod_dir.rglob("*.py") if not any(p in f.parts for p in IGNORE_DIRS)
            )
            if not py_files:
                continue

            files_desc = []
            for f in py_files:
                rel = f.relative_to(root).as_posix()
                try:
                    tree = ast.parse(f.read_text(encoding="utf-8", errors="ignore"), filename=rel)
                    doc = _first_doc_line(tree, 120)
                    classes = [n.name for n in tree.body if isinstance(n, ast.ClassDef)]
                    funcs = [
                        n.name for n in tree.body
                        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("_")
                    ]
                    parts = [rel]
                    if doc:
                        parts.append(f"— {doc}")
                    if classes:
                        parts.append(f"[classes: {', '.join(classes)}]")
                    if funcs:
                        parts.append(f"[funcs: {', '.join(funcs)}]")
                    files_desc.append(" ".join(parts))
                except SyntaxError:
                    files_desc.append(rel)

            kg_facts = [
                f"{p}: {o}" for _, p, o in MODULES_KG.get(mod_dir.name, [])
                if p not in {"part_of"}
            ]
            lines = [
                f"Модуль sbp_mq: {mod_dir.name} (папка modules/{mod_dir.name})",
                "Архитектура и правила: " + "; ".join(kg_facts) if kg_facts else "",
                "Файлы и публичный API:\n- " + "\n- ".join(files_desc),
            ]
            drawers.append({
                "key": f"mod:{mod_dir.name}",
                "room": "code_modules",
                "content": "\n".join(line for line in lines if line),
            })

    routes_by_file: dict[str, list[str]] = {}
    for py_file in sorted(root.rglob("*.py")):
        if any(p in py_file.parts for p in IGNORE_DIRS) or py_file.name in IGNORE_FILES:
            continue
        rel_path = py_file.relative_to(root).as_posix()
        try:
            tree = ast.parse(py_file.read_text(encoding="utf-8", errors="ignore"), filename=rel_path)
        except SyntaxError:
            continue

        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                route_info = next((_extract_route(d) for d in node.decorator_list if _extract_route(d)), None)
                if route_info:
                    m, url = route_info
                    fn_doc = _first_doc_line(node, 140)
                    entry = f"{m} {url} -> {node.name}()" + (f" — {fn_doc}" if fn_doc else "")
                    routes_by_file.setdefault(rel_path, []).append(entry)

    for rel_path, endpoints in sorted(routes_by_file.items()):
        content = (
            f"FastAPI эндпоинты файла {rel_path} (проект sbp_mq):\n- "
            + "\n- ".join(endpoints)
        )
        drawers.append({
            "key": f"routes:{rel_path}",
            "room": "api_routes",
            "content": content,
        })

    return drawers


def build_payload(root_dir: str = ".") -> dict:
    root = Path(root_dir).resolve()
    triples = list(GLOBAL_PROPS)
    for mod_triples in MODULES_KG.values():
        triples.extend(mod_triples)
    for group, data in SCRIPTS.items():
        triples.append((group, "part_of", "sbp_mq"))
        triples.append((group, "responsible_for", data["description"]))
        triples.extend(data.get("kg", []))
    triples.extend(scan_modules_metrics(root))
    triples.extend(scan_docs_and_root(root))
    triples.extend(scan_codebase_ast(root))
    unique_triples = list(dict.fromkeys(triples))
    return {
        "subjects": sorted({t[0] for t in unique_triples}),
        "triples": unique_triples,
        "deprecated": DEPRECATED_TRIPLES,
        "drawers": build_search_drawers(root),
    }

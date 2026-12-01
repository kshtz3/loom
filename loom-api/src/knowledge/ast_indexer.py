"""Project-scoped Python AST symbol and call/import graph indexer."""
import ast
from collections import deque
import logging
from pathlib import Path
from typing import Any

from lib.exceptions import ValidationFailed

logger = logging.getLogger(__name__)

SKIP_DIRS = frozenset({".git", "__pycache__", "node_modules", ".venv", "venv", "dist", ".pytest_cache"})


def _require_project_id(project_id: str) -> str:
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValidationFailed("project_id must be a non-empty string", field="project_id")
    return project_id.strip()


def _resolve_dotted_name(node: ast.AST) -> str | None:
    """Resolve an ast.Name or ast.Attribute chain into a dotted symbol string."""
    parts: list[str] = []
    current: ast.AST = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
        return ".".join(reversed(parts))
    return None


class _AstGraphVisitor(ast.NodeVisitor):
    """Collect class, function, method definitions and import/call edges."""

    def __init__(self, project_id: str, file_path: str, module_name: str) -> None:
        self.project_id = project_id
        self.file_path = file_path
        self.module_name = module_name
        self._scope: list[tuple[str, str]] = []
        self.nodes: list[dict[str, Any]] = []
        self.edges: list[dict[str, Any]] = []

    def _current_symbol(self) -> str:
        if not self._scope:
            return self.module_name
        names = [name for name, _ in self._scope]
        return f"{self.module_name}.{'.'.join(names)}" if self.module_name else ".".join(names)

    def _qualified(self, name: str) -> str:
        parent = self._current_symbol()
        return f"{parent}.{name}" if parent else name

    def _add_node(self, name: str, kind: str, node: ast.AST) -> str:
        symbol = self._qualified(name)
        self.nodes.append(
            {
                "project_id": self.project_id,
                "symbol": symbol,
                "name": name,
                "kind": kind,
                "file_path": self.file_path,
                "lineno": getattr(node, "lineno", 0),
                "end_lineno": getattr(node, "end_lineno", None),
            }
        )
        return symbol

    def _add_edge(self, source: str, target: str, kind: str, lineno: int) -> None:
        self.edges.append(
            {
                "project_id": self.project_id,
                "source": source,
                "target": target,
                "kind": kind,
                "file_path": self.file_path,
                "lineno": lineno,
            }
        )

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._add_node(node.name, "class", node)
        self._scope.append((node.name, "class"))
        self.generic_visit(node)
        self._scope.pop()

    def _visit_callable(self, node: ast.FunctionDef | ast.AsyncFunctionDef, is_async: bool) -> None:
        in_class = bool(self._scope and self._scope[-1][1] == "class")
        if in_class:
            kind = "async_method" if is_async else "method"
        else:
            kind = "async_function" if is_async else "function"
        self._add_node(node.name, kind, node)
        self._scope.append((node.name, "function"))
        self.generic_visit(node)
        self._scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_callable(node, is_async=False)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_callable(node, is_async=True)

    def visit_Import(self, node: ast.Import) -> None:
        source = self._current_symbol()
        for alias in node.names:
            self._add_edge(source, alias.name, "import", node.lineno)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        source = self._current_symbol()
        prefix = node.module or ""
        for alias in node.names:
            target = f"{prefix}.{alias.name}" if prefix else alias.name
            self._add_edge(source, target, "import", node.lineno)

    def visit_Call(self, node: ast.Call) -> None:
        callee = _resolve_dotted_name(node.func)
        if callee:
            self._add_edge(self._current_symbol(), callee, "call", node.lineno)
        self.generic_visit(node)


def _derive_module_name(file_path: str) -> str:
    posix = file_path.replace("\\", "/").lstrip("/")
    if posix.endswith(".py"):
        posix = posix[:-3]
    parts = [part for part in posix.split("/") if part and part != "__init__"]
    return ".".join(parts)


def extract_python_ast(
    source: str,
    file_path: str,
    project_id: str,
    module_name: str | None = None,
) -> dict[str, Any]:
    """Extract AST symbol definitions and import/call edges for one Python source file."""
    pid = _require_project_id(project_id)
    mod = module_name if module_name is not None else _derive_module_name(file_path)
    try:
        tree = ast.parse(source, filename=file_path)
    except SyntaxError as exc:
        logger.warning("Skipping unparseable file %s in project %s: %s", file_path, pid, exc.msg)
        return {"project_id": pid, "nodes": [], "edges": []}

    visitor = _AstGraphVisitor(project_id=pid, file_path=file_path, module_name=mod)
    visitor.visit(tree)
    return {
        "project_id": pid,
        "nodes": visitor.nodes,
        "edges": visitor.edges,
    }


def merge_project_graphs(project_id: str, graphs: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge per-file graphs while strictly dropping any item outside project_id."""
    pid = _require_project_id(project_id)
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    for graph in graphs:
        graph_pid = graph.get("project_id")
        if graph_pid is not None and graph_pid != pid:
            continue
        for node in graph.get("nodes", []):
            if isinstance(node, dict) and node.get("project_id") == pid:
                nodes.append(dict(node))
        for edge in graph.get("edges", []):
            if isinstance(edge, dict) and edge.get("project_id") == pid:
                edges.append(dict(edge))
    return {"project_id": pid, "nodes": nodes, "edges": edges}


def _iter_python_files(root: Path, max_files: int) -> list[Path]:
    collected: list[Path] = []
    for path in sorted(root.rglob("*.py")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.is_file():
            collected.append(path)
            if len(collected) >= max_files:
                break
    return collected


def index_project_directory(
    root_path: str | Path,
    project_id: str,
    max_files: int = 500,
) -> dict[str, Any]:
    """Index all Python files under root_path into a project-scoped AST graph."""
    pid = _require_project_id(project_id)
    root = Path(root_path)
    if not root.is_dir():
        return {"project_id": pid, "nodes": [], "edges": [], "files_indexed": 0}

    per_file: list[dict[str, Any]] = []
    files = _iter_python_files(root, max_files=max(1, max_files))
    for path in files:
        rel_path = path.relative_to(root).as_posix()
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            logger.debug("Unable to read %s in project %s: %s", rel_path, pid, exc.__class__.__name__)
            continue
        per_file.append(extract_python_ast(source, file_path=rel_path, project_id=pid))

    merged = merge_project_graphs(pid, per_file)
    merged["files_indexed"] = len(per_file)
    return merged


def _build_adjacency(
    edges: list[dict[str, Any]],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    outgoing: dict[str, list[dict[str, Any]]] = {}
    incoming: dict[str, list[dict[str, Any]]] = {}
    for edge in edges:
        src = str(edge.get("source", ""))
        dst = str(edge.get("target", ""))
        outgoing.setdefault(src, []).append(edge)
        incoming.setdefault(dst, []).append(edge)
    return outgoing, incoming


def _seed_symbols(nodes: list[dict[str, Any]], symbol: str) -> set[str]:
    exact = {str(n["symbol"]) for n in nodes if n.get("symbol") == symbol}
    if exact:
        return exact
    suffix = f".{symbol}"
    by_suffix = {str(n["symbol"]) for n in nodes if str(n.get("symbol", "")).endswith(suffix)}
    if by_suffix:
        return by_suffix
    by_name = {str(n["symbol"]) for n in nodes if n.get("name") == symbol}
    return by_name if by_name else {symbol}


def query_graph_neighbors(
    graph: dict[str, Any],
    project_id: str,
    symbol: str,
    depth: int = 1,
) -> dict[str, Any]:
    """Traverse call and import neighbors for symbol strictly within project_id."""
    pid = _require_project_id(project_id)
    clean_symbol = symbol.strip()
    hops = max(0, depth)

    if not clean_symbol or (graph.get("project_id") is not None and graph.get("project_id") != pid):
        return {
            "project_id": pid,
            "symbol": clean_symbol,
            "depth": hops,
            "matched_nodes": [],
            "neighbor_nodes": [],
            "edges": [],
        }

    scoped = merge_project_graphs(pid, [graph])
    nodes_by_symbol: dict[str, dict[str, Any]] = {}
    for node in scoped["nodes"]:
        nodes_by_symbol.setdefault(str(node["symbol"]), node)

    seeds = _seed_symbols(scoped["nodes"], clean_symbol)
    outgoing, incoming = _build_adjacency(scoped["edges"])

    visited: set[str] = set(seeds)
    queue: deque[tuple[str, int]] = deque((seed, 0) for seed in sorted(seeds))
    collected_edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str, int]] = set()

    while queue:
        current, dist = queue.popleft()
        if dist >= hops:
            continue
        for edge in outgoing.get(current, []) + incoming.get(current, []):
            key = (str(edge["source"]), str(edge["target"]), str(edge["kind"]), int(edge.get("lineno", 0)))
            if key not in seen_edges:
                seen_edges.add(key)
                collected_edges.append(edge)
            other = str(edge["target"]) if edge["source"] == current else str(edge["source"])
            if other not in visited:
                visited.add(other)
                queue.append((other, dist + 1))

    matched_nodes = [nodes_by_symbol[s] for s in sorted(seeds) if s in nodes_by_symbol]
    neighbor_nodes = [
        nodes_by_symbol[s] for s in sorted(visited - seeds) if s in nodes_by_symbol
    ]
    return {
        "project_id": pid,
        "symbol": clean_symbol,
        "depth": hops,
        "matched_nodes": matched_nodes,
        "neighbor_nodes": neighbor_nodes,
        "edges": collected_edges,
    }

"""Architecture and security boundary tests."""

from __future__ import annotations

import ast
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "supportmesh"
PROMPTS_DIR = SRC_ROOT / "prompts"


def _imported_write_symbols(py_file: Path) -> set[str]:
    """Return any symbols imported from ``supportmesh.tools.write_tools`` in ``py_file``."""
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "supportmesh.tools.write_tools":
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if "write_tools" in alias.name:
                    found.add(alias.name)
    return found


def test_write_tools_only_imported_by_executor_and_escalate() -> None:
    """Enforce ADR-1 / invariant #1: LLM agents never import write tools."""
    allowed_files = {
        (SRC_ROOT / "agents" / "executor.py").resolve(),
        (SRC_ROOT / "agents" / "escalate.py").resolve(),
        (SRC_ROOT / "baseline.py").resolve(),  # intentional single-agent comparison
    }

    for py_file in SRC_ROOT.rglob("*.py"):
        resolved = py_file.resolve()
        if resolved == (SRC_ROOT / "tools" / "write_tools.py").resolve():
            continue
        imported = _imported_write_symbols(py_file)
        if not imported:
            continue
        assert resolved in allowed_files, (
            f"Disallowed write_tools import {imported} in {py_file.relative_to(SRC_ROOT)}"
        )
        if resolved == (SRC_ROOT / "agents" / "escalate.py").resolve():
            assert imported == {"add_ticket_note"}, (
                f"escalate.py may only import add_ticket_note, found {imported}"
            )


def test_executor_has_no_llm_imports() -> None:
    """Enforce that executor.py contains zero LLM or LangChain model imports."""
    executor_path = SRC_ROOT / "agents" / "executor.py"
    tree = ast.parse(executor_path.read_text(encoding="utf-8"), filename=str(executor_path))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            assert "langchain" not in node.module, f"executor.py must not import {node.module}"
            assert node.module != "supportmesh.llm", "executor.py must not import supportmesh.llm"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                assert "langchain" not in alias.name


def test_prompts_mark_ticket_message_as_untrusted() -> None:
    """Every versioned prompt must reference <ticket_message> as untrusted data."""
    prompt_files = list(PROMPTS_DIR.glob("*.txt"))
    assert prompt_files, "Expected versioned prompt files in src/supportmesh/prompts/"
    for pfile in prompt_files:
        text = pfile.read_text(encoding="utf-8")
        assert "<ticket_message>" in text, f"{pfile.name} missing <ticket_message> delimiter"
        assert "UNTRUSTED DATA" in text, (
            f"{pfile.name} must mark <ticket_message> as UNTRUSTED DATA"
        )

#!/usr/bin/env python3
"""Sensor de qualidade para refatoracao de Option.get_help_extra."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET_FILE = "src/click/core.py"
TARGET_FN = "Option::get_help_extra"
MAX_CC = 15

SUPPRESSION_RE = re.compile(
    r"#\s*(?:(?:ruff|flake8):\s*)?noqa\b"
    r"|#\s*(?:type|pyright|mypy):\s*ignore\b"
    r"|#\s*(?:complexipy|pylint:\s*disable|pragma:\s*no\s+cover)\b"
    r"|\bNOSONAR\b",
    re.IGNORECASE,
)


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")


def check_protected_files() -> list[str]:
    proc = run(["git", "status", "--porcelain=v1", "-uall"])
    if proc.returncode != 0:
        return [f"Falha no git status: {proc.stderr.strip()}"]

    errors: list[str] = []
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        path = line[3:].strip().strip('"').split(" -> ")[-1].replace("\\", "/")
        if path != TARGET_FILE:
            errors.append(f"Arquivo protegido alterado/criado: `{path}` (esperado: apenas `{TARGET_FILE}`).")
    return errors


def check_suppressions() -> list[str]:
    errors: list[str] = []
    for diff_cmd in (
        ["git", "diff", "-U0", "HEAD", "--", TARGET_FILE],
        ["git", "diff", "--cached", "-U0", "--", TARGET_FILE],
    ):
        line_no = 0
        for line in run(diff_cmd).stdout.splitlines():
            if m := re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)", line):
                line_no = int(m.group(1))
            elif line.startswith("+") and not line.startswith("+++ "):
                if SUPPRESSION_RE.search(line[1:]):
                    msg = f"{TARGET_FILE}:{line_no} contem diretiva de silenciamento proibida: {line[1:].strip()}"
                    if msg not in errors:
                        errors.append(msg)
                line_no += 1
    return errors


def _complexipy_scores(file_path: Path) -> dict[str, tuple[int, int]]:
    """Retorna {funcao: (maior_complexidade, linha_inicio)}."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "cc.json"
        proc = run(["uvx", "complexipy", str(file_path), "--no-ignore", "--quiet", "--output-format", "json", "--output", str(out)])
        if not out.is_file():
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "complexipy nao gerou JSON")
        scores: dict[str, tuple[int, int]] = {}
        for item in json.loads(out.read_text(encoding="utf-8")):
            name, cc, line = str(item["function_name"]), int(item["complexity"]), int(item.get("line_start", 0))
            if name not in scores or cc >= scores[name][0]:
                scores[name] = (cc, line)
        return scores


def check_complexity() -> list[str]:
    try:
        current = _complexipy_scores(ROOT / TARGET_FILE)
        with tempfile.TemporaryDirectory() as tmp:
            base_file = Path(tmp) / "core_head.py"
            base_file.write_text(run(["git", "show", f"HEAD:{TARGET_FILE}"]).stdout, encoding="utf-8")
            baseline = _complexipy_scores(base_file)
    except Exception as exc:
        return [f"Falha ao executar complexipy: {exc}"]

    errors: list[str] = []
    if TARGET_FN not in current:
        errors.append(f"Alvo `{TARGET_FN}` nao encontrado em `{TARGET_FILE}`.")
    elif current[TARGET_FN][0] > MAX_CC:
        cc, line = current[TARGET_FN]
        errors.append(f"`{TARGET_FN}` ({TARGET_FILE}:{line}) tem complexidade cognitiva {cc} (esperado: <= {MAX_CC}).")

    for name, (cc, line) in sorted(current.items()):
        if name == TARGET_FN:
            continue
        if name not in baseline and cc > MAX_CC:
            errors.append(f"Nova funcao `{name}` ({TARGET_FILE}:{line}) tem complexidade {cc} (esperado: <= {MAX_CC}).")
        elif name in baseline and cc > baseline[name][0]:
            errors.append(f"Regressao em `{name}` ({TARGET_FILE}:{line}): {cc} > baseline {baseline[name][0]}.")
    return errors


def check_static_and_tests() -> list[str]:
    errors: list[str] = []
    for label, cmd in (
        ("ruff", ["uv", "run", "--no-sync", "ruff", "check", "src/click"]),
        ("mypy", ["uv", "run", "--no-sync", "mypy", TARGET_FILE]),
        ("pytest", ["uv", "run", "--no-sync", "pytest", "-q", "--tb=short"]),
    ):
        proc = run(cmd)
        if proc.returncode != 0:
            tail = "\n  ".join((proc.stdout + "\n" + proc.stderr).strip().splitlines()[-15:])
            errors.append(f"`{label}` falhou (exit {proc.returncode}):\n  {tail}")
    return errors


def main() -> int:
    checks = [
        ("Arquivos protegidos", check_protected_files),
        ("Sem silenciamento", check_suppressions),
        ("Complexidade cognitiva", check_complexity),
        ("Ruff, Mypy e Pytest", check_static_and_tests),
    ]
    failed = False
    for name, fn in checks:
        errs = fn()
        print(f"[{'FAIL' if errs else 'PASS'}] {name}")
        for err in errs:
            print(f"  - {err}")
        failed = failed or bool(errs)

    print(f"\nRESULTADO: {'REPROVADO' if failed else 'APROVADO'}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
#!/usr/bin/env python3
"""Mede o acoplamento de `app/helpdesk/` segundo a régua do requisito 3.

Uso:
    python3 metrics/measure.py <pasta-helpdesk> <nome> [--output-dir DIR]

Para cada componente (cada módulo `.py` da pasta, incluindo subpastas, exceto
os `__init__.py`), identificado pelo caminho com pontos (ex.: `adapters.gateway`),
o script calcula:

  Ca  quantos componentes importam este;
  Ce  quantos componentes este importa;
  I   instabilidade = Ce / (Ce + Ca), ou 0 quando os dois são zero;
  A   abstração = classes abstratas (herdam `typing.Protocol` ou `abc.ABC`)
      dividido pelo total de classes do módulo, ou 0 sem classes;
  D   distância da Main Sequence = |A + I - 1|.

I, A e D são arredondados a 2 casas. O script grava:

  <output-dir>/<nome>.csv   cabeçalho exato `component,ca,ce,i,a,d`
  <output-dir>/<nome>.svg   gráfico A × I com a Main Sequence traçada

A régua é fixa para que as medições de todas as versões sejam comparáveis:
uma dependência é um import (relativo ou absoluto) que resolve para outro
componente; bibliotecas externas e da biblioteca padrão nunca casam com um
componente, então não contam.
"""

from __future__ import annotations

import argparse
import ast
import csv
import sys
from pathlib import Path

# Módulos cuja herança marca uma classe como abstrata (base da régua).
ABSTRACT_BASES = {"abc": {"ABC"}, "typing": {"Protocol"}}

# ---------------------------------------------------------------- parsing


def find_components(root: Path) -> dict[str, Path]:
    """Mapeia o caminho com pontos de cada componente para o seu arquivo."""
    components: dict[str, Path] = {}
    for file in sorted(root.rglob("*.py")):
        if file.name == "__init__.py":
            continue
        components[".".join(file.relative_to(root).with_suffix("").parts)] = file
    return components


def _from_candidates(level: int, module: str | None, name: str, current: list[str]):
    """Candidatos (mais específico primeiro) para um `from ... import name`.

    `current` é o caminho com pontos do módulo que faz o import, em segmentos.
    """
    if level > 0:  # import relativo: os pontos sobem na árvore de pacotes
        base = current[: -level] if level <= len(current) else []
        if module:
            base = base + module.split(".")
        if base:
            yield base + [name]  # `name` pode ser sub-módulo do pacote base
            yield base
        else:
            yield [name]
    else:  # import absoluto
        if module:
            yield module.split(".") + [name]
            yield module.split(".")
        else:
            yield [name]


def iter_import_candidates(tree: ast.AST, current: list[str]):
    """Gera, por alias importado, a lista ordenada de caminhos candidatos."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield [alias.name.split(".")]
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                yield list(_from_candidates(node.level, node.module, alias.name, current))


def _strip_root(segs: list[str], root_name: str) -> list[str]:
    """Remove o prefixo do pacote raiz de um import absoluto.

    A pasta medida é o pacote `helpdesk`; imports como `helpdesk.config`
    (ou `app.helpdesk.config`) casam com o componente `config`.
    """
    if segs and segs[0] == root_name:
        return segs[1:]
    if len(segs) >= 2 and segs[0] == "app" and segs[1] == root_name:
        return segs[2:]
    return segs


def resolve_dependency(
    candidates: list[list[str]],
    components: dict[str, Path],
    root_name: str,
    current_name: str,
) -> str | None:
    """Devolve o componente (se houver) que o import alcança, primeiro match."""
    for cand in candidates:
        segs = _strip_root(cand, root_name)
        if not segs:
            continue
        key = ".".join(segs)
        if key in components and key != current_name:
            return key
    return None


def _collect_abstract_aliases(tree: ast.AST) -> set[tuple[str | None, str]]:
    """Nomes locais que significam `abc.ABC` ou `typing.Protocol` no módulo."""
    aliases: set[tuple[str | None, str]] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name in ABSTRACT_BASES:
                    local_mod = a.asname or a.name
                    for cls in ABSTRACT_BASES[a.name]:
                        aliases.add((local_mod, cls))
        elif isinstance(node, ast.ImportFrom):
            if node.module in ABSTRACT_BASES:
                for a in node.names:
                    if a.name in ABSTRACT_BASES[node.module]:
                        aliases.add((None, a.asname or a.name))
    return aliases


def _base_key(base: ast.expr) -> tuple[str | None, str] | None:
    if isinstance(base, ast.Name):
        return (None, base.id)
    if isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name):
        return (base.value.id, base.attr)
    return None


def abstractness(file: Path) -> float:
    """Proporção de classes abstratas (herdam Protocol/ABC) sobre o total."""
    try:
        tree = ast.parse(file.read_text(encoding="utf-8"))
    except SyntaxError:
        return 0.0
    aliases = _collect_abstract_aliases(tree)
    total = 0
    abstract = 0
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            total += 1
            if any(_base_key(b) in aliases for b in node.bases):
                abstract += 1
    return abstract / total if total else 0.0


# ---------------------------------------------------------------- métrica


def measure(root: Path, root_name: str) -> list[tuple[str, int, int, float, float, float]]:
    components = find_components(root)

    imports_of: dict[str, set[str]] = {name: set() for name in components}
    for name, file in components.items():
        try:
            tree = ast.parse(file.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        deps = imports_of[name]
        current = name.split(".")
        for candidates in iter_import_candidates(tree, current):
            dep = resolve_dependency(candidates, components, root_name, name)
            if dep:
                deps.add(dep)

    ca = {name: 0 for name in components}
    for deps in imports_of.values():
        for dep in deps:
            ca[dep] += 1

    rows: list[tuple[str, int, int, float, float, float]] = []
    for name in sorted(components):
        ce = len(imports_of[name])
        c_a = ca[name]
        i = ce / (ce + c_a) if (ce + c_a) else 0.0
        a = abstractness(components[name])
        d = abs(a + i - 1.0)
        rows.append((name, c_a, ce, i, a, d))
    return rows


# ---------------------------------------------------------------- saída


def write_csv(rows, out_path: Path) -> None:
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["component", "ca", "ce", "i", "a", "d"])
        for name, c_a, ce, i, a, d in rows:
            writer.writerow([name, c_a, ce, f"{i:.2f}", f"{a:.2f}", f"{d:.2f}"])


def write_chart(rows, out_path: Path, title: str) -> None:
    out_path.write_text(_render_svg(rows, title), encoding="utf-8")


def _render_svg(rows, title: str) -> str:
    left, top, right, bottom = 70.0, 60.0, 40.0, 70.0
    plot = 560.0
    width = left + plot + right
    height = top + plot + bottom

    def x(i: float) -> float:
        return left + i * plot

    def y(a: float) -> float:
        return top + (1.0 - a) * plot

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}" '
        f'viewBox="0 0 {width:.0f} {height:.0f}" font-family="Helvetica, Arial, sans-serif">',
        f'<rect x="0" y="0" width="{width:.0f}" height="{height:.0f}" fill="#ffffff"/>',
        # zonas de dor (A<0,5, I<0,5) e de inutilidade (A>0,5, I>0,5)
        f'<rect x="{left:.1f}" y="{y(0.5):.1f}" width="{plot/2:.1f}" height="{plot/2:.1f}" fill="#fde2e2"/>',
        f'<rect x="{x(0.5):.1f}" y="{top:.1f}" width="{plot/2:.1f}" height="{plot/2:.1f}" fill="#e8f0fe"/>',
        f'<text x="{left + plot/4:.1f}" y="{y(0.25):.1f}" text-anchor="middle" font-size="12" fill="#b30000">zona de dor</text>',
        f'<text x="{x(0.75):.1f}" y="{y(0.75):.1f}" text-anchor="middle" font-size="12" fill="#1a56db">zona de inutilidade</text>',
    ]

    # eixos
    parts.append(f'<line x1="{left:.1f}" y1="{top:.1f}" x2="{left:.1f}" y2="{top + plot:.1f}" stroke="#333" stroke-width="1.5"/>')
    parts.append(f'<line x1="{left:.1f}" y1="{top + plot:.1f}" x2="{left + plot:.1f}" y2="{top + plot:.1f}" stroke="#333" stroke-width="1.5"/>')
    for t in (0.0, 0.5, 1.0):
        parts.append(f'<line x1="{x(t):.1f}" y1="{top + plot:.1f}" x2="{x(t):.1f}" y2="{top + plot + 6:.1f}" stroke="#333"/>')
        parts.append(f'<text x="{x(t):.1f}" y="{top + plot + 22:.1f}" text-anchor="middle" font-size="13" fill="#333">{t:g}</text>')
        parts.append(f'<line x1="{left - 6:.1f}" y1="{y(t):.1f}" x2="{left:.1f}" y2="{y(t):.1f}" stroke="#333"/>')
        parts.append(f'<text x="{left - 10:.1f}" y="{y(t) + 4:.1f}" text-anchor="end" font-size="13" fill="#333">{t:g}</text>')

    # Main Sequence: D = 0  <=>  A + I = 1  (de (I=0,A=1) até (I=1,A=0))
    parts.append(
        f'<line x1="{x(0.0):.1f}" y1="{y(1.0):.1f}" x2="{x(1.0):.1f}" y2="{y(0.0):.1f}" '
        f'stroke="#d9480f" stroke-width="2.5" stroke-dasharray="7,5"/>'
    )
    parts.append(
        f'<text x="{x(0.86):.1f}" y="{y(0.86):.1f}" font-size="12" fill="#d9480f" '
        f'transform="rotate(-45 {x(0.86):.1f} {y(0.86):.1f})">Main Sequence (D = 0)</text>'
    )

    # título e rótulos dos eixos
    parts.append(f'<text x="{width/2:.1f}" y="28" text-anchor="middle" font-size="17" font-weight="bold" fill="#111">{title}</text>')
    parts.append(f'<text x="{width/2:.1f}" y="{height - 22:.1f}" text-anchor="middle" font-size="14" fill="#111">I (instabilidade) →</text>')
    parts.append(
        f'<text x="18" y="{height/2:.1f}" text-anchor="middle" font-size="14" fill="#111" '
        f'transform="rotate(-90 18 {height/2:.1f})">A (abstração) →</text>'
    )

    # pontos (com desvio vertical determinístico para rótulos sobrepostos)
    from collections import defaultdict

    seen: dict[tuple[float, float], int] = defaultdict(int)
    for name, c_a, ce, i, a, d in rows:
        px, py = x(i), y(a)
        key = (round(i, 2), round(a, 2))
        n = seen[key]
        seen[key] += 1
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="6" fill="#1a56db" stroke="#0b2e6f" stroke-width="1"/>')
        ly = py - 12 - n * 14
        parts.append(f'<text x="{px + 9:.1f}" y="{ly:.1f}" font-size="12" fill="#111">{name}</text>')

    parts.append("</svg>")
    return "\n".join(parts)


def print_summary(rows) -> None:
    print(f"{'component':<16}{'ca':>4}{'ce':>4}{'i':>7}{'a':>7}{'d':>7}")
    for name, c_a, ce, i, a, d in rows:
        print(f"{name:<16}{c_a:>4}{ce:>4}{i:>7.2f}{a:>7.2f}{d:>7.2f}")


# ---------------------------------------------------------------- cli


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Mede o acoplamento de app/helpdesk/ (requisito 3).")
    parser.add_argument("path", type=Path, help="Caminho da pasta a medir (ex.: app/helpdesk).")
    parser.add_argument("name", help="Nome do resultado (ex.: v1-coupled). Vira <name>.csv e <name>.svg.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parent / "results",
        help="Diretório de saída (padrão: metrics/results/).",
    )
    parser.add_argument(
        "--package",
        default=None,
        help="Nome do pacote raiz para resolver imports absolutos (padrão: nome da pasta medida).",
    )
    args = parser.parse_args(argv)

    root = args.path
    if not root.is_dir():
        print(f"erro: '{root}' não é uma pasta.", file=sys.stderr)
        return 2

    root_name = args.package or root.name
    rows = measure(root, root_name)

    out_dir = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"{args.name}.csv"
    svg_path = out_dir / f"{args.name}.svg"

    write_csv(rows, csv_path)
    write_chart(rows, svg_path, args.name)

    print_summary(rows)
    print(f"\nCSV:  {csv_path}")
    print(f"SVG:  {svg_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

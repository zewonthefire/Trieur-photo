"""English interface: every French text shown to the user has a translation."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from trieur import i18n
from trieur.i18n_en import EN

SRC = Path(__file__).resolve().parents[1] / "src" / "trieur"
FRENCH = re.compile(r"[éèêàùçôîûÉÀÈ]|\b(le|la|les|des|du|un|une|fichiers?|dossiers?|aucune?|est|"
                    r"pas|et|ou|en|de|sur|par|pour|avec|sans)\b", re.I)
NOT_UI = {"Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet", "Août", "Septembre",
          "Octobre", "Novembre", "Décembre", "en", "fr", "Français", "English",
          # status codes, file names, test-only and already bilingual texts
          "done", "skipped", "dossiers-vides-{}.txt", "-modifié",
          "Fault injection is only available in test mode",
          "Langue de l'interface / Interface language",
          "La langue sera appliquée au prochain démarrage. Redémarrer maintenant ?"}
SKIP_FILES = {"i18n_en.py", "i18n_en_gphotos.py",
              # Google's own interface labels, matched or parsed on the page, never shown
              "selectors.py", "gridlabel.py", "i18n.py", "selftest.py", "cli.py", "__main__.py"}


def _template(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    return None


def _ui_strings() -> Iterator[tuple[str, str]]:
    for path in sorted(SRC.rglob("*.py")):
        if path.name in SKIP_FILES:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        skip: set[int] = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Module | ast.FunctionDef | ast.ClassDef) and n.body and \
                    isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant):
                skip.add(id(n.body[0].value))  # docstrings
            if isinstance(n, ast.JoinedStr):
                skip.update(id(v) for v in n.values)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and \
                    n.func.attr in ("debug", "info", "warning", "error", "exception") and \
                    getattr(n.func.value, "id", "") in ("log", "logger", "logging"):
                skip.update(id(a) for a in ast.walk(n))  # technical log lines
        for n in ast.walk(tree):
            if id(n) in skip:
                continue
            s = _template(n)
            if not s or s in NOT_UI or s.startswith("\nbody{") or not FRENCH.search(s):
                continue
            if re.search(r"SELECT|INSERT|UPDATE |WHERE|CREATE |\(\?P|TRIEUR_", s):
                continue
            yield f"{path.relative_to(SRC)}:{getattr(n, 'lineno', 0)}", s


def _tr_calls() -> Iterator[tuple[str, str]]:
    """Every constant passed to tr(), _t() or i18n.tr()."""
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and n.args and (
                    getattr(n.func, "id", "") in ("tr", "_t")
                    or getattr(n.func, "attr", "") == "tr"):
                s = _template(n.args[0])
                if s and not isinstance(n.args[0], ast.JoinedStr):
                    yield f"{path.relative_to(SRC)}:{n.lineno}", s


MESSAGE_CALLS = {"_fail", "_skip", "PhaseEvent", "LogEvent", "ItemEvent", "append"}


def _engine_messages() -> Iterator[tuple[str, str]]:
    """Messages the engine shows: raised errors, item failures, warnings, phase titles."""
    for path in sorted((SRC / "core").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            nodes: list[ast.AST] = []
            if isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call):
                nodes = list(n.exc.args)
            elif isinstance(n, ast.Call) and (getattr(n.func, "id", "") in MESSAGE_CALLS
                                              or getattr(n.func, "attr", "") in MESSAGE_CALLS):
                if getattr(n.func, "attr", "") == "append" and getattr(
                        n.func.value, "id", getattr(n.func.value, "attr", "")) not in (
                        "warnings", "messages", "errors"):
                    continue
                nodes = list(n.args[1:] if getattr(n.func, "id", "") in (
                    "PhaseEvent", "LogEvent") else n.args)
            elif isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(
                    n.targets[0], ast.Name) and re.match(r"(WARN|REASON)_", n.targets[0].id):
                nodes = [n.value]
            for a in nodes:
                s = _template(a)
                if s and re.search(r"[a-zA-Z]{3}", s) and s not in NOT_UI \
                        and not s.startswith("TRIEUR_"):
                    yield f"{path.relative_to(SRC)}:{n.lineno}", s


def test_every_interface_text_has_an_english_translation() -> None:
    missing = sorted({(where, s) for where, s in [*_ui_strings(), *_tr_calls(),
                                                  *_engine_messages()]
                      if s not in EN}, key=lambda t: t[0])
    assert not missing, "\n".join(f"{w}: {s!r}" for w, s in missing)


def test_translations_keep_placeholders_and_spacing() -> None:
    for fr, en in EN.items():
        assert fr.count("{}") == en.count("{}"), fr
        assert fr.startswith(" ") == en.startswith(" "), fr
        assert fr.endswith(" ") == en.endswith(" "), fr
        assert en.strip(), fr


@pytest.fixture
def english() -> Iterator[None]:
    i18n.set_language("en")
    yield
    i18n.set_language("fr")


def test_french_is_identity() -> None:
    assert i18n.language() == "fr"
    assert i18n.tr("Copier") == "Copier"


def test_templates_and_nested_messages(english: None) -> None:
    assert i18n.tr("Copier") == "Copy"
    assert i18n.tr("Erreur système : Access denied") == "System error: Access denied"
    assert i18n.tr("Copie vérifiée en place, source conservée : la source a été modifiée "
                   "depuis la copie") == ("Verified copy in place, source kept: the source "
                                          "was modified since the copy")
    assert i18n.tr("Incohérent; Heure inconnue") == "Inconsistent; Unknown time"
    assert i18n.tr("texte inconnu {x}") == "texte inconnu {x}"  # unknown text is kept
    assert i18n.tr("Le dossier source n'existe pas ou n'est pas accessible : C:\\a{}b") == \
        "The source folder does not exist or is not accessible: C:\\a{}b"


def test_unknown_language_falls_back_to_french() -> None:
    i18n.set_language("de")
    assert i18n.language() == "fr"

"""Bypasses conhecidos da guarda AST — devem ser recusados após o endurecimento."""

from __future__ import annotations

import pytest

from src.security.ast_guard import validate_code_ast

BYPASS_CASES = (
    ("uuid.os.execv", "import uuid\nuuid.os.execv('/bin/true', ['true'])\n"),
    ("dataclasses.sys.modules['os']", "import dataclasses\ndataclasses.sys.modules['os']\n"),
    ("from uuid import os as u", "from uuid import os as u\n"),
    ("g.gi_frame.f_back", "g = (x for x in [1])\ng.gi_frame.f_back\n"),
    ("format_class", "'{0.__class__}'.format(1)\n"),
)


@pytest.mark.parametrize(("label", "code"), BYPASS_CASES)
def test_bypass_conhecido_e_bloqueado(label: str, code: str) -> None:
    ok, errors = validate_code_ast(code)
    assert ok is False, f"bypass ainda aberto: {label}"
    assert errors


def test_json_loads_e_load_permitidos() -> None:
    ok_loads, err_loads = validate_code_ast('import json\njson.loads("{}")\n')
    assert ok_loads is True, err_loads
    ok_load, err_load = validate_code_ast("import json\njson.load\n")
    assert ok_load is True, err_load


def test_pickle_loads_continua_bloqueado() -> None:
    ok, errors = validate_code_ast("import pickle\npickle.loads(b'')\n")
    assert ok is False
    assert errors


def test_importfrom_estrela_e_privado_bloqueados() -> None:
    ok_star, _ = validate_code_ast("from math import *\n")
    assert ok_star is False
    ok_priv, _ = validate_code_ast("from math import _secret\n")
    assert ok_priv is False

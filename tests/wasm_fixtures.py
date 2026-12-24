"""Módulos Wasm mínimos gerados à mão (sem PDK) para o runtime Extism."""

from __future__ import annotations


def _leb(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _section(section_id: int, payload: bytes) -> bytes:
    return bytes([section_id]) + _leb(len(payload)) + payload


def _module(body: bytes) -> bytes:
    types = _section(1, _leb(1) + bytes([0x60, 0x00, 0x00]))
    funcs = _section(3, _leb(1) + _leb(0))
    name = b"run"
    exports = _section(7, _leb(1) + _leb(len(name)) + name + bytes([0x00]) + _leb(0))
    code = _section(10, _leb(1) + _leb(len(body)) + body)
    return b"\x00asm\x01\x00\x00\x00" + types + funcs + exports + code


# Função `run` vazia: retorna imediatamente.
MINIMAL_WASM = _module(bytes([0x00, 0x0B]))

# Loop infinito: timeout_ms do Extism / wall-clock do pai devem matar o worker.
LOOP_WASM = _module(bytes([0x00, 0x03, 0x40, 0x0C, 0x00, 0x0B, 0x0B]))

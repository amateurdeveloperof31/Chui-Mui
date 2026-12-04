"""What may be written into a document cell, and how the model's JSON is read.

Spreadsheet formulas can reach out of the file (links, commands), so only
plain arithmetic and a short list of safe functions are written as formulas;
anything else that merely starts with = + - @ is written as plain text.
"""

from __future__ import annotations

import json
import re

from app.agent.tools import ToolError

MAX_CELLS = 300
MAX_ROWS = 200
MAX_COLS = 30
MAX_TEXT = 2000

SAFE_FUNCTIONS = {"SUM", "AVERAGE", "MIN", "MAX", "COUNT", "ROUND", "IF", "ABS"}
_FORMULA = re.compile(r"^=[A-Za-z0-9_\s:+\-*/().,$%<>=]*$")
_CELL = re.compile(r"^[A-Za-z]{1,3}[1-9][0-9]{0,6}$")
_FUNC = re.compile(r"([A-Za-z_][A-Za-z0-9_.]*)\s*\(")


def parse_json(text: str, what: str):
    try:
        return json.loads(text)
    except (TypeError, ValueError) as error:
        raise ToolError(f"{what} must be valid JSON ({error}).") from error


def is_safe_formula(text: str) -> bool:
    if not _FORMULA.match(text):
        return False
    return all(name.upper() in SAFE_FUNCTIONS for name in _FUNC.findall(text))


def clean_value(value):
    """Return (value, is_formula). Raises ToolError for things that can't be written."""
    if value is None or isinstance(value, (bool, int, float)):
        return value, False
    if not isinstance(value, str):
        raise ToolError("Cell values must be text, numbers, true/false or null.")
    if len(value) > MAX_TEXT:
        raise ToolError(f"A cell value is longer than {MAX_TEXT} characters.")
    if value.startswith("="):
        return (value, True) if is_safe_formula(value) else (value, False)
    return value, False


def check_cell(ref: str) -> str:
    ref = str(ref).strip().upper()
    if not _CELL.match(ref):
        raise ToolError(f"'{ref}' is not a cell like B4.")
    return ref


def read_cells(text: str) -> dict:
    data = parse_json(text, "cells")
    if not isinstance(data, dict) or not data:
        raise ToolError('cells must be a JSON object like {"B4": "Acme Ltd", "B5": "2026-11-22"}.')
    if len(data) > MAX_CELLS:
        raise ToolError(f"At most {MAX_CELLS} cells at a time.")
    return {check_cell(k): clean_value(v) for k, v in data.items()}


def read_rows(text: str) -> list[list]:
    data = parse_json(text, "rows")
    if not isinstance(data, list) or not data or not all(isinstance(r, list) for r in data):
        raise ToolError('rows must be a JSON list of lists like [["Widget", 2, 10.5], ["Gadget", 1, 4]].')
    if len(data) > MAX_ROWS or any(len(r) > MAX_COLS for r in data):
        raise ToolError(f"At most {MAX_ROWS} rows of {MAX_COLS} columns.")
    return [[clean_value(v) for v in row] for row in data]


def read_text_map(text: str) -> dict[str, str]:
    data = parse_json(text, "values")
    if not isinstance(data, dict) or not data:
        raise ToolError('values must be a JSON object like {"client": "Acme Ltd", "date": "22 Nov 2026"}.')
    if len(data) > MAX_CELLS:
        raise ToolError(f"At most {MAX_CELLS} values at a time.")
    out = {}
    for key, value in data.items():
        if not re.fullmatch(r"[A-Za-z0-9_.\- ]{1,60}", str(key)):
            raise ToolError(f"'{key}' is not a usable placeholder name.")
        if isinstance(value, (dict, list)) or value is None:
            raise ToolError("Placeholder values must be text or numbers.")
        text_value = str(value)
        if len(text_value) > MAX_TEXT:
            raise ToolError(f"A value is longer than {MAX_TEXT} characters.")
        out[str(key).strip()] = text_value
    return out

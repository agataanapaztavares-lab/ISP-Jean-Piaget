"""Utilidades de exportação segura (neutralização de fórmulas em CSV/XLSX)."""
from __future__ import annotations

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value):
    """Prefixa células que poderiam ser interpretadas como fórmulas por folhas de cálculo."""
    if value is None:
        return ""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value

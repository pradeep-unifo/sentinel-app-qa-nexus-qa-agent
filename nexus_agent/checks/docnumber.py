"""Standardisation of MAWB / HAWB / MBL / HBL numbers (requirement of 23/12/2026).

MAWB: exactly 11 digits (after dropping spaces and any text between the digits) -> 'NNN-NNNNNNNN'; anything else stays as extracted.
HAWB / MBL / HBL: keep meaningful spaces, remove only the unwanted ones:
  * surrounding quotes / brackets, * a document label before the number (FBL, HBL, HAWB, MBL ...),
  * leading / trailing / repeated / invisible whitespace, * spaces before and after a separator (- /).
`expected()` turns what the document prints into what Nexus (and CargoWise) must store; `verdict()` compares that with the stored value.
This check runs FIRST in the field checks: a wrong format makes every later comparison of the number meaningless.
"""
from __future__ import annotations

import re

_INVISIBLE = re.compile(r"[​‌‍⁠﻿ \t\r\n]+")
_LABELS = re.compile(r"^(?:(?:ocean|master|house|sea|air)\s+)?(?:hawb|mawb|hbl|mbl|fbl|awb|b/?l|bol|bill\s+of\s+lading|waybill|no\.?|number|#)\s*(?:no\.?|number|#)?\s*[:.\-]?\s+", re.I)
_WRAP = {'"': '"', "'": "'", "(": ")", "[": "]", "{": "}", "“": "”", "‘": "’", "<": ">"}
_SEP = re.compile(r"\s*([-/])\s*")


def _clean_ws(s: str) -> str:
    return re.sub(r" {2,}", " ", _INVISIBLE.sub(" ", s or "")).strip()


def _unwrap(s: str) -> str:
    s = s.strip()
    while len(s) >= 2 and s[0] in _WRAP and s[-1] == _WRAP[s[0]]:
        s = s[1:-1].strip()
    return s


def expected(raw: str, kind: str) -> str:
    """kind: 'mawb' or anything else (hawb / mbl / hbl)."""
    s = _clean_ws(raw)
    s = _unwrap(s)
    if kind.lower() == "mawb":
        digits = re.sub(r"\D", "", s)
        return f"{digits[:3]}-{digits[3:]}" if len(digits) == 11 else s
    for _ in range(2):                              # a label can sit inside the quotes / brackets
        s = _unwrap(_LABELS.sub("", s))
    s = _SEP.sub(r"\1", s)
    return _clean_ws(s)


def verdict(raw: str, stored: str, kind: str) -> tuple[str, str]:
    """('PASS' | 'FAIL', expected). The stored value must equal the standardised one exactly (case kept)."""
    exp = expected(raw, kind)
    return ("PASS" if (stored or "") == exp else "FAIL", exp)


def is_standard(stored: str, kind: str) -> bool:
    """Source-free check: the stored value is already in standard form (standardising it changes nothing)."""
    return (stored or "") == expected(stored or "", kind)

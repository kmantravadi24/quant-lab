"""Check that every number in a written answer is one Quant Lab computed or the person typed.

This catches invented numbers. It cannot catch a wrong explanation of a right number.
"""

from __future__ import annotations

import re

_SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6}
_NUMBER = re.compile(
    r"(?<![\w.])-?\$?(?P<digits>\d{1,3}(?:,\d{3})+|\d+)(?P<decimals>\.\d+)?"
    r"(?:\s?(?P<unit>%|(?:percent|per cent|thousand|million|[kKmM])\b))?(?!\w)(?!\.\d)"
)
_SPLIT = re.compile(r"(?<![\w./])(\d{1,3})/(\d{1,3})(?![\w/])")  # a 60/40 mix
_DATE = re.compile(r"(?<!\d)(\d{4})-\d{2}-\d{2}(?!\d)")
_WORDS = (
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety "
    "hundred thousand million"
).replace(" ", "|")
_SPELLED = re.compile(
    rf"\b(?:(?:{_WORDS})[\s-]+)+(?:percent|per cent|dollars|hundred|thousand|million)\b", re.I
)
_IDENTIFIERS = ("hash", "fingerprint", "commit")  # not quantities, whatever digits they hold


def _parse(match: re.Match) -> tuple[float, float, bool]:
    """(value, allowed difference, is a percentage) at the precision the number was written."""
    digits, decimals = match["digits"].replace(",", ""), match["decimals"] or ""
    unit = (match["unit"] or "").lower()
    if unit in ("%", "percent", "per cent"):
        return float(digits + decimals), 0.5 * 10 ** -max(len(decimals) - 1, 0), True
    scale = _SCALE.get(unit, 1.0)
    value = float(digits + decimals) * scale
    if decimals:
        return value, 0.5 * 10 ** -(len(decimals) - 1) * scale, False
    place = 10 ** (len(digits) - len(digits.rstrip("0"))) * scale
    # $75,000 may stand for 74,737, but no rounding may move a value by more than 1%.
    return value, max(min(0.5 * scale, 0.05 * value), min(0.5 * place, 0.01 * value)), False


def _known(evidence) -> set[float]:
    """Every quantity in the evidence, without signs. A written 15% is stored as 0.15."""
    if isinstance(evidence, dict):
        known: set[float] = set()
        for key, value in evidence.items():
            if str(key).endswith(_IDENTIFIERS):
                continue
            known |= _known(value)
            if not str(key).isdigit():  # year-by-year tables would admit every small integer
                known |= _known(str(key))
        return known
    if isinstance(evidence, (list, tuple)):
        return set().union(*map(_known, evidence))
    if isinstance(evidence, str):
        years = _DATE.sub(r"\1", evidence)  # the day and month are not quantities
        parsed = (_parse(m) for m in _NUMBER.finditer(years))
        known = {value / 100 if percent else value for value, _, percent in parsed}
        for a, b in _SPLIT.findall(evidence):
            known |= {int(a) / 100, int(b) / 100}
        return known
    if isinstance(evidence, bool) or not isinstance(evidence, (int, float)):
        return set()
    return {abs(float(evidence))}


def unverified(text: str, evidence: list) -> list[str]:
    """The numbers in ``text``, as written, that nothing in ``evidence`` supports.

    ``evidence`` is tool results, their inputs and the person's own words. Numbers written as
    words are always reported when they state an amount, because they cannot be checked.
    """
    known = _known(evidence)
    dates = set(m[0] for m in _DATE.finditer(str(evidence)))
    found = [(m.start(), m[0]) for m in _DATE.finditer(text) if m[0] not in dates]
    text = _DATE.sub(lambda m: "_" * len(m[0]), text)
    mixes = [m.span() for m in _SPLIT.finditer(text) if int(m[1]) + int(m[2]) == 100]
    found += [(m.start(), m[0]) for m in _SPELLED.finditer(text)]
    for match in _NUMBER.finditer(text):
        value, slack, percent = _parse(match)
        percent = percent or any(a <= match.start() < b for a, b in mixes)
        slack += 1e-9 * max(value, 1.0)
        if not any(abs(value - (100 * k if percent else k)) <= slack for k in known):
            found.append((match.start(), match[0]))
    return list(dict.fromkeys(written for _, written in sorted(found)))

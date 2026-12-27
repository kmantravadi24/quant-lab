"""Check that every number in a written answer is one Quant Lab computed or the person typed.

A stated chance is held to a stricter rule: it must match a chance, not merely some percentage
such as a 60% weight. This catches invented numbers. It cannot catch a right number described
wrongly.
"""

from __future__ import annotations

import re
import unicodedata

_SCALE = {
    **dict.fromkeys(["k", "thousand"], 1e3),
    **dict.fromkeys(["m", "mn", "million"], 1e6),
    **dict.fromkeys(["b", "bn", "billion"], 1e9),
    **dict.fromkeys(["tn", "trillion"], 1e12),
}
_PERCENT = ("%", "percent", "per cent", "pct")
_NUMBER = re.compile(
    r"(?<![\w.])-?\$?(?P<digits>\d{1,3}(?:,\d{3})+|\d+)(?P<decimals>\.\d+)?"
    r"(?:\s?(?P<unit>%|(?:percent|per cent|pct|thousand|million|billion|trillion|bn|mn|tn|[kmb])"
    r"\b))?"
    r"(?!\w)(?!\.\d)",
    re.I,
)
_SPLIT = re.compile(r"(?<![\w./])(\d{1,3})/(\d{1,3})(?![\w/])")  # a 60/40 mix
_RANGE = re.compile(  # 13.1-16.2%
    r"(?<![\w.])(\d{1,3}(?:\.\d{1,4})?)\s?(?:-|–|—|to)\s?\d{1,3}(?:\.\d{1,4})?\s?%"
)
_DATE = re.compile(r"(?<!\d)(\d{4})-\d{2}-\d{2}(?!\d)")

_WORD = (
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety "
    "hundred thousand million billion"
)
_WORD = f"(?:{_WORD.replace(' ', '|')})"
_BIG = r"(?:hundred|thousand|million|billion|trillion)"
# Amounts that cannot be compared with a result, so they are always reported. Repeats are
# bounded so a rambling reply cannot make this slow.
_PHRASE = re.compile(
    rf"\b(?:{_WORD}[\s-]+){{1,12}}(?:percent|per cent|dollars|times|fold|{_BIG})\b"
    rf"|\b(?:half\s+)?an?\s+{_BIG}\b"
    rf"|(?<![\w.,$%])(?:\d{{1,2}}|{_WORD})\s+(?:in|out\s+of)\s+(?:every\s+)?(?:\d{{1,3}}|{_WORD})\b"
    r"(?!\s*(?:%|year|month))"
    r"|\bhalf\s+(?:of\s+)?the\s+time\b"
    r"|\b(?:a|one|two|three|four)[\s-]+(?:third|quarter|fifth|tenth)s?\s+"
    r"(?:chance|of\s+(?:the\s+|all\s+)?(?:time|cases|paths|simulations))\b"
    r"|\bfifty[\s-]+fifty\b"
    r"|(?<![\w.,])\d{1,6}(?:\.\d{1,4})?\s?(?:x|times|fold)\b",
    re.I,
)
_MULTIPLE = re.compile(r"\b(?:doubl|tripl|quadrupl)\w*|\btwice\b", re.I)

# Numbers that are part of how a statement is phrased, not a claimed figure.
_WORDING = re.compile(
    r"^\s*\d{1,2}[.)]\s"  # a numbered list
    r"|\b(?:worst|best|bottom|top|lowest|highest|weakest|strongest)\s+5%"
    r"|\b95%\s+(?:confidence\s+|sampling\s+)?(?:interval|range)\b",
    re.I | re.M,
)
_YEAR_N = re.compile(r"\byear\s+(\d{1,2})\b", re.I)

_CHANCE_AFTER = re.compile(
    r"\s+(?:(?:higher|lower|greater|better|smaller|overall|estimated|simulated)\s+)?"
    r"(?:chance|probab|likel|odds|risk|certain|sure\b|confiden|guarant)"
    r"|\s+of\s+(?:the\s+|all\s+|simulated\s+)*"
    r"(?:time|simulat|paths|cases|scenarios|outcomes|runs|futures|markets)",
    re.I,
)
_CHANCE_BEFORE = re.compile(
    r"\b(?:chances?|probability|likelihood|risk|odds)\b[^%\n;]{0,80}?"
    r"(?:\b(?:is|are|was|were|be|at|of|to|from|about|around|roughly|nearly|only|just|"
    r"approximately|almost|over|under)\s+(?:an?\s+)?|[:=(]\s*)$",
    re.I,
)
_JOINED = re.compile(r"\s*(?:to|and|or|versus|vs\.?|-|–|—)\s*", re.I)

# Settings and labels, not quantities a person would want supported by them.
_IGNORED = ("hash", "fingerprint", "commit", "seed", "cost_bps", "block_months", "percentile")
_GONE = "\0"  # replaces text already dealt with, keeping every position


def _plain(text: str) -> str:
    """Without Markdown emphasis, and with full-width digits and similar made ordinary."""
    return re.sub(r"[*_~`]", "", unicodedata.normalize("NFKC", text))


def _parse(match: re.Match) -> tuple[float, float, bool]:
    """(value, allowed difference, is a percentage) at the precision the number was written."""
    digits, decimals = match["digits"].replace(",", ""), match["decimals"] or ""
    unit = (match["unit"] or "").lower()
    if unit in _PERCENT:
        return float(digits + decimals), 0.5 * 10 ** -max(len(decimals) - 1, 0), True
    scale = _SCALE.get(unit, 1.0)
    value = float(digits + decimals) * scale
    if decimals:
        return value, 0.5 * 10 ** -(len(decimals) - 1) * scale, False
    place = 10.0 ** min(len(digits) - len(digits.rstrip("0")), 99) * scale
    # $75,000 may stand for 74,737, but no rounding may move a value by more than 1%.
    return value, max(min(0.5 * scale, 0.05 * value), min(0.5 * place, 0.01 * value)), False


def _chance_starts(text: str) -> set[int]:
    """Where a percentage is stated as a chance: "a 60% chance", "the risk is 60%"."""
    starts: set[int] = set()
    previous = None
    for match in _NUMBER.finditer(text):
        if (match["unit"] or "").lower() not in _PERCENT:
            continue
        joined = previous is not None and _JOINED.fullmatch(text, previous, match.start())
        if (
            joined
            or _CHANCE_AFTER.match(text, match.end())
            or _CHANCE_BEFORE.search(text[max(0, match.start() - 120) : match.start()])
        ):
            starts.add(match.start())
            previous = match.end()
        else:
            previous = None
    return starts


def _known(evidence) -> set[float]:
    """Every quantity in the evidence, without signs. A written 15% is stored as 0.15."""
    if isinstance(evidence, dict):
        known: set[float] = set()
        for key, value in evidence.items():
            key = str(key)
            if key.endswith(_IGNORED):
                continue
            known |= _known(value)
            known |= {int(n) / 100 for n in re.findall(r"(\d+)pct", key)}
            if not key.isdigit():  # year-by-year tables would admit every small integer
                known |= _known(key)
        return known
    if isinstance(evidence, (list, tuple)):
        return set().union(*map(_known, evidence))
    if isinstance(evidence, str):
        text = _DATE.sub(r"\1", _plain(evidence))  # the day and month are not quantities
        parsed = (_parse(m) for m in _NUMBER.finditer(text))
        known = {value / 100 if percent else value for value, _, percent in parsed}
        for a, b in _SPLIT.findall(text):
            known |= {int(a) / 100, int(b) / 100}
        return known
    if isinstance(evidence, bool) or not isinstance(evidence, (int, float)):
        return set()
    return {abs(float(evidence))}


def _chances(evidence, inside: bool = False) -> set[float]:
    """The quantities in the evidence that are chances: p_... fields, or stated as one in words."""
    if isinstance(evidence, dict):
        known: set[float] = set()
        for key, value in evidence.items():
            key = str(key)
            if key.isdigit() and value in (0, 1):
                continue  # "0% by year 1" must not support "0% risk"
            known |= _chances(value, inside or key.startswith(("p_", "prob")))
        return known
    if isinstance(evidence, (list, tuple)):
        return set().union(*(_chances(value, inside) for value in evidence))
    if isinstance(evidence, str):
        text = _plain(evidence)
        starts = _chance_starts(text)
        return {_parse(m)[0] / 100 for m in _NUMBER.finditer(text) if m.start() in starts}
    if not inside or isinstance(evidence, bool) or not isinstance(evidence, (int, float)):
        return set()
    return {abs(float(evidence))}


def unverified(text: str, evidence: list) -> list[str]:
    """The numbers in ``text``, as written, that nothing in ``evidence`` supports.

    ``evidence`` is tool results, their inputs and the person's own words. Amounts written in
    words or in a form this cannot read are reported, because they cannot be checked.
    """
    text = _plain(text)
    source = _plain(str(evidence))
    known, chances = _known(evidence), _chances(evidence)
    found: list[tuple[int, str]] = []

    def remove(pattern: re.Pattern, report=lambda match: False) -> None:
        nonlocal text
        for match in pattern.finditer(text):
            if report(match):
                found.append((match.start(), match[0].strip()))
        text = pattern.sub(lambda m: _GONE * len(m[0]), text)

    dates = {m[0] for m in _DATE.finditer(source)}
    horizon = max(map(float, re.findall(r"'horizonyears': ([\d.]+)", source)), default=0)
    starts = _chance_starts(text)
    mixes = [m.span() for m in _SPLIT.finditer(text) if int(m[1]) + int(m[2]) == 100]
    ranges = {m.start(1) for m in _RANGE.finditer(text)}

    remove(_DATE, lambda m: m[0] not in dates)
    remove(_WORDING)
    remove(_YEAR_N, lambda m: int(m[1]) > horizon and int(m[1]) not in known)
    remove(_PHRASE, lambda m: True)
    remove(_MULTIPLE, lambda m: m[0].lower() not in source.lower())

    def wrong(match: re.Match) -> bool:
        value, slack, percent = _parse(match)
        if value > 1e15:  # beyond any amount here, and beyond what can be compared exactly
            return True
        at = match.start()
        percent = percent or at in ranges or any(a <= at < b for a, b in mixes)
        slack += 1e-9 * max(value, 1.0)
        support = chances if at in starts else known
        return not any(abs(value - (100 * k if percent else k)) <= slack for k in support)

    remove(_NUMBER, wrong)
    # Whatever still holds a digit is a name from the evidence, an ordinal, or unreadable.
    for match in re.finditer(r"[\w.$]*\d[\w.%]*", text):
        token = match[0].rstrip(".")
        named = (
            token[0].isalpha()
            or re.search(r"[^\W\d]", token)
            and re.search(rf"(?<!\w){re.escape(token)}(?!\w)", source, re.I)
        )
        if not named and not re.fullmatch(r"\d+(?:st|nd|rd|th)", token, re.I):
            found.append((match.start(), token))
    return list(dict.fromkeys(written for _, written in sorted(found)))

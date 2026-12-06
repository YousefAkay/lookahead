"""Small typos in a category or merchant name, for the offline parser (polish batch 1c).

A word is compared, made plain (lowercase, no accents), with every spelling it could stand for:
the category words in English and French, the category names, the account's merchant names and
the words that only one merchant name has. The measure is the edit distance with swaps: how many
single-letter changes (add, remove, replace, or swap two letters side by side) turn one into the
other ("groceires" -> "groceries" is 1, a swap). A word of 5 letters or fewer may be 1 change
away, a longer one 2. Words under 4 letters are never read as typos ("sam" is not "gas"), and
the first letter must be the same ("home" is not a typo of "phone").

Only names already in the account or in the fixed category list can be found, so nothing new is
ever invented. The caller decides what one, several or no candidates mean.
"""

from collections.abc import Iterable

MIN_LETTERS = 4
SHORT = 5  # up to this many letters: 1 change; longer: 2


def distance(a: str, b: str) -> int:
    """Edit distance counting a swap of two neighbouring letters as one change (optimal string
    alignment)."""
    rows = [list(range(len(b) + 1))]
    for i in range(1, len(a) + 1):
        row = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            row[j] = min(rows[i - 1][j] + 1, row[j - 1] + 1, rows[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                row[j] = min(row[j], rows[i - 2][j - 2] + 1)
        rows.append(row)
    return rows[-1][-1]


def allowed(word: str) -> int:
    """How many changes a word of this length may be off: 0 under 4 letters, 1 up to 5, else 2."""
    letters = len(word.replace(" ", ""))
    if letters < MIN_LETTERS:
        return 0
    return 1 if letters <= SHORT else 2


def candidates(
    word: str, spellings: Iterable[tuple[str, tuple[str, str]]]
) -> list[tuple[str, str]]:
    """Every target (kind, name) one of whose spellings is within the allowed changes of `word`
    (both made plain by the caller). An exact spelling is not a typo: the caller has already
    looked for those. Sorted, each target once."""
    most = allowed(word)
    if most == 0:
        return []
    found = {target for spelling, target in spellings
             if spelling != word and spelling[:1] == word[:1]
             and abs(len(spelling) - len(word)) <= most
             and distance(word, spelling) <= most}  # fmt: skip
    return sorted(found)

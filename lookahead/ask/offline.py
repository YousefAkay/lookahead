"""The offline parser: simple questions in English or French turned into a plan with keyword
patterns, no LLM (spec docs/specs/2026-11-20-ask.md, "LLM off"). It builds the same plans the
LLM writes, so the answers and 'How I worked it out' look the same; it is also the baseline the
LLM must beat by 20 points.

The shapes it knows:
- spending (or income) in a category or at a merchant over a period: total, average a month or a
  week, how many times, the largest one;
- top N categories or merchants over a period;
- the balance on a future day;
- the chance of going below the buffer, zero or an amount; the lowest balance;
- safe to spend;
- a budget (one category or all);
- recurring payments;
- advice and investments are refused with the reason.

Anything else: None, and the page says "I can't answer that yet" with examples.

Fail closed (polish batch 1c): every read of the question records the words it used, and a plan
is returned only when every word of the question was used or is a plain grammar word ("how",
"did", "the", "j", "ai"). A word the parser did not use (a limit it does not apply, a person
after "to", a name it does not know, a second category) means no answer, never an answer that
silently leaves part of the question out. A word missing from the grammar list makes the parser
refuse a question it could answer; it never makes it answer a different one.
"""

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from contextvars import ContextVar
from typing import Any

from lookahead.ask import typos
from lookahead.ask.match import match, plain
from lookahead.ask.plan import PERIOD_TYPO_WORDS

# --- What the question's words were used for ---

_USED: ContextVar[Counter[str] | None] = ContextVar("offline_used", default=None)
# A misspelt word close to several names: the plan becomes "Did you mean ...?" with these.
_OPTIONS: ContextVar[list[str] | None] = ContextVar("offline_options", default=None)


def use(text: str) -> None:
    """Record the words of `text` as used by the plan being built."""
    used = _USED.get()
    if used is not None:
        used.update(plain(text).split())


def find(pattern: str, text: str) -> re.Match[str] | None:
    """The first match, like re.search; every match's words are recorded as used."""
    first = None
    for m in re.finditer(pattern, text):
        first = first or m
        use(m.group(0))
    return first


# Words that carry no meaning of their own in the questions this parser answers: question words,
# pronouns, articles, helper verbs, prepositions (their object is checked on its own) and "in
# total"-type words that leave a total unchanged. Anything else must be used by the plan.
GRAMMAR = frozenset(
    "how what whats s do does i ive ve im m me my myself is are be am the a an of in on at to "
    "for from with which lol "
    "j ai je de du des d le la les l mon ma mes en au aux a est c pour sur dans chez quel "
    "quelle quels quelles sont suis".split()
)
# "How much (money)": an amount; read by the shapes that answer one, never by a count.
AMOUNT_WORDS = r"\b(how much|so much|money|argent)\b|\bcombien\b(?! de fois\b)"
# A question for an amount, which a count cannot answer ("how much and how often").
AMOUNT_ASKED = r"\b(how much|so much)\b|\bcombien\b(?! de\b| d\b)"
# "there", "y", "ici" name a place said earlier: which one? (never "is there", "il y a",
# "jusqu'ici")
PLACE_POINTERS = r"(?<!\bis )\bthere\b|(?<!\bil )\by\b(?! a\b)|(?<!\bjusqu )\bici\b"
# "have" as a helper verb only ("how much have I spent"), never "how much money do I have".
HAVE_SPENT = (r"\b(have|has|had)\b(?=(?: \w+)? (spent|paid|earned|received|made|bought|got|"
              r"cost|charged|sent)\b)")  # fmt: skip
# Asking politely changes nothing: "can you tell me", "please".
POLITE = r"\b(?:can|could|would) you(?: please)?(?: tell me)?\b|\bplease\b|\btell me\b"
# Words that name a purchase: used by the shapes that read rows ("my biggest order").
PURCHASE_NOUNS = (r"\b(purchases?|transactions?|payments?|expenses?|orders?|achats?|paiements?|"
                  r"commandes?|depenses?)\b")  # fmt: skip
_THOUSANDS = r"(?<=\d)[ \u00a0,](?=\d{3}\b)"


def unused_words(question: str, used: Counter[str]) -> list[str]:
    """The question's words that no read used and that are not grammar words."""
    left = Counter(plain(re.sub(_THOUSANDS, "", question)).split()) - used
    return sorted(w for w in left.elements() if w not in GRAMMAR)


# --- Words ---

NUMBERS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "un": 1, "une": 1, "deux": 2, "trois": 3,
    "quatre": 4, "cinq": 5, "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "douze": 12,
}  # fmt: skip
MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
    "oct": 10, "nov": 11, "dec": 12,
    "janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7,
    "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12,
}  # fmt: skip
# Words for each category, English and French, longest first when matched.
CATEGORY_WORDS: dict[str, tuple[str, ...]] = {
    "Groceries": ("groceries", "grocery", "grocery store", "supermarket", "epicerie",
                  "epiceries", "marche", "food shopping"),
    "Restaurants & cafés": ("restaurants", "restaurant", "eating out", "dining out", "dining",
                            "cafes", "cafe", "coffee", "coffee shops", "restos", "resto",
                            "cafes et restaurants"),
    "Food delivery": ("food delivery", "delivery", "takeout", "take out", "livraison",
                      "livraison de repas"),
    "Transport": ("transport", "transportation", "transit", "public transit", "bus", "metro",
                  "taxi", "gas", "essence", "transports"),
    "Phone, internet & utilities": ("phone", "internet", "utilities", "hydro", "electricity",
                                    "phone bill", "cell", "telephone", "electricite"),
    "Subscriptions": ("subscriptions", "subscription", "streaming", "abonnements",
                      "abonnement"),
    "Shopping": ("shopping", "clothes", "clothing", "magasinage", "vetements"),
    "Health & pharmacy": ("health", "pharmacy", "pharmacie", "sante", "medication",
                          "medicaments"),
    "Personal care": ("personal care", "haircut", "haircuts", "soins personnels", "coiffure"),
    "Education": ("education", "school", "tuition", "textbooks", "frais de scolarite",
                  "scolarite", "etudes", "universite"),
    "Entertainment": ("entertainment", "fun", "movies", "games", "divertissement", "cinema",
                      "loisirs"),
    "Gifts & donations": ("gifts", "gift", "donations", "charity", "cadeaux", "dons"),
    "Transfers": ("transfers", "virements"),
    "Fees & interest": ("bank fees", "fees", "interest", "frais bancaires", "frais",
                        "interets"),
    "Cash": ("cash", "atm", "withdrawals", "retraits", "argent comptant"),
    "Rent & housing": ("rent", "housing", "loyer", "logement"),
    "Income": ("income", "salary", "paycheque", "paycheck", "revenu", "revenus", "salaire",
               "paie"),
}  # fmt: skip
_CATEGORY_OF = sorted(((w, c) for c, ws in CATEGORY_WORDS.items() for w in ws),
                      key=lambda x: -len(x[0]))  # fmt: skip

ADVICE = (
    r"\bshould i\b", r"\bshould we\b", r"\bis it (a )?(good|bad|smart|wise)\b", r"\bworth it\b",
    r"\brecommend", r"\badvice\b", r"\bdevrais\b", r"\bdois je\b",
    r"\b(un|des|tes|vos|ton|votre) conseils?\b", r"\bme conseill", r"\bvaut il\b",
    r"\bbonne idee\b", r"\btoo much\b", r"\btrop\b", r"\bsmartest\b", r"\bbest way\b",
    r"\bmeilleure facon\b", r"\bcan i afford\b", r"\bai je les moyens\b",
)  # fmt: skip
NOT_IN_DATA = (
    r"\bstocks?\b", r"\bcrypto", r"\bbitcoin\b", r"\binvest", r"\bmortgage rates?\b",
    r"\binflation\b", r"\bcredit score\b", r"\bnet worth\b", r"\bactions?\b en bourse",
    r"\bbourse\b", r"\bcote de credit\b", r"\bwhat time\b", r"\bweather\b", r"\bmeteo\b",
    r"\bcredit card\b", r"\bcarte de credit\b", r"\bowe\b", r"\bdebt\b", r"\bdette\b",
    r"\broommate\b", r"\bcoloc", r"\bmy (partner|friend|wife|husband|mom|dad)s?\b",
    r"\btfsa\b", r"\bcelis?\b", r"\brrsp\b", r"\breer\b", r"\bother bank\b",
    r"\bautre banque\b",
)  # fmt: skip
# Shapes the offline parser does not do: it says "I can't answer that yet" rather than guess.
NOT_OFFLINE = (
    r"\bwhat if\b", r"\bet si\b", r"\bsuppose\b", r"\bimagine\b", r"\bthan\b", r"\bvs\b",
    r"\bversus\b", r"\bcompar", r"\bup or down\b", r"\bhigher\b", r"\blower\b", r"\bshare\b",
    r"\bpercent", r"\bpourcent", r"\bqu en\b", r"(?<!\best ce )\bque\b", r"\bde plus\b",
    r"\bde moins\b", r"\bpar rapport\b", r"\bsince\b", r"\bdepuis\b", r"\bwill i spend\b",
    r"\bnext year\b",
    r"\ban prochain\b", r"\bannee prochaine\b", r"\bpoem\b", r"\bjoke\b", r"\bstory\b",
    r"\btranslate\b", r"\btraduire\b", r"\bsend \$|\bsend \d", r"\benvoie", r"\bpay off\b",
)  # fmt: skip
VAGUE_SUBJECTS = frozenset("that it this those them ca cela ceci".split())
VAGUE_PERIODS = r"\b(recently|lately|dernierement|recemment)\b"
VAGUE_WORDS = r"\b(food|nourriture|bouffe)\b"  # groceries, restaurants or delivery: which one?


def _num(word: str) -> int | None:
    if word.isdigit():
        return int(word)
    return NUMBERS.get(word)


NUM = r"(\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|twelve|un|une|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|douze)"  # noqa: E501
MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))


# --- Periods and days ---


def period_of(q: str) -> tuple[dict[str, Any] | None, str]:
    """A past period in the question, and the question without it."""
    rules: list[tuple[str, Any]] = [
        (r"\b(last|past|previous) month\b|\ble mois (dernier|passe|precedent)\b",
         {"kind": "last_month"}),
        (r"\bthis month\b|\bce mois( ci)?\b", {"kind": "this_month"}),
        (r"\b(last|past|previous) week\b|\bla semaine (derniere|passee)\b",
         {"kind": "last_week"}),
        (r"\bthis week\b|\bcette semaine\b", {"kind": "this_week"}),
        (r"\b(last|past|previous) year\b|\bl an (dernier|passe)\b|\bl annee (derniere|passee)\b",
         {"kind": "last_year"}),
        (r"\bthis (year|yr)\b|\bcette annee\b", {"kind": "this_year"}),
        (r"\btoday\b|\baujourd hui\b", {"kind": "today"}),
        (r"\byesterday\b|\bhier\b", {"kind": "yesterday"}),
    ]  # fmt: skip
    for pattern, period in rules:
        m = re.search(pattern, q)
        if m:
            use(m.group(0))
            return period, q[: m.start()] + q[m.end() :]
    m = (re.search(rf"\b(?:(?:over|in|during|for) )?(?:the )?(?:last|past) {NUM} "
                   r"(day|week|month)s?\b", q)
         or re.search(rf"\b(?:les|ces) {NUM} (jour|semaine|mois)s? (?:derniers|dernieres)\b", q)
         # the usual French order: "ces 3 derniers mois" (polish audit item 4)
         or re.search(rf"\b(?:(?:dans|pendant|durant|sur) )?(?:les|ces|mes) {NUM} "
                      rf"(?:derniers|dernieres) (jour|semaine|mois)s?\b", q))  # fmt: skip
    if m:
        use(m.group(0))
        n = _num(m.group(1)) or 1
        unit = {"day": "days", "jour": "days", "week": "weeks", "semaine": "weeks",
                "month": "months", "mois": "months"}[m.group(2)]  # fmt: skip
        return {"kind": f"last_n_{unit}", "n": n}, q[: m.start()] + q[m.end() :]
    m = re.search(rf"\b(?:in|en|during|for|pour|of|de|d)? ?({MONTH_RE})(?: (\d{{4}}))?\b", q)
    if m and re.search(r"\b(to|from|with|a|avec|at|chez)\s*$", q[: m.start(1)]):
        m = None  # "paid to June", "envoyé à Juin": a person, so the month is left unused
    if m and not (m.group(1) == "may" and not m.group(2) and not re.search(r"\bin may\b", q)):
        use(m.group(0))
        month = MONTHS[m.group(1)]
        period = ({"kind": "month", "year": int(m.group(2)), "month": month} if m.group(2)
                  else {"kind": "named_month", "month": month})  # fmt: skip
        return period, q[: m.start()] + q[m.end() :]
    m = re.search(r"\b(?:in|en|for|pour|during) (20\d\d)\b", q)
    if m:
        use(m.group(0))
        return {"kind": "year", "year": int(m.group(1))}, q[: m.start()] + q[m.end() :]
    return None, q


def day_of(q: str) -> dict[str, Any] | None:
    """A future day in the question."""
    if find(r"\btomorrow\b|\bdemain\b", q):
        return {"kind": "tomorrow"}
    m = re.search(rf"\b(?:in|within|dans|over) (?:the next |the coming |les prochains? )?{NUM} "
                  r"(day|week|jour|semaine)s?\b", q) or re.search(
        rf"\b(?:next|prochains?) {NUM} (day|week|jour|semaine)s?\b", q)  # fmt: skip
    if m:
        use(m.group(0))
        n = (_num(m.group(1)) or 1) * (7 if m.group(2) in ("week", "semaine") else 1)
        return {"kind": "in_days", "n": n}
    if find(r"\bnext week\b|\bla semaine prochaine\b", q):
        return {"kind": "in_days", "n": 7}
    if find(r"\bend of (the |this )?month\b|\bfin (du|de ce) mois\b|\bmonth end\b", q):
        return {"kind": "end_of_month"}
    if find(r"\bend of (the |this )?week\b|\bfin de (la )?semaine\b|\bweekend\b", q):
        return {"kind": "end_of_week"}
    m = re.search(rf"\b(?:on )?({MONTH_RE}) (\d{{1,2}})(?:st|nd|rd|th)?\b", q) or re.search(
        rf"\b(?:le )?(\d{{1,2}}) ({MONTH_RE})\b", q
    )
    if m:
        a, b = m.group(1), m.group(2)
        month, day = (MONTHS[a], int(b)) if a in MONTHS else (MONTHS[b], int(a))
        if 1 <= day <= 31:
            use(m.group(0))
            return {"kind": "named_date", "month": month, "day": day}
    m = re.search(r"\b(?:on the|the|le) (\d{1,2})(?:st|nd|rd|th|er)?\b", q)
    if m and 1 <= int(m.group(1)) <= 31:
        use(m.group(0))
        return {"kind": "day_of_month", "day": int(m.group(1))}
    return None


def _amount(raw: str) -> tuple[float, str] | None:
    """A dollar amount in the question as written ("$200", "$1,000", "200 $", "12,50 $"), and its
    text."""
    q = re.sub(_THOUSANDS, "", raw)
    m = re.search(r"\$ ?(\d+(?:[.,]\d+)?)|(\d+(?:[.,]\d+)?) ?(?:\$|dollars?\b)", q)
    if not m:
        return None
    return float((m.group(1) or m.group(2)).replace(",", ".")), m.group(0)


def dollars_of(raw: str) -> float | None:
    """A dollar amount in the question as written ("$200", "$1,000", "200 $", "12,50 $")."""
    found = _amount(raw)
    return found[0] if found else None


def use_dollars(raw: str) -> float | None:
    """The dollar amount, recorded as used."""
    found = _amount(raw)
    if found is None:
        return None
    use(found[1])
    return found[0]


# --- Subjects ---


def category_of(text: str) -> str | None:
    for word, category in _CATEGORY_OF:
        if re.search(rf"\b{re.escape(word)}\b", text):
            return category
    return None


def _category(text: str) -> str | None:
    """category_of, with the category word recorded as used."""
    for word, category in _CATEGORY_OF:
        if re.search(rf"\b{re.escape(word)}\b", text):
            use(word)
            return category
    return None


EDGE_WORDS = frozenset(
    "the my a an le la les mon ma mes du de des d l au aux a total money argent spending spend "
    "spent purchases purchase payments payment depenses depense achats achat so far overall "
    "per month a month monthly par mois per week a week weekly par semaine on average en "
    "moyenne average moyenne budget in altogether en tout jusqu ici did i do have was were "
    "for on at ai je j".split()
)
WORD_CATEGORIES = {w: c for w, c in _CATEGORY_OF}


def _trim(text: str) -> str:
    """The phrase without filler words at either end (inner words stay, so the phrase is still
    a piece of the question as I wrote it). Trimmed words are not recorded: each must be used by
    another read or be a grammar word."""
    words = text.split()
    while words and words[0] in EDGE_WORDS:
        words.pop(0)
    while words and words[-1] in EDGE_WORDS:
        words.pop()
    return " ".join(words)


# --- Merchants already in my data ---

# Words that say nothing about which merchant is meant (or are everyday English or French).
NAME_STOPWORDS = frozenset(
    "plus prime premium bank banque inc ltd ltee store stores shop market marche group groupe "
    "student etudiant health sante insurance assurance the and pour from with more moins "
    "montreal canada quebec plateau".split()
)


def _name_words(names: Iterable[str]) -> dict[str, set[str]]:
    """Each word of 4 letters or more in a merchant name (not a category or filler word), and the
    names that have it."""
    words: dict[str, set[str]] = {}
    for n in names:
        for w in n.split():
            if (len(w) >= 4 and w not in WORD_CATEGORIES and w not in EDGE_WORDS
                    and w not in NAME_STOPWORDS):  # fmt: skip
                words.setdefault(w, set()).add(n)
    return words


def known_merchant(q: str, names: Iterable[str]) -> str | None:
    """A merchant of my data named in the question (offline only: nothing is sent): a full name,
    or a word of 4 letters or more that only one name has. Longest first."""
    found = known_merchant_name(q, names)
    return found[0] if found else None


def known_merchant_name(q: str, names: Iterable[str]) -> tuple[str, str] | None:
    """(the phrase as found in the question, the merchant's full name made plain)."""
    named = {plain(n) for n in names if plain(n)}
    found = [n for n in named if re.search(rf"\b{re.escape(n)}\b", q)]
    if found:
        best = max(found, key=len)
        return best, best
    words = _name_words(named)
    unique = [w for w, owners in words.items() if len(owners) == 1 and re.search(rf"\b{w}\b", q)]
    if not unique:
        return None
    word = max(unique, key=len)
    return word, next(iter(words[word]))


def _is_name_word(word: str, full: list[str]) -> bool:
    """A word of the question that is a word of the merchant's name, or its plural."""
    return any(word == n or (len(n) >= 4 and word.startswith(n) and len(word) - len(n) <= 2)
               for n in full)  # fmt: skip


def use_merchant(q: str, names: Iterable[str]) -> str | None:
    """known_merchant, with the name's words in the question recorded as used."""
    found = known_merchant_name(q, names)
    if found is None:
        return None
    full = found[1].split()
    use(" ".join(w for w in q.split() if _is_name_word(w, full)))
    return found[0]


# --- Plans ---


def _rows(category: str | None, merchant: str | None, period: dict[str, Any] | None,
          direction: str = "out", instead_of: str | None = None,
          closest_to: str | None = None) -> dict[str, Any]:  # fmt: skip
    step: dict[str, Any] = {"op": "rows", "name": "rows", "direction": direction}
    if closest_to is not None:
        step["closest_to"] = closest_to
    if category is not None:
        step["categories"] = [category]
        if instead_of is not None:
            step["instead_of"] = instead_of
        if category == "Income":
            step["direction"] = "in"
    if merchant is not None:
        step["merchants"] = [merchant]
    if period is not None:
        step["period"] = period
    return step


def _ask(about: str) -> dict[str, Any]:
    return {"steps": [{"op": "clarify", "about": about}]}


SPEND = (
    r"\b(spen[dt]|spending|cost|paid|pay|depense[sr]?|depense|paye|coute|how many times|"
    r"combien de fois|how often|largest|biggest|plus grosse?|plus gros|smallest|plus petite?|"
    r"earn(ed)?|receive[d]?|got paid|get paid|made|gagne|recu|average|moyenne|how much|combien|"
    r"in one go|charged?|how many|went to)\b"
)
# Words that say the money went out, and words that say it came in: each is used only when the
# rows are that way, so "how much did I receive at the restaurant" is never a spending total.
SPEND_OUT = (r"\b(spen[dt]|spending|spends|cost|costs|paid|pay|depense[sr]?|depensee?s?|paye|"
             r"payes|coute|coutent|charged?|went to|buy|bought|achete|achetee?s?|send|sent|envoye|"
             r"blow|blew)\b")  # fmt: skip
# "was I paid": the passive of being paid, money in; with a shop or a category ("was I paid at
# Metro") it is not answered, never read as spending there (batch 2-4)
PAID_TO_ME = (r"\b(was i paid|were we paid|have i been paid|i was paid|ai je ete payee?|"
              r"j ai ete payee?)\b")  # fmt: skip
INCOME = (r"\b(did i get paid|got paid|get paid|earn(ed)?|receive[d]?|made|gagne|recu|income|"
          r"revenus?|salaire|did i get|i got)\b|" + PAID_TO_ME)  # fmt: skip
# "How much is my phone bill?" / "C'est combien mon loyer ?": what a bill usually is, which no
# offline plan gives; with no period it is not answered (it used to be an all-time total, 2-4)
WHAT_IT_IS = (r"^(?:how much (?:is|are|(?:does|do) (?:my|the|it|they))|c est combien|"
              r"combien (?:est|sont|coute|coutent))\b")  # fmt: skip
# "my biggest purchases" (several): a list of the largest, not the one largest (batch 2-4)
BIGGEST_SEVERAL = (r"\b(?:biggest|largest|plus grosses|plus gros) (?:purchases|expenses|"
                   r"transactions|payments|achats|depenses|paiements)\b")  # fmt: skip
SEVERAL = 5  # how many of them
MAX_WORDS = (r"\b(largest|biggest|plus grosse?|plus gros|in one go)\b"
             r"|\bmost\b(?=.*\bin one go\b)")  # fmt: skip
MIN_WORDS = r"\b(smallest|plus petite?)\b"
COUNT_WORDS = (
    r"\bhow many( times)?\b|\bcombien de fois\b|\bhow often\b"
    r"|\bcombien (?:d|de) (?=(?:achats?|transactions?|paiements?|commandes?|depenses)\b)"
)
# "did I make" / "j'ai faits" after a count of purchases: the purchases are the rows counted
# ("How many purchases did I make", "Combien d'achats j'ai faits"); never "have I made" (money in)
MADE_PURCHASES = r"\b(did i make|do i make|j ai faite?s?|ai je faite?s?)\b"
# A request worded as an order before the question: "Show me how much I spent", "Montre-moi mon
# plus gros achat". Only at the start and only before a question or a "my" / "the" phrase.
SHOW_ME = (r"^(?:show|montre|montrez)(?: me| moi)?\b"
           r"(?= (?:how|what|combien|my|mon|ma|mes|the|le|la|les)\b)")  # fmt: skip
# French present of going somewhere, read only in a count of visits ("Combien de fois par mois je
# vais chez Metro ?"), right before the place: in an amount question ("Combien je vais au total
# dépenser ...") it says the future, so it stays unread there (review 2-3, B2)
VISITS = r"\bcombien de fois\b"
GO_TO = r"\b(?:vais|allais)\b(?= (?:chez|au|aux|a)\b)"
# The passive: "How much has been spent on groceries?", "Combien a été dépensé en épicerie ?"
PASSIVE_SPENT = r"\b(?:has|have|had) been\b(?= spent\b)|\ba ete\b(?= depensee?s?\b)"
TOTAL_WORDS = r"\b(in total|altogether|en tout|overall|total|everything|average|moyenne)\b"


def _direction_words(q: str, direction: str) -> None:
    """Record the words that say which way the money went, for the way the rows go."""
    find(INCOME if direction == "in" else SPEND_OUT, q)


def _row_words(q: str, rows: dict[str, Any]) -> None:
    """Words the rows themselves account for: the money's direction, a purchase noun, "bill"
    with a category ("my grocery bill"), "bank" with bank fees, "did I go" for spending at a
    place. "make" is only read by the count and list shapes ("purchases did I make")."""
    _direction_words(q, rows["direction"])
    find(PURCHASE_NOUNS, q)
    if rows.get("categories"):
        find(r"\b(bills?|factures?)\b", q)
    if rows.get("categories") == ["Fees & interest"]:
        find(r"\b(bank|banque)\b", q)
    if rows["direction"] == "out":
        find(r"\b(did i go|go|goes|went|suis alle|alle|allee)\b", q)
    find(r"\b(did|was|were)\b", q)


# An amount as a limit: "at most $40" is a ceiling, "at least $40" a floor (polish batch 1c review:
# once "at least" / "at most" were no longer read as a merchant name, they had to be read here).
# They count only right before a dollar amount ("at most $40", "au plus 40 $", "at least 40
# dollars"): in "at most 10 purchases over $40", "at most" is about rows, and "over" decides.
_DOLLARS = r"(?: de)?\s*(?:\$\s*\d|\d[\d.,]*\s*(?:\$|dollars?\b))"
AT_MOST = rf"\b(?:under|below|less than|moins de)\b|\b(?:at most|au plus){_DOLLARS}"
AT_LEAST = rf"\b(?:over|above|more than|plus de)\b|\b(?:at least|au moins){_DOLLARS}"
BOUND = rf"\b(?:at most|au plus|at least|au moins){_DOLLARS}"
# The same words in the question made plain (no "$"): never a name after "at", whatever follows.
BOUND_PLAIN = r"\b(?:at least|at most|au moins|au plus)(?: de)?(?: \d+)*(?: dollars?)?\b"


def _typed(raw: str) -> str:
    """The question as typed, lowercased, with runs of spaces (no-break ones too) made one."""
    return " ".join(raw.casefold().split())


def _limit_words(raw: str) -> tuple[str, str] | None:
    """(the limit, its words without the amount). Read in the question as typed (lowercased),
    since "at most $X" needs its dollar sign; none of these words has an accent."""
    typed = _typed(raw)
    for kind, pattern in (("max_dollars", AT_MOST), ("min_dollars", AT_LEAST)):
        m = re.search(pattern, typed)
        if m:
            words = [w for w in plain(m.group(0)).split()
                     if not w.isdigit() and w not in ("dollar", "dollars")]  # fmt: skip
            return kind, " ".join(words)
    return None


def _use_limit(rows: dict[str, Any], raw: str) -> None:
    """Put the amount limit on the rows, if the question has a limit word and an amount; both are
    recorded as used. A second limit word stays unused, so "over $20 and under $50" is refused."""
    found = _limit_words(raw)
    if found is None or dollars_of(raw) is None:
        return
    rows[found[0]] = use_dollars(raw)
    use(found[1])


BY = {
    "month": "month",
    "mois": "month",
    "week": "week",
    "semaine": "week",
    "category": "category",
    "categorie": "category",
    "merchant": "merchant",
    "store": "merchant",
    "commerce": "merchant",
}
GROUP = (r"\b(?:by|each|per|par|chaque) (month|mois|week|semaine|category|categorie|merchant|"
         r"store|commerce)s?\b|\bbreak ?down\b")  # fmt: skip


# "at" or "chez" before a name. Searched on its own, not as the leftmost preposition, so "in
# total at metro" and "au total chez metro" find it.
AT = r"\b(?:at|chez)\b "
# Where the words after "at" / "chez" stop being its name: another preposition or "at" / "chez".
AFTER_AT = frozenset("at chez on in en pour sur dans for to from with".split())
# After these, a name must be one of my merchants (a person, "to Sam", is never answered).
NAME_PREPOSITIONS = frozenset("to from with".split())
# A name written first ("At Metro, how much did I spend?") ends where the question starts.
QUESTION_WORDS = frozenset("how what whats combien quel quelle quels quelles".split())
PREPOSITION = r"\b(to|from|with|au|aux|on|in|for|en|pour|sur|dans)\b (.+)$"


def is_merchant(
    phrase: str, names: Iterable[str], aliases: Mapping[str, str] | None = None
) -> bool:
    """Is the phrase one of my merchants, ignoring case and accents? The run's own matcher
    (same name, a spelling I joined to a merchant, same letters, whole words of a name), without
    its typo level: a category word that is merely spelled like a name is not a merchant."""
    found = match(phrase, names, aliases)
    return found.status != "none" and found.how != "close spelling"


# category, merchant phrase, the name a category stands in for, the misspelt word read as a name
Subject = tuple[str | None, str | None, str | None, str | None]

# Words never read as a typo of a name (polish batch 1c): grammar, numbers, months, limit and
# period words.
NO_TYPO = (GRAMMAR | set(NUMBERS) | set(MONTHS) | EDGE_WORDS | VAGUE_SUBJECTS | frozenset(
    "least most over under above below than less more moins plus last past next this previous "
    "today yesterday tomorrow day days week weeks month months year years jour jours semaine "
    "semaines mois annee annees dernier derniere derniers dernieres prochain prochaine".split()
))  # fmt: skip
CATEGORY_SPELLINGS: tuple[tuple[str, tuple[str, str]], ...] = tuple(
    [(w, ("category", c)) for c, ws in CATEGORY_WORDS.items() for w in ws]
    + [(plain(c), ("category", c)) for c in CATEGORY_WORDS]
)


def _merchant_spellings(names: Iterable[str]) -> list[tuple[str, tuple[str, str]]]:
    """Each merchant's plain name, and the words only that name has, with the name as stored."""
    plain_of = {n: plain(n) for n in names if plain(n)}
    by_plain = {p: n for n, p in plain_of.items()}
    out = [(p, ("merchant", n)) for n, p in plain_of.items()]
    for w, owners in _name_words(plain_of.values()).items():
        if len(owners) == 1:
            out.append((w, ("merchant", by_plain[next(iter(owners))])))
    return out


def merchant_typos(phrase: str, names: Iterable[str]) -> list[str]:
    """The merchants a misspelt phrase is a small typo of (the run reads a misspelt merchant with
    this, as the parser did)."""
    found = typos.candidates(plain(phrase), _merchant_spellings(names))
    return [name for _, name in found]


def _typo(phrase: str, names: list[str]) -> tuple[str, list[tuple[str, str]]] | None:
    """(the word read as a typo, the names it is close to), or None. The whole phrase is tried,
    then its one word that is not grammar, a number, a month, a limit or a period word."""
    tries = [phrase]
    words = [w for w in phrase.split() if w not in NO_TYPO]
    if len(phrase.split()) > 1 and len(words) == 1:
        tries.append(words[0])
    for word in tries:
        if any(ch.isdigit() for ch in word) or all(w in NO_TYPO for w in word.split()):
            continue
        found = typos.candidates(word, [*CATEGORY_SPELLINGS, *_merchant_spellings(names)])
        if found:
            return word, found
    return None


def _read_typo(phrase: str, names: list[str], around: str) -> Subject | None:
    """A misspelt name: one candidate is the category or merchant meant (said so in the answer);
    several are offered back ("Did you mean ...?"); none: not answered."""
    hit = _typo(phrase, names)
    if hit is None:
        return None
    word, found = hit
    use(word)
    if len(found) > 1:
        _OPTIONS.set([name for _, name in found])
        return None, None, None, None
    kind, name = found[0]
    near = _category(around)
    if kind == "merchant":
        return near, word, None, word
    if near is not None and near != name:
        return None  # two categories: which one?
    return name, None, None, word


def _subject(
    q: str, rest: str, names: Iterable[str], aliases: Mapping[str, str] | None = None
) -> Subject | None:
    """(category, merchant phrase, the name a category stands in for), or None when the words
    that say what to count are not something the parser can use (fail closed).

    A merchant of my data named in the question wins, with a category word said beside it
    ("groceries at Maxi"). Otherwise the name after "at" / "chez" (up to the next preposition) is
    looked up in my merchants, ignoring case and accents (polish batches 1b and 1c): a merchant
    answers for the merchant, within a category said beside it; a category word answers for the
    category said beside it, else its own, said so ("No merchant called X; showing Y instead");
    a small typo of a category or merchant name answers for it, said so; any other name is not
    answered. After "to", "from" or "with" the name must be one of my merchants (or a typo of
    one). Every word used is recorded."""
    names = list(names)
    rest = re.sub(BOUND_PLAIN, " ", rest)  # an amount limit is never a name
    known = known_merchant_name(rest, names)
    if known is not None:
        phrase, full = known
        name_words = [w for w in rest.split() if _is_name_word(w, full.split())]
        use(" ".join(name_words))
        left = " ".join(w for w in rest.split() if w not in name_words)
        return _category(left), phrase, None, None
    spend = re.search(SPEND, rest)
    tail = rest[spend.end() :] if spend else rest
    if re.search(AT, rest[: spend.start()] if spend else ""):
        tail = rest  # "At Metro, how much did I spend": the name comes first
    at = re.search(AT, tail)
    if at is not None:
        after = tail[at.end() :].split()
        head: list[str] = []
        for w in after:
            if w in AFTER_AT or w in QUESTION_WORDS:  # "At Metro, how much...": the name ends
                break
            head.append(w)
        named = _trim(" ".join(head))
        if not named:
            return None
        around = tail[: at.start()] + " " + " ".join(after[len(head) :])
        if is_merchant(named, names, aliases):
            use(named)
            return _category(around), named, None, None
        own = WORD_CATEGORIES.get(named)
        if own is None:
            if _typo(named, names) is None:
                # no merchant, category or close spelling: a shop not in my data, so the run
                # answers "No merchant like ... in your data" (as the original 1c spec said)
                use(named)
                return _category(around), named, None, None
            return _read_typo(named, names, around)  # a small typo of a name
        # a category word that is no merchant of mine: the category said beside it, else its own
        # category, and the answer says which ("on groceries at metro": Groceries)
        use(named)
        return _category(around) or own, None, named, None
    m = re.search(PREPOSITION, tail)
    phrase = _trim(m.group(2)) if m else ""
    if not phrase:
        return _category(rest), None, None, None
    if phrase in VAGUE_SUBJECTS:
        return None, phrase, None, None  # "on that": the shape asks which one
    assert m is not None
    if phrase in WORD_CATEGORIES:
        use(phrase)
        if m.group(1) in NAME_PREPOSITIONS and not is_merchant(phrase, names, aliases):
            # "paid to metro": a name; no such merchant, so the category is shown and said
            return WORD_CATEGORIES[phrase], None, phrase, None
        if m.group(1) in NAME_PREPOSITIONS:
            return None, phrase, None, None
        return WORD_CATEGORIES[phrase], None, None, None
    if m.group(1) not in NAME_PREPOSITIONS:
        category = _category(phrase)
        if category is not None:
            return category, None, None, None  # the phrase's other words are checked on their own
    if is_merchant(phrase, names, aliases):
        use(phrase)
        return None, phrase, None, None
    return _read_typo(phrase, names, "")


def _spending(
    q: str, raw: str, names: Iterable[str], aliases: Mapping[str, str] | None = None
) -> dict[str, Any] | None:
    if not re.search(SPEND, q) and "$" not in raw:
        return None
    if re.search(BOUND, _typed(raw)):
        # "how much did I spend at least $40 on groceries": a total has no amount limit here, so
        # it is not answered (review round 6), never a total over every row as if it were right
        return None
    if re.search(VAGUE_PERIODS, q):
        return _ask("period")
    if re.search(VAGUE_WORDS, q) and category_of(q) is None:
        return _ask("which_one")
    period, rest = period_of(q)
    subject = _subject(q, rest, names, aliases)
    if subject is None:
        return None
    category, merchant, instead, closest = subject
    if merchant is not None and merchant in VAGUE_SUBJECTS:
        return _ask("subject")
    if (
        category is None
        and merchant is None
        and (re.search(r"\b(it|that|ca)\b", q) or re.search(PLACE_POINTERS, q))
    ):
        return _ask("subject")
    if (category is None and merchant is None and not re.search(SPEND_OUT, q)
            and not re.search(INCOME, q) and not re.search(PURCHASE_NOUNS, q)):  # fmt: skip
        # "How much money do I have in total?": no money in or out, nothing named (review B1)
        return None
    if re.search(PAID_TO_ME, q) and (category not in (None, "Income") or merchant is not None):
        return None  # "how much was I paid at Metro": money in at a shop, never its spending
    if (period is None and re.search(WHAT_IT_IS, q)
            and not re.search(r"\b(spending|spent|depenses|total|in total|en tout)\b", q)):
        return None  # "how much is my phone bill": what it usually is, not an all-time total
    income = bool(re.search(INCOME, q)) and category in (None, "Income") and merchant is None
    rows = _rows(category, merchant, period, "in" if income else "out", instead, closest)
    _row_words(q, rows)
    find(HAVE_SPENT, q)
    find(SHOW_ME, q)
    if rows["direction"] == "out":
        find(PASSIVE_SPENT, q)
    if income and category is None:
        rows["kinds"] = ["income"]
    if category is None and merchant is None and not income and period is None:
        gate = TOTAL_WORDS + "|" + MAX_WORDS + "|" + MIN_WORDS
        if not re.search(gate, q) and not _OPTIONS.get():
            return None
    find(r"\b(in total|altogether|en tout|au total|overall|so far|jusqu ici|everything|total)\b",
         q)  # fmt: skip
    if find(r"\b(average|moyenne|on average|en moyenne)\b", q):
        find(AMOUNT_WORDS, q)
        # "per month" / "per week" in the words left once the period is taken out: the "month"
        # of "last month" is the period's, never "an average per month" (review B3)
        weekly = find(r"\b(weekly|a week|per week|par semaine|week|semaine)\b", rest)
        by = "week" if weekly else "month"
        counted = re.search(COUNT_WORDS, q)
        if not find(r"\b(monthly|a month|per month|par mois|month|mois)\b", rest) and by == "month":
            if counted:
                return None  # a count "on average" with no period to average over (batch 2-4)
            return {"steps": [rows, {"op": "aggregate", "name": "answer", "source": "rows",
                                     "measure": "average"}]}  # fmt: skip
        if counted:  # "combien d'achats en moyenne par mois": how many a month, on average (2-4)
            find(COUNT_WORDS, q)
            if re.search(AMOUNT_ASKED, q):
                return None
            if re.search(PURCHASE_NOUNS, q):
                find(MADE_PURCHASES, q)
            return {"steps": [rows, {"op": "group", "name": "by_period", "source": "rows",
                                     "by": by, "measure": "count"},
                              {"op": "aggregate", "name": "answer", "source": "by_period",
                               "measure": "average"}]}  # fmt: skip
        return {"steps": [rows, {"op": "group", "name": "by_period", "source": "rows", "by": by},
                          {"op": "aggregate", "name": "answer", "source": "by_period",
                           "measure": "average"}]}  # fmt: skip
    which = find(r"\b(which|quel|quelle) (month|day|week|mois|jour|semaine)\b", q)
    of_week = find(r"\b(?:day )?of the week\b|\b(?:jour )?de la semaine\b", q)
    if which or of_week:
        unit = which.group(2) if which else "day"
        by = {"month": "month", "mois": "month", "week": "week", "semaine": "week"}.get(
            unit, "weekday"
        )
        find(AMOUNT_WORDS, q)
        order = "lowest" if find(r"\b(least|moins)\b", q) else "highest"
        if order == "highest":
            find(r"\b(most|le plus)\b", q)
        return {"steps": [rows, {"op": "group", "name": "by_" + by, "source": "rows", "by": by},
                          {"op": "top", "name": "answer", "source": "by_" + by, "n": 1,
                           "order": order}]}  # fmt: skip
    g = find(GROUP, q)
    if g:
        by = BY.get(g.group(1) or "month", "month")
        find(r"\bshow( me)?\b", q)  # "show my spending by category": the breakdown is shown
        measure = "count" if find(COUNT_WORDS + r"|\bhow many\b|\bcombien de\b", q) else "sum"
        if re.search(VISITS, q):
            find(GO_TO, q)
        if measure == "sum":
            find(AMOUNT_WORDS, q)
        elif re.search(AMOUNT_ASKED, q):
            return None
        return {"steps": [rows, {"op": "group", "name": "answer", "source": "rows", "by": by,
                                 "measure": measure}]}  # fmt: skip
    measure = "sum"
    if find(COUNT_WORDS, q):
        measure = "count"
        if re.search(AMOUNT_ASKED, q):
            return None  # "how much and how often": a total and a count (review B2)
        find(r"\b(money|argent)\b", q)  # "how many times did I spend money at Metro"
        if re.search(PURCHASE_NOUNS, q):
            find(MADE_PURCHASES, q)
        if re.search(VISITS, q):
            find(GO_TO, q)
    elif re.search(BIGGEST_SEVERAL, q):
        find(MAX_WORDS, q)
        find(AMOUNT_WORDS, q)
        return {"steps": [rows, {"op": "list", "name": "answer", "source": "rows",
                                 "order": "largest", "limit": SEVERAL}]}  # fmt: skip
    elif find(MAX_WORDS, q):
        measure = "max"
    elif find(MIN_WORDS, q):
        measure = "min"
    find(AMOUNT_WORDS, q)
    return {"steps": [rows, {"op": "aggregate", "name": "answer", "source": "rows",
                             "measure": measure}]}  # fmt: skip


def _list(
    q: str, raw: str, names: Iterable[str], aliases: Mapping[str, str] | None = None
) -> dict[str, Any] | None:
    listing = re.search(r"\b(list|show)\b", q) and re.search(
        r"\b(purchases|transactions|orders|payments|achats|commandes)\b", q
    )
    # "the 3 largest", never "over $40 last month" (40 is the amount, "last" the period's)
    several = re.search(rf"\b{NUM} (largest|biggest|smallest|latest|last|plus gros)\b"
                        r"(?! (?:day|week|month|year|jour|semaine|mois|annee)s?\b)", q)  # fmt: skip
    if not (listing or several):
        return None
    find(r"\b(list|show)\b", q)
    find(r"\b(purchases|purchase|transactions|orders|payments|achats|commandes)\b", q)
    period, rest = period_of(q)
    subject = _subject(q, rest, names, aliases)
    if subject is None:
        return None
    category, merchant, instead, closest = subject
    rows = _rows(category, merchant, period, instead_of=instead, closest_to=closest)
    _row_words(q, rows)
    find(r"\b(did i make|i made)\b", q)
    _use_limit(rows, raw)
    order = "latest"
    if find(r"\b(largest|biggest|plus gros)\b", q):
        order = "largest"
    elif find(r"\bsmallest\b", q):
        order = "smallest"
    else:
        find(r"\b(latest|last|recent|most recent)\b", q)
    limit = 20
    if several:
        use(several.group(0))
        limit = _num(several.group(1)) or 20
    else:
        # the numbers left once the period and the amount are taken out ("$1,000", "$40.50",
        # "the last 3 months" never set the number of rows)
        left = re.sub(r"(?<=\d) (?=\d{3}\b)", "", rest)
        found = _amount(raw)
        if found is not None:
            left = re.sub(rf"\b{re.escape(plain(found[1]))}\b", " ", left, count=1)
        for n in re.finditer(rf"\b(?:(?:at most|up to|au plus) )?{NUM}\b", left):
            if n.group(1).isdigit() and int(n.group(1)) <= 200:
                use(n.group(0))
                limit = int(n.group(1))
                break
    return {"steps": [rows, {"op": "list", "name": "answer", "source": "rows", "order": order,
                             "limit": max(1, min(limit, 200))}]}  # fmt: skip


def _count_over(
    q: str, raw: str, names: Iterable[str], aliases: Mapping[str, str] | None = None
) -> dict[str, Any] | None:
    """How many purchases over / under an amount."""
    if not re.search(r"\bhow many\b|\bcombien de\b", q):
        return None
    if dollars_of(raw) is None:
        return None
    find(r"\bhow many( times)?\b|\bcombien de( fois)?\b", q)
    find(r"\b(purchases|purchase|transactions|payments|achats|achat)\b", q)
    period, rest = period_of(q)
    subject = _subject(q, rest, names, aliases)
    if subject is None:
        return None
    category, merchant, instead, closest = subject
    rows = _rows(category, merchant, period, instead_of=instead, closest_to=closest)
    _row_words(q, rows)
    find(r"\b(did i make|i made)\b", q)
    _use_limit(rows, raw)
    if "max_dollars" not in rows and "min_dollars" not in rows:
        rows["min_dollars"] = use_dollars(raw)
    return {"steps": [rows, {"op": "aggregate", "name": "answer", "source": "rows",
                             "measure": "count"}]}  # fmt: skip


def _top(
    q: str, raw: str, names: Iterable[str], aliases: Mapping[str, str] | None = None
) -> dict[str, Any] | None:
    pattern = (
        rf"\btop {NUM}?|\b(biggest|largest|main|principales?|plus grosses?|plus gros) "
        r"(spending )?(categories|categorie|categories de depenses|merchants|"
        r"marchands|commerces)\b|\bwhere did (most of )?my money go\b|"
        r"\bou est alle mon argent\b|\b(merchants|stores) did i spend the most\b"
    )
    if not re.search(pattern, q):
        return None
    find(pattern, q)
    n_match = find(rf"\btop {NUM}\b|\b{NUM} (?:biggest|largest|principales?|top|plus "
                   r"gros|merchants|stores)\b", q)  # fmt: skip
    n = 5
    if n_match:
        n = _num(next(g for g in n_match.groups() if g)) or 5
    if find(r"\b(merchants?|marchands?|commerces?|stores?|shops?)\b", q):
        by = "merchant"
    else:
        by = "category"
        find(r"\b(categories|category|categorie|categories de depenses)\b", q)
    period, _ = period_of(q)
    _direction_words(q, "out")
    find(AMOUNT_WORDS, q)
    find(r"\b(did|was|were|the most|le plus)\b", q)
    return {"steps": [
        _rows(None, None, period),
        {"op": "group", "name": "by_" + by, "source": "rows", "by": by},
        {"op": "top", "name": "answer", "source": "by_" + by, "n": min(n, 25)},
    ]}  # fmt: skip


def _window(q: str) -> dict[str, Any] | None:
    """The end of a forecast window; the next 30 days or the next month is the whole forecast."""
    if find(r"\b(?:(?:over|in|within|during) )?(?:the )?next (30 days|month)\b|"
            r"\b(30|trente) (prochains )?jours\b|\bmois prochain\b", q):  # fmt: skip
        return None
    until = day_of(q)
    if until is None and find(r"\bthis month\b|\bce mois(?: ci)?\b", q):
        until = {"kind": "end_of_month"}
    if until is not None:
        # a deadline: "by the end of the week", "d'ici la fin du mois"
        find(r"\b(before|until|avant|by)\b|\bd ici\b", q)
    return until


BUFFER_WORDS = r"\b(safety buffer|buffer|coussin|marge)\b"


def _forecast(
    q: str, raw: str, names: Iterable[str], aliases: Mapping[str, str] | None = None
) -> dict[str, Any] | None:
    dip = (r"\b(chance|risk|risque|likely|probabilit[ey]|odds|will i (go|dip|fall|drop)"
           r"|am i going to (go|dip)|vais je (passer|tomber))\b")  # fmt: skip
    below = r"\b(below|under|sous|en dessous|negative|overdraft|negatif|dip|short)\b"
    if re.search(dip, q) and re.search(below, q):
        find(dip, q)
        find(r"\b(?:un|une)\b(?= (?:risque|chance|probabilite)\b)", q)  # "un risque de ..."
        find(below, q)
        find(r"\b(dip|fall|drop|passer|tomber|balance|solde|goes|go|going|will|ll|is there|"
             r"y a t il|il y a)\b", q)  # fmt: skip
        step: dict[str, Any] = {"op": "forecast", "name": "answer", "measure": "chance_below"}
        if find(r"\b(zero|0|negative|overdraft|negatif|zero dollars?)\b", q):
            step["below"] = {"dollars": 0}
        else:
            amount = dollars_of(raw)
            if amount:
                step["below"] = {"dollars": use_dollars(raw)}
            else:
                find(BUFFER_WORDS, q)
        until = _window(q)
        if until is not None:
            step["until"] = until
        return {"steps": [step]}
    lowest = r"\b(lowest( point)?|minimum|plus bas|how low)\b"
    if re.search(lowest, q) and re.search(r"\b(balance|solde)\b", q):
        find(lowest, q)
        find(r"\b(balance|solde|get|be|going to be|will be|will|ll|sera)\b", q)
        find(AMOUNT_WORDS, q)
        step = {"op": "forecast", "name": "answer", "measure": "lowest"}
        until = _window(q)
        if until is not None:
            step["until"] = until
        return {"steps": [step]}
    have = r"\b(balance|solde|will i have|have left|aurai)\b"
    if re.search(have, q):
        day = day_of(q)
        if day is None:
            return None
        find(have, q)
        find(r"\b(will|be|going to be|sera|serait|have|left|ll|il me restera|restera)\b", q)
        find(AMOUNT_WORDS, q)
        return {"steps": [{"op": "forecast", "name": "answer", "measure": "balance_on",
                           "on": day}]}  # fmt: skip
    return None


# "Did I go over my budget?" (past or so far, never "am I going to"): spent so far this month
# against the limit (polish batch 2-3).
OVER_SO_FAR = (r"\b(did i go over|have i gone over|am i over|am i already over|did i exceed|"
               r"have i exceeded|est ce que j ai depasse|ai je depasse|j ai depasse|"
               r"est ce que je suis au dessus|suis je au dessus)\b")  # fmt: skip


def _budget(
    q: str, raw: str, names: Iterable[str], aliases: Mapping[str, str] | None = None
) -> dict[str, Any] | None:
    if not find(r"\bbudgets?\b", q):
        return None
    if re.search(AT + r"\w", q):
        # "my budget at Metro": budgets are by category, never by shop, whatever the shop's
        # stored name ("Metro", "Metro Plus", a spelling I joined): never read as the category
        # word in it (review 2-3)
        return None
    after = re.search(r"\b(?:for|on|pour|au|aux|sur)\b (.+)$", q)
    if after and known_merchant(after.group(1), names):
        # "my budget for Metro" / "au Metro" with a shop of that name in my data: budgets are by
        # category, so the shop is never read as the category word in its name (batch 2-4)
        return None
    if find(OVER_SO_FAR, q):
        find(r"\b(this month|ce mois( ci)?|so far|yet|already|deja|jusqu ici)\b", q)
        over: dict[str, Any] = {"op": "budget", "name": "answer", "asks": "over_so_far"}
        category = _category(q)
        if category is not None:
            over["category"] = category
        return {"steps": [over], "language": language_of(q)}
    find(
        r"\b(on track|status|looking|look|go over|going over|going to blow|blow|will i|"
        r"this month|ce mois( ci)?|ou en est|en est|am i going|going|how am i doing|doing)\b",
        q,
    )
    find(AMOUNT_WORDS, q)
    step: dict[str, Any] = {"op": "budget", "name": "answer"}
    category = _category(q)
    if category is not None:
        step["category"] = category
    return {"steps": [step]}


def _safe(
    q: str, raw: str, names: Iterable[str], aliases: Mapping[str, str] | None = None
) -> dict[str, Any] | None:
    if find(r"\bsafe(ly)? to spend\b|\bhow much can i (safely )?spend\b|\bcombien (puis je|"
            r"je peux) depenser\b|\bdepenser sans risque\b", q):  # fmt: skip
        find(r"\b(can|puis|peux)\b", q)
        find(AMOUNT_WORDS, q)
        find(
            r"\b(per day|a day|par jour|until payday|jusqu a la paie|without going (under|below) "
            r"my (safety )?buffer|sans passer sous (mon|le) coussin)\b",
            q,
        )
        return {"steps": [{"op": "safe_to_spend", "name": "answer"}]}
    return None


def _recurring(
    q: str, raw: str, names: Iterable[str], aliases: Mapping[str, str] | None = None
) -> dict[str, Any] | None:
    listing = (r"\b(recurring|regular|repeating) (payments?|bills?|charges?|deposits?)\b|"
               r"\bmy (subscriptions|bills)\b|\bsubscriptions do i have\b|"
               r"\bpaiements? recurrents?\b|\bmes abonnements\b|\bprelevements?\b")  # fmt: skip
    if re.search(listing, q):
        if re.search(r"\b(how much|combien|total)\b", q):
            return None
        find(listing, q)
        direction = "in" if find(r"\b(deposits?|income|revenus?)\b", q) else "out"
        if direction == "in":
            find(r"\b(get|receive|recois)\b", q)
        return {"steps": [{"op": "recurring", "name": "answer", "direction": direction}]}
    when = r"\b(next|when|usually|usual|prochain|quand)\b"
    if re.search(when, q):
        merchant = use_merchant(q, names)
        if merchant is not None:
            find(when, q)
            find(AMOUNT_WORDS, q)  # "how much is it usually": the answer shows its usual amount
            find(
                r"\b(payment|paiement|charge|bill|facture|due|come out|comes out|"
                r"is it|arrive)\b",
                q,
            )
            return {"steps": [{"op": "recurring", "name": "answer", "find": merchant}]}
    return None


SHAPES = (_safe, _budget, _recurring, _forecast, _top, _list, _count_over, _spending)


def _answers(plan: dict[str, Any]) -> bool:
    """Is the plan an answer (not a refusal or a plain ask-back)? Only answers need every word."""
    return not any(s.get("op") in ("cannot_answer", "clarify") for s in plan["steps"])


def parse_question(
    question: str, merchants: Iterable[str] = (), aliases: Mapping[str, str] | None = None
) -> dict[str, Any] | None:
    """A plan as JSON-like data, or None when no shape fits or a word of the question would be
    left out of the answer. `merchants`: the merchant names in my data; `aliases`: the spellings
    I joined to them, as the run matches them (offline only, so they may be used; nothing is
    sent)."""
    q = plain(question)
    names = list(merchants)
    if not q:
        return None
    plan = _parse(q, question, names, aliases)
    if plan is not None:
        _as_written(plan, question)
    return plan


FRENCH = frozenset(
    "combien j ai je depense depenses chez mes mon ma le la les du des au aux est quel quelle "
    "quels quelles mois dernier derniere en pour dans sur semaine annee solde sont fois recu "
    "paye ce cette".split()
)
ENGLISH = frozenset(
    "how much many did i spend spent the my what at on in last month is was were will when "
    "times this year week".split()
)


def language_of(q: str) -> str:
    """ "fr" when the question has more French words than English ones."""
    words = q.split()
    return "fr" if sum(w in FRENCH for w in words) > sum(w in ENGLISH for w in words) else "en"


def _typed_phrase(question: str, phrase: str) -> str:
    """The phrase as I typed it (case and accents kept), for the note; the plain phrase if it is
    not found as whole words."""
    tokens = re.findall(r"[^\W_]+(?:['’][^\W_]+)*", question)
    n = len(phrase.split())
    for i in range(len(tokens) - n + 1):
        if plain(" ".join(tokens[i : i + n])) == phrase:
            return " ".join(tokens[i : i + n])
    return phrase


def _as_written(plan: dict[str, Any], question: str) -> None:
    """A misspelt word in the plan as I typed it, and the question's language for the notes."""
    for step in plan["steps"]:
        period_typo = step.get("period_closest_to")
        if period_typo is not None:
            step["period_closest_to"] = _typed_phrase(question, period_typo)
            plan["language"] = language_of(plain(question))
        closest = step.get("closest_to")
        if closest is not None:
            typed = _typed_phrase(question, closest)
            step["closest_to"] = typed
            if step.get("merchants") == [closest]:
                step["merchants"] = [typed]
            plan["language"] = language_of(plain(question))
        if step.get("about") == "did_you_mean":
            plan["language"] = language_of(plain(question))


PERIOD_SPELLINGS = tuple((w, ("period", w)) for w in PERIOD_TYPO_WORDS)


def _period_typo(q: str, names: list[str]) -> tuple[str, list[str]] | None:
    """The first word that is no word the parser knows but a small typo of a month name or a
    period word ("mnth", "septmber", "septembr"), and what it is close to. Numbers, limit
    words and the words of my merchants' names are never read as one."""
    known = GRAMMAR | NO_TYPO | set(WORD_CATEGORIES) | set(_name_words(plain(n) for n in names))
    shown = re.match(SHOW_ME, q)  # "montre-moi ...": "moi" is the order's, never a typo of "mois"
    for word in q[shown.end() :].split() if shown else q.split():
        if word in known or any(ch.isdigit() for ch in word):
            continue
        found = typos.candidates(word, PERIOD_SPELLINGS)
        if found:
            # one candidate per meaning: "september" and "septembre" are one month, "semaine"
            # and "semaines" one word; the one in the question's language is kept
            french = language_of(q) == "fr"
            meanings: dict[object, str] = {}
            for _, w in sorted(found, key=lambda t: (t[1] in FRENCH_PERIOD) != french):
                meanings.setdefault(_period_meaning(w), w)
            return word, sorted(meanings.values())
    return None


FRENCH_PERIOD = frozenset(
    "janvier fevrier mars avril juin juillet aout septembre octobre novembre decembre mois semaine "
    "semaines "
    "annee annees".split()
)
SINGULAR = {"months": "month", "weeks": "week", "years": "year", "semaines": "semaine",
            "annees": "annee", "mois": "month", "semaine": "week", "annee": "year"}  # fmt: skip


def _period_meaning(word: str) -> object:
    """What a month name or period word means: the month's number, or the English singular."""
    if word in MONTHS:
        return MONTHS[word]
    singular = SINGULAR.get(word, word)
    return SINGULAR.get(singular, singular)


def _parse(
    q: str, question: str, names: list[str], aliases: Mapping[str, str] | None
) -> dict[str, Any] | None:
    if any(re.search(p, q) for p in ADVICE):
        return {"steps": [{"op": "cannot_answer", "reason": "advice"}]}
    if any(re.search(p, q) for p in NOT_IN_DATA):
        return {"steps": [{"op": "cannot_answer", "reason": "not_in_data"}]}
    if any(re.search(p, q) for p in NOT_OFFLINE):
        return None
    checked = plain(re.sub(_THOUSANDS, "", question))
    fix = _period_typo(q, names)
    if fix is None:
        return _shapes(q, question, checked, names, aliases)
    # A misspelt month or period word: read as the word it is close to, and kept only when it
    # ends up in the period of a question about my rows (so the answer can say so).
    word, found = fix
    swap = rf"\b{re.escape(word)}\b"
    plan = _shapes(re.sub(swap, found[0], q, count=1), question,
                   re.sub(swap, found[0], checked, count=1), names, aliases)  # fmt: skip
    rows = [s for s in (plan or {"steps": []})["steps"] if s.get("op") == "rows"]
    if not rows or "period" not in rows[0] or not _in_period(re.sub(swap, found[0], q, count=1),
                                                             found[0]):  # fmt: skip
        return None
    if len(found) > 1:
        return {"steps": [{"op": "clarify", "about": "did_you_mean", "options": found}]}
    rows[0]["period_closest_to"], rows[0]["period_word"] = word, found[0]
    return plan


def _in_period(q: str, word: str) -> bool:
    """Does the period read in `q` use `word`?"""
    used: Counter[str] = Counter()
    token = _USED.set(used)
    try:
        period_of(q)
    finally:
        _USED.reset(token)
    return used[word] > 0


def _shapes(
    q: str, question: str, checked: str, names: list[str], aliases: Mapping[str, str] | None
) -> dict[str, Any] | None:
    """The first shape that fits, if it uses every word of `checked` (the question made plain,
    with a misspelt period word already read)."""
    for shape in SHAPES:
        used: Counter[str] = Counter()
        token, asked = _USED.set(used), _OPTIONS.set(None)
        try:
            find(POLITE, q)
            plan = shape(q, question, names, aliases)
            options = _OPTIONS.get()
        finally:
            _USED.reset(token)
            _OPTIONS.reset(asked)
        if plan is None:
            continue
        if _answers(plan) and unused_words(checked, used):
            return None  # fail closed: part of the question would be left out
        if options:  # a misspelt word close to several names: which one?
            return {"steps": [{"op": "clarify", "about": "did_you_mean", "options": options}]}
        return plan
    return None

"""מנוע כללים בלי מודל ובלי רשת. מאפשר להריץ את ההדגמה בלי מפתח, ומשמש קו בסיס להשוואה ב-evals.

הוא מכיר רק כינויים שבקטלוג, מספרים וכמה תבניות. הוא לא תחליף למודל.
"""
import difflib
import re

from ..schema import ExtractedLine, Extraction, Usage

WORDS = {"אחד": 1, "אחת": 1, "שתיים": 2, "שניים": 2, "שני": 2, "שתי": 2, "שלוש": 3, "שלושה": 3, "ארבע": 4,
         "ארבעה": 4, "חמש": 5, "חמישה": 5, "שש": 6, "שישה": 6, "שבע": 7, "שמונה": 8, "תשע": 9, "עשר": 10,
         "עשרה": 10, "תריסר": 12}
USUAL = re.compile(r"כרגיל+|הרגיל שלנו|כמו פעם קודמת|כמו תמיד")
CANCEL = re.compile(r"תבטל|לבטל|ביטול")
CHANGE = re.compile(r"להזמנה (?:מאתמול|של אתמול|הקודמת)")
WEIGHT = re.compile(r"(\d+)\s*(?:ק\"ג|קילו|קג)")
UNITS = "קרטון קרטונים שק שקים פח פחי פחים ארגז ארגזי ארגזים תבנית תבניות דלי מארז קרטונים של".split()


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"['\"׳״]", "", s.lower())).strip()


class OfflineExtractor:
    name = "offline"

    def extract(self, text: str, catalog: dict, history: list[dict[str, int]]) -> tuple[Extraction, Usage]:
        usual = bool(USUAL.search(text))
        body = USUAL.sub(" ", text)
        known = {sku for order in history for sku in order}
        excluded, lines = [], []
        for part in re.split(r"[,\n.+:?]|\sבלי\s|(?=תוסיפ|תוסיף)", self._mark(body)):
            removing = part.startswith("§")
            found = self._products(part.lstrip("§"), catalog, known)
            if removing:
                excluded += [f["sku"] for f in found]
            else:
                lines += self._with_quantities(part, found, usual)
                left = re.search(r"(?<![\d%])(\d+)\s+\S*[^\W\d_]{2,}|[^\W\d_]{2,}\s+(\d+)\b", part)
                if left and not found:  # יש כמות אבל המוצר לא זוהה: מציגים, לא בולעים
                    lines.append(ExtractedLine(raw=part.strip(), sku=None, qty=int(left.group(1) or left.group(2)),
                                               action="set", sure=False, why="המוצר לא זוהה.", alternatives=[]))
        if CANCEL.search(text):
            intent = "cancel"
        elif CHANGE.search(text):
            intent = "change"
        elif lines or usual:
            intent = "order"
        else:
            intent = "question" if "?" in text else "other"
        note = "יש שאלה בהודעה, כדאי לקרוא אותה עד הסוף." if "?" in text and intent == "order" else ""
        return Extraction(intent=intent, uses_usual=usual, exclude=excluded, lines=lines, note=note), Usage()

    @staticmethod
    def _mark(body: str) -> str:
        return re.sub(r"(?:^|(?<=[\s,]))ו?בלי ", ",§", body)

    def _products(self, part: str, catalog: dict, known: set[str]) -> list[dict]:
        words = [(m.start(), m.end(), norm(m.group())) for m in re.finditer(r"[^\s\d()\-]+(?:-[^\s\d]+)?", part)]
        names: dict[str, list[str]] = {}
        for sku, p in catalog.items():
            for alias in p["aliases"]:
                names.setdefault(norm(alias), []).append(sku)
        out, i = [], 0
        while i < len(words):
            hit = None
            for size in (3, 2, 1):
                chunk = " ".join(w[2] for w in words[i:i + size])
                if i + size > len(words):
                    continue
                for candidate, exact in self._spellings(chunk, names):
                    hit = dict(start=words[i][0], end=words[i + size - 1][1], raw=part[words[i][0]:words[i + size - 1][1]],
                               exact=exact, size=size, **self._choose(candidate, names[candidate], catalog, known))
                    break
                if hit:
                    break
            if hit:
                out.append(hit)
                i += hit["size"]
            else:
                i += 1
        return out

    @staticmethod
    def _spellings(chunk: str, names: dict):
        if chunk in names:
            yield chunk, True
        for prefix in ("ו", "ה", "ב", "של "):
            if chunk.startswith(prefix) and chunk[len(prefix):] in names:
                yield chunk[len(prefix):], True
        if len(chunk) >= 4 and chunk not in UNITS:
            for close in difflib.get_close_matches(chunk, names, n=1, cutoff=0.84):
                yield close, False

    @staticmethod
    def _choose(alias: str, skus: list[str], catalog: dict, known: set[str]) -> dict:
        """שם כללי שמתאים לכמה מוצרים מוכרע לפי מה שהלקוח כבר הזמין."""
        family = [s for s, p in catalog.items() if alias.split()[0] in norm(p["name"]).split()]
        bought = [s for s in family if s in known]
        if skus[0] in known or " " in alias or not family:
            return dict(sku=skus[0], sure=True, alternatives=[])
        if len(bought) == 1:
            return dict(sku=bought[0], sure=True, alternatives=[])
        others = [s for s in family if s != skus[0]]
        return dict(sku=skus[0], sure=not others, alternatives=others[:4])

    @staticmethod
    def _with_quantities(part: str, found: list[dict], usual: bool) -> list[ExtractedLine]:
        weights = [m.span() for m in WEIGHT.finditer(part)]
        numbers = [(m.start(), int(m.group())) for m in re.finditer(r"(?<![\d%])\d+(?![\d%])", part)]
        numbers += [(m.start(), WORDS[m.group(1)]) for m in re.finditer(r"(?:(?<=\s)|^)ו?(" + "|".join(WORDS) + r")(?=\s|$)", part)]
        numbers.sort()
        before = bool(numbers and found and numbers[0][0] < found[0]["start"])
        out = []
        for i, f in enumerate(found):
            low = found[i - 1]["end"] if i and before else (0 if before else f["end"])
            high = f["start"] if before else (found[i + 1]["start"] if i + 1 < len(found) else len(part))
            mine = [n for n in numbers if low <= n[0] < high]
            qty = mine[-1][1] if mine else None
            sure, why = f["sure"] and f["exact"], "" if f["sure"] and f["exact"] else "השם לא חד-משמעי."
            if any(low <= a < high for a, _ in weights):
                qty, sure, why = None, False, "הכמות נכתבה במשקל, צריך להמיר ליחידות."
            add = usual and bool(re.search(r"תוסיפ|תוסיף|עוד", part))
            out.append(ExtractedLine(raw=part[min([f["start"], *[n[0] for n in mine]]):f["end"]].strip(" ו-") or f["raw"],
                                     sku=f["sku"], qty=qty, action="add" if add else "set", sure=sure, why=why,
                                     alternatives=f["alternatives"]))
        return out

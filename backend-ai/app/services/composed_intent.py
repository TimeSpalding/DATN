import re
import unicodedata
from dataclasses import dataclass, field


ATTRIBUTES = ("category", "style", "color", "pattern", "material", "sleeve", "neckline", "gender")
_KEEP_FIELDS = {
    "category": ("loại", "kiểu", "phom"),
    "style": ("phong cách", "style"),
    "color": ("màu", "color", "colour"),
    "pattern": ("họa tiết", "hoa văn", "pattern"),
    "material": ("chất liệu", "chất vải", "material", "fabric"),
    "sleeve": ("tay áo", "độ dài tay", "sleeves"),
    "neckline": ("cổ áo", "neckline", "collar"),
    "gender": ("giới tính", "gender"),
}
_CLAUSE_BOUNDARY = re.compile(
    r"(?<!\w)(?:(?P<keep>giữ(?: nguyên)?|giu(?: nguyen)?|keep|retain)"
    r"|(?P<change>đổi(?: sang| thành)?|doi(?: sang| thanh)?|chuyển sang|thay bằng|thay vào đó|nhưng|mà(?: là)?|change(?: to)?|switch to)"
    r"|(?P<exclude>loại bỏ|bỏ|tránh|without|avoid|remove|"
    r"không(?: có)?(?! (?:có )?cổ\b)|khong(?: co)?(?! (?:co )?co\b)))(?!\w)"
    r"|(?P<separator>[,;.!?])"
)


def _words(text: str) -> tuple[str, ...]:
    text = unicodedata.normalize("NFC", text).casefold()
    return tuple(re.findall(r"[^\W_]+", text))


def _unaccented(text: str) -> str:
    text = unicodedata.normalize("NFD", text.replace("đ", "d"))
    return "".join(letter for letter in text if not unicodedata.combining(letter))


@dataclass
class ComposedIntent:
    keep: dict[str, list[str]] = field(default_factory=dict)
    change: dict[str, list[str]] = field(default_factory=dict)
    exclude: dict[str, list[str]] = field(default_factory=dict)
    has_exclusion: bool = False

    def target_attributes(self, reference: dict[str, list[str]]) -> dict[str, list[str]]:
        target = reference | self.keep | self.change
        for key, excluded in self.exclude.items():
            allowed = [value for value in target.get(key, []) if value not in excluded]
            if allowed:
                target[key] = allowed
            else:
                target.pop(key, None)
        return target

    def issues(self, metadata: dict) -> list[dict]:
        issues = []
        required = self.keep | self.change
        for key in (required | self.exclude):
            raw = metadata.get(key)
            actual = raw.strip() if isinstance(raw, str) and raw.strip() else None
            normalized = unicodedata.normalize("NFC", actual).casefold() if actual else None
            if normalized is None:
                reason = "unknown"
            elif normalized in self.exclude.get(key, []) or (key in required and normalized not in required[key]):
                reason = "mismatch"
            else:
                continue
            issues.append({"attribute": key, "actual": actual, "reason": reason})
        return issues


class ComposedIntentParser:
    def __init__(self, labels: dict[str, dict[str, str]], aliases: dict[str, dict[str, str]]):
        self.labels = labels
        self.phrases: dict[tuple[str, ...], tuple[str, str]] = {}
        for key in ATTRIBUTES:
            terms = {value: value for value in labels[key].values()}
            terms.update(labels[key])
            terms.update(aliases.get(key, {}))
            if key == "color":
                terms["xanh rêu"] = "xanh lá"
            if key == "material":
                terms["lanh"] = "vải lanh"
            if key == "neckline":
                terms.update({"không có cổ": "không cổ", "khong co co": "không cổ"})
            for phrase, value in terms.items():
                self.phrases[_words(phrase)] = (key, value)
                self.phrases.setdefault(_words(_unaccented(phrase.casefold())), (key, value))
        self.max_words = max(map(len, self.phrases))

    def _extract(self, text: str) -> dict[str, list[str]]:
        tokens = _words(text)
        attributes: dict[str, list[str]] = {}
        start = 0
        while start < len(tokens):
            for end in range(min(len(tokens), start + self.max_words), start, -1):
                phrase = self.phrases.get(tokens[start:end])
                if phrase:
                    key, value = phrase
                    values = attributes.setdefault(key, [])
                    if value not in values:
                        values.append(value)
                    start = end
                    break
            else:
                start += 1
        return attributes

    def parse(self, text: str, reference: dict[str, str]) -> ComposedIntent:
        text = " ".join(unicodedata.normalize("NFC", text).casefold().split())
        intent = ComposedIntent()
        operation = "change"
        start = 0
        for boundary in _CLAUSE_BOUNDARY.finditer(text):
            self._add_clause(intent, operation, text[start:boundary.start()], reference)
            operation = boundary.lastgroup or "change"
            if operation == "separator":
                operation = "change"
            intent.has_exclusion |= operation == "exclude"
            start = boundary.end()
        self._add_clause(intent, operation, text[start:], reference)
        return intent

    def _add_clause(self, intent: ComposedIntent, operation: str, text: str, reference: dict[str, str]) -> None:
        attributes = self._extract(text)
        if operation == "keep":
            phrase = f" {' '.join(_words(_unaccented(text)))} "
            for key, aliases in _KEEP_FIELDS.items():
                if key in reference and key not in attributes and any(
                    f" {_unaccented(alias)} " in phrase for alias in aliases
                ):
                    attributes[key] = [reference[key]]
        elif operation == "exclude" and "pattern" not in attributes:
            if _words(_unaccented(text)) in {("hoa", "tiet"), ("hoa", "van"), ("pattern",), ("patterns",)}:
                attributes["pattern"] = [value for value in self.labels["pattern"].values() if value != "trơn"]
        elif operation == "change" and "category" not in attributes:
            first_word = next(iter(_words(text)), "")
            category_types = {"ao": "áo", "quan": "quần", "giay": "giày", "tui": "túi", "mu": "mũ"}
            broad = category_types.get(_unaccented(first_word))
            if broad and not (reference.get("category") or "").startswith(broad):
                attributes["category"] = [
                    value for value in self.labels["category"].values() if value.startswith(broad)
                ]

        for key, values in attributes.items():
            if operation == "exclude":
                excluded = intent.exclude.setdefault(key, [])
                excluded.extend(value for value in values if value not in excluded)
                for positive in (intent.keep, intent.change):
                    remaining = [value for value in positive.get(key, []) if value not in excluded]
                    if remaining:
                        positive[key] = remaining
                    else:
                        positive.pop(key, None)
            else:
                target, other = (intent.keep, intent.change) if operation == "keep" else (intent.change, intent.keep)
                other.pop(key, None)
                target[key] = values
                if key in intent.exclude:
                    intent.exclude[key] = [value for value in intent.exclude[key] if value not in values]
                    if not intent.exclude[key]:
                        intent.exclude.pop(key)


def rank_candidates(
    scores: dict[int, float], metadata: dict[int, dict], target: dict[str, list[str]], intent: ComposedIntent
) -> list[tuple[int, float, list[dict]]]:
    if not metadata:
        return []

    min_score = min(scores[image_id] for image_id in metadata)
    max_score = max(scores[image_id] for image_id in metadata)
    score_range = max_score - min_score or 1e-6
    required = intent.keep | intent.change
    weights = {key: 3.0 if key in required else 2.0 if key == "category" else 1.0 for key in target}
    total_weight = sum(weights.values())

    ranked = []
    for image_id, attributes in metadata.items():
        matched_weight = 0.0
        for key, values in target.items():
            actual = attributes.get(key)
            if isinstance(actual, str) and unicodedata.normalize("NFC", actual.strip()).casefold() in values:
                matched_weight += weights[key]
        overlap = matched_weight / total_weight if total_weight else 0.0
        cosine = (scores[image_id] - min_score) / score_range
        score = 0.35 * cosine + 0.65 * overlap
        ranked.append((image_id, score, intent.issues(attributes)))

    ranked.sort(key=lambda item: (
        len(item[2]), sum(issue["reason"] == "mismatch" for issue in item[2]), -item[1], item[0]
    ))
    return ranked

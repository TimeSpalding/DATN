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
    r"|(?P<change>đổi(?: sang| thành)?|doi(?: sang| thanh)?|chuyển sang|thay bằng|thay vào đó|nhưng|mà(?: là)?"
    r"|change(?: to)?|switch to|(?:rồi|roi|và|va) (?:thêm|them|bổ sung|bo sung)|(?:and|then) add)"
    r"|(?P<exclude>loại bỏ|bỏ|tránh|without|avoid|remove|"
    r"không(?: có)?(?! (?:có )?cổ\b)|khong(?: co)?(?! (?:co )?co\b)))(?!\w)"
    r"|(?P<separator>[;.!?]|,(?!\s*(?:hoặc|hoac|hay|or)\b))"
)
_ALTERNATIVE = re.compile(r"(?:,\s*)?\b(?:hoặc|hoac|hay|or)\b")
_COLOR_REQUEST = re.compile(r"\b(?:màu|colou?r)\b|\bmau\s+(?=xanh\b|neon\b|pastel\b)")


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
    unverified_clauses: list[str] = field(default_factory=list)
    alternatives: list[dict[str, list[str]]] = field(default_factory=list)
    keep_shape: bool = False

    def requested_attributes(self) -> dict[str, list[str]]:
        """Combine values for the embedding prompt, keeping exact clauses separate."""
        requested = self.keep | self.change
        for option in self.alternatives:
            for key, values in option.items():
                if key not in self.keep and key not in self.change:
                    requested[key] = list(dict.fromkeys([*requested.get(key, []), *values]))
        return requested

    def target_attributes(self, reference: dict[str, list[str]]) -> dict[str, list[str]]:
        target = reference | self.requested_attributes()
        for key, excluded in self.exclude.items():
            allowed = [value for value in target.get(key, []) if value not in excluded]
            if allowed:
                target[key] = allowed
            else:
                target.pop(key, None)
        return target

    def issues(self, metadata: dict) -> list[dict]:
        required = self.keep | self.change
        shared_issues = self._issues(metadata, required, self.exclude)
        if not self.alternatives:
            return shared_issues

        closest = min(
            (self._issues(metadata, option, {}) for option in self.alternatives),
            key=lambda issues: (len(issues), sum(issue["reason"] == "mismatch" for issue in issues)),
        )
        for issue in closest:
            if issue not in shared_issues:
                shared_issues.append(issue)
        return shared_issues

    @staticmethod
    def _issues(metadata: dict, required: dict, excluded: dict) -> list[dict]:
        issues = []
        for key in (required | excluded):
            raw = metadata.get(key)
            actual = raw.strip() if isinstance(raw, str) and raw.strip() else None
            normalized = unicodedata.normalize("NFC", actual).casefold() if actual else None
            if normalized is None:
                reason = "unknown"
            elif normalized in excluded.get(key, []) or (key in required and normalized not in required[key]):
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
        explicit_operation = False
        start = 0
        for boundary in _CLAUSE_BOUNDARY.finditer(text):
            self._add_clause(intent, operation, text[start:boundary.start()], reference, explicit_operation)
            operation = boundary.lastgroup or "change"
            explicit_operation = operation != "separator"
            if operation == "separator":
                operation = "change"
            intent.has_exclusion |= operation == "exclude"
            start = boundary.end()
        self._add_clause(intent, operation, text[start:], reference, explicit_operation)
        return intent

    def _add_clause(
        self, intent: ComposedIntent, operation: str, text: str, reference: dict[str, str], explicit: bool
    ) -> None:
        attributes = self._extract(text)
        if operation == "keep":
            words = _words(_unaccented(text))
            intent.keep_shape |= any(word in {"kieu", "phom", "form"} for word in words)
            phrase = f" {' '.join(words)} "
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

        alternatives = _ALTERNATIVE.split(text)
        unsupported_alternatives = False
        grouped = False
        if len(alternatives) > 1:
            choices = [self._extract(choice) for choice in alternatives]
            options = [
                {key: values for key, values in choice.items() if key != "category"}
                for choice in choices
            ]
            categories = [choice.get("category") for choice in choices]
            shared_category = categories[0]
            # A category mentioned before the first option applies to all options.
            grouped = (
                operation != "exclude" and not intent.alternatives
                and all(category is None or category == shared_category for category in categories)
                and len(options[0]) > 1
                and all(option.keys() == options[0].keys() for option in options)
                and all(len(values) == 1 for option in options for values in option.values())
            )
            if grouped:
                intent.alternatives = options
                attributes = {key: values for key, values in attributes.items() if key not in options[0]}
            # Earlier attributes can be shared by all choices: "áo sơ mi đen hoặc trắng".
            choice_field = next(reversed(choices[0]), None)
            unsupported_alternatives = not grouped and (choice_field is None or any(
                tuple(choice) != (choice_field,) for choice in choices[1:]
            ))
        unrecognized_color = (
            "color" not in attributes
            and not (grouped and "color" in options[0])
            and _COLOR_REQUEST.search(text)
        )
        if unsupported_alternatives or unrecognized_color or (
            explicit and not attributes and _words(text) and not grouped
        ):
            intent.unverified_clauses.append(text.strip())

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
    required = intent.requested_attributes()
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

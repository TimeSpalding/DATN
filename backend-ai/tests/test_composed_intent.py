import unittest

from app.services.composed_intent import ComposedIntentParser, rank_candidates


class ComposedIntentTests(unittest.TestCase):
    def setUp(self):
        self.parser = ComposedIntentParser(
            labels={
                "category": {"Shirt": "áo sơ mi", "Jeans": "quần jean"},
                "style": {"Formal": "trang trọng", "Casual": "thường ngày"},
                "color": {"Black": "đen", "Blue": "xanh dương", "White": "trắng"},
                "pattern": {"Solid": "trơn", "Striped": "sọc", "Plaid": "caro"},
                "material": {"Cotton": "cotton", "Linen": "vải lanh"},
                "sleeve": {"Long sleeve": "dài tay", "Short sleeve": "ngắn tay"},
                "neckline": {"Collared": "có cổ", "Collarless": "không cổ"},
                "gender": {"Mens": "nam"},
            },
            aliases={"sleeve": {"tay dài": "dài tay", "tay ngắn": "ngắn tay"}},
        )
        self.reference = {
            "category": "áo sơ mi", "color": "trắng", "pattern": "sọc", "sleeve": "dài tay",
        }

    def test_keep_type_and_change_color(self):
        intent = self.parser.parse("Giữ kiểu áo, đổi sang đen", self.reference)

        self.assertEqual(intent.keep, {"category": ["áo sơ mi"]})
        self.assertEqual(intent.change, {"color": ["đen"]})

    def test_remove_pattern_and_keep_sleeve(self):
        intent = self.parser.parse("Bỏ sọc, giữ tay dài", self.reference)
        target = intent.target_attributes({key: [value] for key, value in self.reference.items()})

        self.assertEqual(intent.exclude, {"pattern": ["sọc"]})
        self.assertEqual(intent.keep, {"sleeve": ["dài tay"]})
        self.assertNotIn("pattern", target)

    def test_color_alternatives_and_english_material(self):
        intent = self.parser.parse("Đổi sang đen hoặc xanh dương, chất linen", self.reference)

        self.assertEqual(intent.change, {"color": ["đen", "xanh dương"], "material": ["vải lanh"]})
        self.assertEqual(intent.issues({"color": "Xanh dương", "material": "vải lanh"}), [])

    def test_negative_clause_and_positive_replacement(self):
        intent = self.parser.parse("khong soc và không đen mà trắng", self.reference)

        self.assertEqual(intent.exclude, {"pattern": ["sọc"], "color": ["đen"]})
        self.assertEqual(intent.change, {"color": ["trắng"]})

    def test_later_change_overrides_a_description_of_the_reference(self):
        intent = self.parser.parse("Áo sơ mi trắng giống mẫu nhưng màu đen", self.reference)

        self.assertEqual(intent.change, {"category": ["áo sơ mi"], "color": ["đen"]})

    def test_collarless_is_an_attribute(self):
        intent = self.parser.parse("Đổi sang áo không có cổ", self.reference)

        self.assertEqual(intent.change, {"neckline": ["không cổ"]})
        self.assertEqual(intent.exclude, {})

    def test_confirmed_edit_ranks_above_unknown_and_conflicting_attributes(self):
        intent = self.parser.parse("Bỏ sọc, giữ tay dài", self.reference)
        scores = {1: 0.95, 2: 0.91, 3: 0.88, 4: 0.82}
        candidates = {
            1: {"pattern": "sọc", "sleeve": "dài tay"},
            2: {"sleeve": "dài tay"},
            3: {"pattern": "trơn", "sleeve": "ngắn tay"},
            4: {"pattern": "caro", "sleeve": "dài tay"},
        }

        ranked = rank_candidates(scores, candidates, intent.target_attributes({}), intent)

        self.assertEqual([image_id for image_id, _, _ in ranked[:2]], [4, 2])
        self.assertEqual(ranked[0][2], [])
        self.assertEqual(ranked[1][2], [{"attribute": "pattern", "actual": None, "reason": "unknown"}])
        self.assertEqual(intent.issues(candidates[3]), [
            {"attribute": "sleeve", "actual": "ngắn tay", "reason": "mismatch"}
        ])


if __name__ == "__main__":
    unittest.main()

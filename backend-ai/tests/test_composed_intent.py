import unittest

from app.services.composed_intent import ComposedIntentParser, rank_candidates
from app.services.search_pipeline import prefer_reference_structure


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
        self.assertTrue(intent.keep_shape)

    def test_remove_pattern_and_keep_sleeve(self):
        intent = self.parser.parse("Bỏ sọc, giữ tay dài", self.reference)
        target = intent.target_attributes({key: [value] for key, value in self.reference.items()})

        self.assertEqual(intent.exclude, {"pattern": ["sọc"]})
        self.assertEqual(intent.keep, {"sleeve": ["dài tay"]})
        self.assertNotIn("pattern", target)
        self.assertFalse(intent.keep_shape)

    def test_add_pattern_after_excluding_other_pattern(self):
        intent = self.parser.parse("Bỏ sọc rồi thêm họa tiết caro", self.reference)

        self.assertEqual(intent.exclude, {"pattern": ["sọc"]})
        self.assertEqual(intent.change, {"pattern": ["caro"]})
        self.assertEqual(intent.target_attributes({})["pattern"], ["caro"])

    def test_color_alternatives_remain_in_the_same_clause_after_comma(self):
        intent = self.parser.parse("Đổi sang đen, hoặc xanh dương", self.reference)

        self.assertEqual(intent.change, {"color": ["đen", "xanh dương"]})
        self.assertEqual(intent.unverified_clauses, [])

    def test_unrecognized_edit_is_reported_even_when_a_keep_clause_matches(self):
        intent = self.parser.parse("Giữ áo sơ mi, đổi sang xanh đậm", self.reference)

        self.assertEqual(intent.keep, {"category": ["áo sơ mi"]})
        self.assertEqual(intent.change, {})
        self.assertEqual(intent.unverified_clauses, ["xanh đậm"])

    def test_recognized_category_does_not_hide_an_unknown_color(self):
        for query in ("Đổi sang áo sơ mi màu xanh đậm", "doi sang ao so mi mau xanh dam"):
            with self.subTest(query=query):
                intent = self.parser.parse(query, self.reference)
                self.assertEqual(intent.change, {"category": ["áo sơ mi"]})
                self.assertEqual(len(intent.unverified_clauses), 1)
        self.assertEqual(self.parser.parse("Đổi sang áo sơ mi màu trắng", self.reference).unverified_clauses, [])

    def test_or_requires_both_alternatives_to_be_supported_on_the_same_attribute(self):
        for query in ("Đổi sang đen hoặc xanh đậm", "Đổi sang đen hoặc tay dài"):
            with self.subTest(query=query):
                intent = self.parser.parse(query, self.reference)
                self.assertEqual(len(intent.unverified_clauses), 1)

    def test_or_shares_a_category_stated_before_the_color_choices(self):
        intent = self.parser.parse("Đổi sang áo sơ mi đen hoặc trắng", self.reference)

        self.assertEqual(intent.change, {"category": ["áo sơ mi"], "color": ["đen", "trắng"]})
        self.assertEqual(intent.unverified_clauses, [])

    def test_paired_color_and_sleeve_options_do_not_mix(self):
        intent = self.parser.parse("Đổi sang áo sơ mi đen tay dài hoặc trắng tay ngắn", self.reference)

        self.assertEqual(intent.change, {"category": ["áo sơ mi"]})
        self.assertEqual(intent.unverified_clauses, [])
        self.assertEqual(intent.alternatives, [
            {"color": ["đen"], "sleeve": ["dài tay"]},
            {"color": ["trắng"], "sleeve": ["ngắn tay"]},
        ])
        for color, good, wrong in (("đen", "dài tay", "ngắn tay"), ("trắng", "ngắn tay", "dài tay")):
            with self.subTest(color=color):
                self.assertEqual(intent.issues({"category": "áo sơ mi", "color": color, "sleeve": good}), [])
                self.assertTrue(intent.issues({"category": "áo sơ mi", "color": color, "sleeve": wrong}))
                self.assertTrue(intent.issues({"category": "áo sơ mi", "color": color}))

    def test_paired_options_preserve_shared_exclusions(self):
        intent = self.parser.parse("Giữ áo sơ mi, đổi sang đen tay dài hoặc trắng tay ngắn, bỏ sọc", self.reference)

        self.assertEqual(intent.unverified_clauses, [])
        self.assertEqual(intent.exclude, {"pattern": ["sọc"]})
        self.assertEqual(intent.issues({
            "category": "áo sơ mi", "color": "đen", "sleeve": "dài tay", "pattern": "trơn",
        }), [])
        self.assertTrue(intent.issues({
            "category": "áo sơ mi", "color": "đen", "sleeve": "dài tay", "pattern": "sọc",
        }))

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


class PreferredStructureTests(unittest.TestCase):
    def test_prefers_matching_sleeve_and_neckline_without_replacing_candidates(self):
        reference = {"sleeve": "dài tay", "neckline": "có cổ", "pattern": "sọc"}
        metadata = {
            1: {"sleeve": "ngắn tay", "neckline": "có cổ", "pattern": "trơn"},
            2: {"sleeve": "dài tay", "neckline": "có cổ", "pattern": "trơn"},
            3: {"sleeve": "ngắn tay", "neckline": "có cổ", "pattern": "sọc"},
        }
        ranked = [(1, 0.9), (3, 0.85), (2, 0.8)]
        self.assertEqual(prefer_reference_structure(ranked, reference, metadata), [(2, 0.8), *ranked[:2]])

    def test_keeps_top_five_membership(self):
        reference = {"sleeve": "dài tay", "pattern": "sọc"}
        ranked = [(image_id, 1.0 - image_id / 10) for image_id in range(1, 7)]
        self.assertEqual(prefer_reference_structure(ranked, reference, {6: reference}), ranked)


if __name__ == "__main__":
    unittest.main()

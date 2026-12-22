import pytest

from wearloop import cpe


def test_cost_per_wear_zero_wears_is_none():
    assert cpe.cost_per_wear(89000, 0) is None


def test_cost_per_wear_divides():
    assert cpe.cost_per_wear(90000, 30) == 3000


def test_cost_per_wear_rounds_to_nearest_won():
    assert cpe.cost_per_wear(100000, 3) == 33333


def test_cost_per_wear_rejects_negative_price():
    with pytest.raises(ValueError):
        cpe.cost_per_wear(-1, 3)


def test_cost_per_wear_rejects_negative_wears():
    with pytest.raises(ValueError):
        cpe.cost_per_wear(1000, -2)


def test_cost_per_wear_free_item():
    assert cpe.cost_per_wear(0, 5) == 0


def test_wears_to_target_already_met():
    assert cpe.wears_to_target(10000, 10, 3000) == 0


def test_wears_to_target_needs_more():
    assert cpe.wears_to_target(30000, 4, 3000) == 6


def test_wears_to_target_rounds_up():
    assert cpe.wears_to_target(10000, 0, 3000) == 4


def test_wears_to_target_rejects_bad_target():
    with pytest.raises(ValueError):
        cpe.wears_to_target(1000, 1, 0)


def test_break_even_wears():
    assert cpe.break_even_wears(45000, 3000) == 15


def test_parse_colour_hex():
    assert cpe.parse_colour("#112233") == (0x11, 0x22, 0x33)


def test_parse_colour_hex_without_hash():
    assert cpe.parse_colour("ff0000") == (255, 0, 0)


def test_parse_colour_named():
    assert cpe.parse_colour("navy") == cpe.NAMED_COLOURS["navy"]


def test_parse_colour_inside_text():
    assert cpe.parse_colour("washed black denim") == cpe.NAMED_COLOURS["black"]


def test_parse_colour_unknown():
    assert cpe.parse_colour("glacial") is None


def test_parse_colour_empty():
    assert cpe.parse_colour(None) is None


def test_colour_distance_same():
    assert cpe.colour_distance("black", "black") == 0.0


def test_colour_distance_black_white_is_one():
    assert cpe.colour_distance("black", "white") > 0.85


def test_colour_distance_unknown_is_none():
    assert cpe.colour_distance("glacial", "black") is None


def test_colour_distance_close_colours_are_small():
    assert cpe.colour_distance("grey", "charcoal") < 0.3


def test_tokens_drop_stopwords_and_short_words():
    assert cpe.tokens("the new basic denim jacket") == {"denim", "jacket"}


def test_tokens_keep_korean():
    assert "청자켓" in cpe.tokens("빈티지 청자켓")


def test_keyword_overlap_partial():
    assert cpe.keyword_overlap("washed denim jacket", "crop denim jacket") == pytest.approx(2 / 4)


def test_keyword_overlap_empty():
    assert cpe.keyword_overlap("", "denim jacket") == 0.0


def _item(**kwargs):
    base = {"id": "item_1", "name": "washed denim jacket", "category": "outer", "colour": "blue", "price": 89000, "wears": 12}
    base.update(kwargs)
    return base


def test_overlap_same_category_same_colour_same_name_is_high():
    score, reasons = cpe.overlap_score(
        {"name": "washed denim jacket", "category": "outer", "colour": "blue"}, _item()
    )
    assert score >= 0.95
    assert any("same category" in r for r in reasons)


def test_overlap_different_category_is_low():
    score, _ = cpe.overlap_score({"name": "leather belt", "category": "accessory", "colour": "brown"}, _item())
    assert score < 0.3


def test_overlap_category_only():
    score, reasons = cpe.overlap_score({"name": "rain shell", "category": "outer", "colour": "red"}, _item())
    assert 0.45 <= score < 0.6
    assert reasons


def test_find_overlaps_sorted_by_score():
    items = [
        _item(id="a", name="washed denim jacket", colour="blue"),
        _item(id="b", name="denim jacket", colour="navy"),
        _item(id="c", name="wool coat", category="outer", colour="black"),
    ]
    found = cpe.find_overlaps({"name": "cropped denim jacket", "category": "outer", "colour": "blue"}, items)
    assert [o.item_id for o in found][0] == "a"
    scores = [o.score for o in found]
    assert scores == sorted(scores, reverse=True)


def test_find_overlaps_threshold_can_exclude_everything():
    items = [_item(id="c", name="wool coat", category="outer", colour="black")]
    assert cpe.find_overlaps({"name": "silk scarf", "category": "accessory", "colour": "pink"}, items) == []


def test_purchase_verdict_wait_when_overlap():
    overlap = cpe.Overlap("item_1", "washed denim jacket", 0.95, ["same category"])
    verdict = cpe.purchase_verdict(120000, [overlap])
    assert verdict["decision"] == "wait"
    assert "washed denim jacket" in verdict["headline"]
    assert verdict["break_even_wears"] == 40


def test_purchase_verdict_buy_when_clear():
    verdict = cpe.purchase_verdict(60000, [])
    assert verdict["decision"] == "buy"
    assert verdict["break_even_wears"] == 20


def test_wardrobe_value_average():
    items = [
        {"price": 90000, "wears": 30},
        {"price": 30000, "wears": 10},
    ]
    summary = cpe.wardrobe_value(items)
    assert summary["total_price"] == 120000
    assert summary["total_wears"] == 40
    assert summary["average_cost_per_wear"] == 3000


def test_wardrobe_value_counts_under_used():
    items = [{"price": 60000, "wears": 1}, {"price": 30000, "wears": 30}]
    assert cpe.wardrobe_value(items)["under_used"] == 1


def test_wardrobe_value_without_wears():
    assert cpe.wardrobe_value([{"price": 10000, "wears": 0}])["average_cost_per_wear"] is None


def test_rank_looks_prefers_approved():
    looks = [
        {"status": "success", "approved": False, "cost_per_wear": 1000},
        {"status": "success", "approved": True, "cost_per_wear": 9000},
    ]
    assert cpe.rank_looks(looks)[0]["approved"] is True


def test_rank_looks_prefers_success_over_failed():
    looks = [
        {"status": "failed", "approved": False, "cost_per_wear": 0},
        {"status": "success", "approved": False, "cost_per_wear": 5000},
    ]
    assert cpe.rank_looks(looks)[0]["status"] == "success"


def test_rank_looks_breaks_ties_by_cost_per_wear():
    looks = [
        {"status": "success", "approved": True, "cost_per_wear": 8000},
        {"status": "success", "approved": True, "cost_per_wear": 2000},
    ]
    assert cpe.rank_looks(looks)[0]["cost_per_wear"] == 2000


def test_slug_handles_korean_and_spaces():
    assert cpe.slug("Washed Denim Jacket") == "washed-denim-jacket"
    assert cpe.slug("빈티지 청자켓") == "빈티지-청자켓"


def test_slug_never_empty():
    assert cpe.slug("!!!") == "item"

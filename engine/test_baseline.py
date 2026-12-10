#!/usr/bin/env python3
"""Regression: incomplete metrics remain unknown; business goals are not overridden."""
from baseline import compute_baselines, recommend_northstar
posts = [{"view_count":5000,"like_count":200,"favorite_count":180,"share_count":20,"comment_count":20} for _ in range(30)]
b = compute_baselines(posts)
assert b["收藏率(藏/赞)"] == .9
assert b["完播率"] is None and b["_后台指标缺失"]
rec, notes = recommend_northstar(b, "涨粉")
assert rec == ["涨粉率", "完播率"]
assert any("不能证明" in note for note in notes)
assert recommend_northstar(b, None)[0] == []
print("✅ 基线回归通过：缺数据不填零，商业目标不被藏赞比替代。")

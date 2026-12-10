#!/usr/bin/env python3
"""
北极星基线反推 —— onboarding Step2A 的核心逻辑。
拉创作者自己近 N 条数据 → 算真实基线 → 按用户商业目标建议指标。

分两层(同 review.py 的设计):
  · 取数      = 平台适配器(复用现成通道,见文件尾 fetch_posts),不重造轮子。
  · 算基线+目标建议 = 纯逻辑(本文件主体),喂一组 posts 就能算,可离线测。

历史数据用于描述表现，不能替用户决定商业目标。
"""
import json
import statistics
import sys
from judge import METRIC_REGISTRY, ratio, number


# 商业目标 → 默认北极星(对齐 profiles/_schema/北极星枚举.md)
GOAL_DEFAULT = {
    "涨粉":   ["涨粉率", "完播率"],
    "带货":   ["GMV/客单", "完播率", "收藏率"],
    "导私域": ["加微率", "完播率"],
    "立人设": ["涨粉率", "互动率", "完播率"],
    "接广":   ["涨粉率", "互动率", "完播率"],
    "干货":   ["收藏率", "完播率", "涨粉率"],
}
# 同义词兜底:用户随口说"卖货""粉丝"也能对上;全不中返回 None 走数据信号
GOAL_ALIAS = {
    "涨粉": ["涨粉", "粉丝", "起号", "做大"],
    "带货": ["带货", "卖货", "卖东西", "电商", "gmv", "成交", "橱窗"],
    "导私域": ["私域", "导私", "加微", "微信", "社群", "咨询"],
    "立人设": ["人设", "ip", "个人品牌", "影响力"],
    "接广": ["接广", "广告", "商单", "恰饭"],
    "干货": ["干货", "工具", "教程", "知识", "收藏"],
}


def normalize_goal(stated):
    """自由文本 → 标准目标 key;不中返回 None(交给数据信号)。"""
    if not stated:
        return None
    if stated in GOAL_DEFAULT:
        return stated
    low = stated.lower()
    for key, words in GOAL_ALIAS.items():
        if any(w in low for w in words):
            return key
    return None


def _med(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 4) if xs else None


def compute_baselines(posts):
    """posts: [{view_count,like_count,favorite_count,comment_count,share_count,
               subscribe_count?,completion_rate?}] → 各指标中位数基线。
    公开数据(对标/TikHub)只有 view/like/fav/comment/share;
    完播率/涨粉率是后台口径,只有自己账号(cookie)才有 → 缺则为 None。"""
    def med_metric(name):
        return _med([METRIC_REGISTRY[name](p) for p in posts])
    sub, comp = med_metric("涨粉率"), med_metric("完播率")
    return {
        "n": len(posts),
        "收藏率(藏/赞)": med_metric("收藏率"),
        "涨粉率(涨粉/千播)": sub,
        "完播率": comp,
        "互动率": med_metric("互动率"),
        "转赞(转/赞)": _med([ratio(p.get("share_count"), p.get("like_count")) for p in posts]),
        "_后台指标缺失": sub is None or comp is None,
    }


def recommend_northstar(baselines, stated_goal=None):
    """Business goals select metrics; descriptive ratios cannot override intent."""
    goal = normalize_goal(stated_goal)
    notes = []
    fl = number(baselines.get("收藏率(藏/赞)"))
    if fl is not None:
        notes.append(f"藏赞比中位数 {fl}：仅描述收藏相对点赞，不能证明受众精准、付费意愿或替代商业目标。")
    if baselines.get("_后台指标缺失"):
        notes.append("完播率/涨粉率基线不完整，缺失项待补；不以零代替。")
    if goal:
        rec = GOAL_DEFAULT[goal][:]
        notes.append(f"按你明确的目标「{stated_goal}」建议 {rec}；阈值结合可比历史数据，由你确认。")
    else:
        rec = []
        notes.append("商业目标待确认：涨粉/带货/导私域/立人设/接广/干货；不由藏赞比替你选目标。")
    return rec, notes


def fetch_posts(account, platform, n=30):
    """取数适配器(平台特定)。抖音自己账号走 engine/fetch/pull.py(自动cookie,含完播/涨粉);
    对标/公开(小红书/抖音)走 blogger-distiller 的 TikHub 采集(需 token)。
    其他平台暂无适配 → 用户手动贴数据。返回 posts list 喂给 compute_baselines。"""
    raise NotImplementedError("抖音用 engine/fetch/pull.py onboarding {id};其他平台手动喂数据")


if __name__ == "__main__":
    goal = sys.argv[1] if len(sys.argv) > 1 else None
    posts = json.loads(sys.stdin.read())
    b = compute_baselines(posts)
    rec, notes = recommend_northstar(b, goal)
    print("基线:")
    for k, v in b.items():
        if not k.startswith("_"):
            print(f"  {k}: {v}")
    print(f"\n反推北极星: {rec}")
    for n in notes:
        print(f"  · {n}")

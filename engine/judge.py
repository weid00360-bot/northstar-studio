#!/usr/bin/env python3
"""Profile-driven metrics. Missing values are unknown, never zero."""
import json
import math
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path


def number(value, maximum=None):
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        value = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    if not math.isfinite(value) or value < 0 or (maximum is not None and value > maximum):
        return None
    return value


def ratio(a, b, scale=1):
    a, b = number(a), number(b)
    return a / b * scale if a is not None and b is not None and b > 0 else None


def interaction(raw):
    values = [number(raw.get(k)) for k in ('like_count', 'comment_count', 'share_count')]
    return ratio(sum(values), raw.get('view_count')) if all(v is not None for v in values) else None


METRIC_REGISTRY = {
    '涨粉率': lambda r: ratio(r.get('subscribe_count'), r.get('view_count'), 1000),
    '完播率': lambda r: number(r.get('completion_rate'), 1),
    '收藏率': lambda r: ratio(r.get('favorite_count'), r.get('like_count')),
    'GMV/客单': lambda r: number(r.get('gmv')),  # legacy key: GMV, NOT average order value
    '加微率': lambda r: ratio(r.get('wechat_add'), r.get('view_count')),
    '互动率': interaction,
}
METRIC_UNITS = {'涨粉率': '粉/千播', '完播率': '%', '收藏率': '藏/赞',
                'GMV/客单': 'GMV（原始币种，非客单价）', '加微率': '%', '互动率': '%'}


def format_metric(name, value):
    if value is None:
        return '待补数据'
    if METRIC_UNITS.get(name) == '%':
        return f'{value:.2%}'
    return f'{value:.4g}'


def timestamp(value):
    """ISO with offset, epoch seconds/ms, or Douyin's China-local display time."""
    if value is None or isinstance(value, bool):
        return None
    n = number(value)
    if n is not None:
        n = n / 1000 if n > 100_000_000_000 else n
        return n if 0 < n < 253402300800 else None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        except ValueError:
            m = re.search(r'(\d{4})年(\d{1,2})月(\d{1,2})日\s*(\d{1,2}):(\d{2})', str(value))
            if not m:
                return None
            try:
                dt = datetime(*map(int, m.groups()), tzinfo=timezone(timedelta(hours=8)))
            except ValueError:
                return None
    if dt.tzinfo is None:
        return None  # ambiguous local time must not silently become mature
    try:
        return dt.timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def parse_threshold(s):
    if s is None:
        return None
    m = re.fullmatch(r'(>=|<=|>|<)?\s*(\d+(?:\.\d+)?)(%)?', str(s).strip())
    if not m:
        raise ValueError(f'看不懂的阈值: {s!r}')
    value = float(m[2]) / (100 if m[3] else 1)
    if not math.isfinite(value):
        raise ValueError('阈值必须是有限数值')
    return m[1] or '>=', value


def _cmp(value, threshold):
    op, limit = threshold
    return {'>': value > limit, '>=': value >= limit, '<': value < limit, '<=': value <= limit}[op]


def judge(raw, profile, min_view=500, *, now=None, min_age_hours=48):
    rows, missing, n_hit, below_floor = [], [], 0, False
    targets = profile.get('north_star', [])
    for ns in targets:
        name = ns['metric']
        fn = METRIC_REGISTRY.get(name)
        value = fn(raw) if fn else None
        floor, target = parse_threshold(ns.get('floor')), parse_threshold(ns.get('target'))
        if value is None or not (floor or target):
            status = '待补数据' if fn and (floor or target) else '待修正指标配置'
            missing.append(name)
        elif floor and not _cmp(value, floor):
            status, below_floor = '未过合格线', True
        elif _cmp(value, target or floor):
            status, n_hit = '✅达标', n_hit + 1
        else:
            status = '平庸'
        rows.append({'指标': name, '值': value, '单位': METRIC_UNITS.get(name, ''),
                     'floor': ns.get('floor'), 'target': ns.get('target'), '状态': status})

    reference = timestamp(now) if now is not None else (
        timestamp(raw.get('captured_at')) if 'captured_at' in raw else datetime.now(timezone.utc).timestamp())
    published = timestamp(raw.get('published_at') or raw.get('create_time'))
    age = (reference - published) / 3600 if reference is not None and published is not None else None
    view = number(raw.get('view_count'))
    reasons = []
    if missing:
        reasons.append('指标缺失或配置无效: ' + '、'.join(missing))
    if view is None:
        reasons.append('播放量缺失')
    elif view < min_view:
        reasons.append(f'样本太小(播放<{min_view})')
    if age is None:
        reasons.append('发布时间/采集时间缺失或无效')
    elif age < 0:
        reasons.append('发布时间晚于采集时间')
    elif age < min_age_hours:
        reasons.append(f'发布不足{min_age_hours}小时')
    if raw.get('traffic_type') in ('paid', 'mixed'):
        reasons.append('含投放，尚未拆出可比自然数据')
    if not targets:
        reasons.append('无可判指标')
    eligible = not reasons
    if not eligible:
        verdict = '观察中 · ' + '；'.join(reasons)
    elif below_floor:
        verdict = '扑(未过合格线)'
    elif n_hit == len(targets):
        verdict = '命中'
    elif n_hit:
        verdict = '平庸'
    else:
        verdict = '扑'
    if profile.get('signal_thresholds'):
        value = METRIC_REGISTRY['收藏率'](raw)
        rows.append({'指标': '收藏率(归因辅助)', '值': value, '单位': '藏/赞',
                     '状态': '仅作线索，不证明精准受众或转化' if value is not None else '待补数据'})
    return rows, verdict, {'n_hit': n_hit, 'n_target': len(targets), 'eligible': eligible,
                           'reasons': reasons, 'age_hours': age}


def load_profile(profile_id):
    root = Path(__file__).resolve().parent.parent / 'profiles'
    p = (root / profile_id / 'profile.json').resolve()
    if p.parent.parent != root.resolve():
        raise ValueError('档案 id 必须是 profiles 下的单层目录名')
    return json.loads(p.read_text(encoding='utf-8'))


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit('用法: python3 engine/judge.py <档案id> < raw.json')
    rows, verdict, _ = judge(json.load(sys.stdin), load_profile(sys.argv[1]))
    for row in rows:
        print(f"{row['指标']}: {format_metric(row['指标'], row['值'])} {row['单位']} [{row['状态']}]")
    print(f'总判定: {verdict}')

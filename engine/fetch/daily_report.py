#!/usr/bin/env python3
"""Daily metrics: missing data and immature posts are excluded from the verdict denominator."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import fetch_backend as fb
from judge import load_profile, judge, METRIC_REGISTRY, format_metric, METRIC_UNITS
from review import cell


def report(pid, n=10):
    prof = load_profile(pid)
    names = [x['metric'] for x in prof['north_star']]
    session = fb.get_session()
    user = fb.get_user_info(session)
    ids = sorted(fb.get_creator_item_ids(session), key=lambda d: fb.parse_ct(d.get('create_time')), reverse=True)[:n]
    if not ids:
        raise ValueError('未取得作品列表，请核对登录状态；不生成空日报')
    metrics = fb.get_metrics_batch(session, [d['item_id'] for d in ids])
    captured = datetime.now(timezone.utc).isoformat()
    print(f"# 抖音日报 · {cell(user.get('nick_name') or '账号')} · {captured}")
    print('| 发布 | 标题 | ' + ' | '.join(f'{name}（{METRIC_UNITS.get(name, "")}）' for name in names) + ' | 判定 |')
    print('|---|---|' + '|'.join(['---'] * (len(names) + 1)) + '|')
    hit = eligible = 0
    for d in ids:
        raw = dict(metrics.get(d['item_id'], {}), create_time=d.get('create_time'), captured_at=captured)
        _, verdict, meta = judge(raw, prof)
        eligible += int(meta['eligible'])
        hit += int(meta['eligible'] and verdict == '命中')
        vals = [format_metric(name, METRIC_REGISTRY[name](raw)) if name in METRIC_REGISTRY else '未知指标' for name in names]
        print('| ' + ' | '.join([cell(d.get('create_time') or '待补'), cell(raw.get('_description') or d.get('title') or ''), *vals, cell(verdict)]) + ' |')
    summary = f'{hit}/{eligible}' if eligible else '暂无可判内容'
    print(f'\n成熟且数据完整的内容命中：{summary}；观察中 {len(ids)-eligible} 条（不计入分母）。')
    print('> 判定只比较目标；归因前仍需核对投放与可见性。')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('id'); ap.add_argument('--n', type=int, default=10)
    args = ap.parse_args()
    try:
        report(args.id, args.n)
    except ValueError as e:
        ap.exit(1, f'未完成：{e}\n')

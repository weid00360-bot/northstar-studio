#!/usr/bin/env python3
"""Evidence-first review. Observations and hypotheses are deliberately separate."""
from judge import judge, number, format_metric, METRIC_UNITS


def cell(value):
    return str(value).replace('|', '\\|').replace('\n', ' ')


def retention_hint(curves):
    ret = (curves or {}).get('retention', {})
    def at(points, seconds):
        for p in points:
            if p.get('key') == f'00:{seconds:02d}':
                return number(p.get('value'), 1)
        return None
    cur, sim = at(ret.get('current_item', []), 5), at(ret.get('similar_author', []), 5)
    if cur is None:
        return '5秒留存待补数据；不能据此归因。'
    text = f'5秒留存 {cur:.1%}'
    if sim is not None:
        text += f'，同类 {sim:.1%}，差 {(cur - sim) * 100:+.1f} 个百分点'
    return text + '。需对照对应片段，检查受众、承诺兑现和节奏，不能仅凭掉点认定钩子问题。'


def baseline_table(compare):
    """Use platform-provided matched comparisons, not invented baselines."""
    rows = []
    for m in (compare or {}).get('metrics', []):
        current, baseline = number(m.get('self_value')), number(m.get('compare_value'))
        if current is None or baseline is None:
            continue
        name = m.get('name', '')
        if name in ('completion_rate', 'completion_rate_5s', 'bounce_rate_2s'):
            if current > 1 or baseline > 1:
                continue
            values = f'{current:.2%} | {baseline:.2%} | {(current-baseline)*100:+.2f} 个百分点'
        else:
            values = f'{current:.4g} | {baseline:.4g} | {current-baseline:+.4g}'
        rows.append(f"| {cell(m.get('name_desc') or name)} | {values} |")
    if not rows:
        return '暂无同口径基线；不把固定目标线当成账号历史表现。'
    return ('| 指标 | 本条 | 往期基线 | 差值 |\n|---|---|---|---|\n' + '\n'.join(rows)
            + '\n\n来源：平台「比往期」。比较窗口：' + cell((compare or {}).get('compare_hour', '未提供'))
            + ' 小时。差值描述变化，不证明因果；未达目标仍可能优于过去。')


def render_card(raw, profile, curves=None, meta_extra=None, compare=None):
    rows, verdict, meta = judge(raw, profile)
    extra = meta_extra or {}
    table = '\n'.join(f"| {cell(r['指标'])} | {format_metric(r['指标'], r['值'])} | {cell(r.get('单位',''))} | "
                       f"{cell(r.get('target') or r.get('floor') or '—')} | {r['状态']} |" for r in rows)
    rec, bounce = number(raw.get('rec_flow_ratio'), 1), number(raw.get('bounce_rate_2s'), 1)
    rec_line = (f'推荐流占比 {rec:.1%}。这是来源构成，不能单凭占比判断限流或推荐量。'
                if rec is not None else '推荐流占比待补数据。')
    bounce_line = f'2秒跳出 {bounce:.1%}。需与同类、同时长内容比较。' if bounce is not None else '2秒跳出待补数据。'
    anomaly = ''
    if number(raw.get('view_count')) == 0 and (number(raw.get('avg_view_second')) or 0) > 0:
        anomaly = '\n> 数据口径异常：零播放但存在观看时长。先核对采集窗口、接口和可见性，不能据此认定限流。\n'
    content = f"\n> 内容编号：{cell(extra['content_id'])}" if extra.get('content_id') else ''
    return f"""# 复盘卡 · {cell(profile.get('name', profile.get('id')))}

> 判据来自 {cell(profile.get('id'))} 档案的北极星，不看:{'、'.join(profile.get('anti_metrics', [])) or '无'}{content}
> 发布时间：{cell(raw.get('published_at') or raw.get('create_time') or '待补')} ｜ 采集时间：{cell(raw.get('captured_at') or '本次运行时间')}

## ① 目标达标情况

| 指标 | 实际 | 单位 | 目标/底线 | 当前值比较 |
|---|---|---|---|---|
{table}

**总判定：{verdict}**（当前值命中 {meta['n_hit']}/{meta['n_target']}）
{'当前值比较仅作观察，不计入成熟内容命中率。' if not meta['eligible'] else '目标达标情况不等于内容因果结论。'}
{anomaly}
## ② 相对账号基线

{baseline_table(compare)}

## ③ 观察与待验证解释

- {retention_hint(curves)}
- {bounce_line}
- {rec_line}
- 先核对可见性、平台通知、采集完整性和投放记录；不把数据异常归因为内容问题。
- 投放口径：{cell(raw.get('traffic_type', '未提供，归因前需核实'))}。DOU+ 订单粉丝量与视频涨粉口径不同，不能直接相减。

## ④ 下一条实验（人工确认后执行）

- 发前假设：{cell(extra.get('hypothesis') or '待关联内容记录')}
- 本次证据：把观察、候选解释、反证分开写；不足则标待验证。
- 下一条只改一个可识别因素，记录预期变化与观察窗口。
- 套路库更新需用户确认；少量同类样本只生成候选假设，不宣称因果规律。
"""


if __name__ == '__main__':
    import json, sys
    from judge import load_profile
    if len(sys.argv) != 2:
        sys.exit('用法: python3 engine/review.py <档案id> < raw.json')
    print(render_card(json.load(sys.stdin), load_profile(sys.argv[1])))

#!/usr/bin/env python3
"""Local content ledger: plan -> publication -> immutable dated observations -> review."""
import argparse
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlparse

from judge import load_profile, judge, timestamp, METRIC_REGISTRY, format_metric, number
from review import render_card, cell

ROOT = Path(__file__).resolve().parent.parent


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def identifier(value):
    if not re.fullmatch(r'[\w-]{1,80}', value):
        raise ValueError('编号只允许字母、汉字、数字、下划线、短横线，长度 1–80')
    return value


def record_path(profile_id, content_id, store=None):
    base = Path(store) if store else ROOT / 'profiles'
    return base / identifier(profile_id) / 'contents' / identifier(content_id) / 'record.json'


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


@contextmanager
def edit_record(path, create=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_suffix('.lock')
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    tmp = None
    try:
        if create and path.exists():
            raise ValueError('内容编号已存在，不覆盖历史记录')
        record = {} if create else read_json(path)
        yield record
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            json.dump(record, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write('\n')
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        lock.unlink(missing_ok=True)


def predictions(values, profile):
    allowed = {x['metric'] for x in profile['north_star']}
    if not isinstance(values, dict):
        raise ValueError('发前预期必须是 {指标名: 数值}，百分比使用 0–1 小数')
    result = {}
    for key, value in values.items():
        value = number(value, 1 if key in ('完播率', '加微率') else None)
        if key not in allowed or value is None:
            raise ValueError(f'无效发前预期: {key}')
        result[key] = value
    return result


def create_record(path, profile, content_id, title, hypothesis, series='', script='', expected=None):
    from validate_profile import validate
    errors, _ = validate(profile)
    if errors:
        raise ValueError('档案无效: ' + '; '.join(errors))
    if not title.strip() or not hypothesis.strip():
        raise ValueError('标题和发前假设不能为空')
    with edit_record(path, create=True) as record:
        record.update(schema_version=1, content_id=content_id, profile_id=profile['id'],
                      title=title, series=series, script=script, hypothesis=hypothesis,
                      expected=predictions(expected or {}, profile), profile=deepcopy(profile),
                      created_at=utc_now(), status='planned', publication=None, snapshots=[])


def update_plan(path, title=None, hypothesis=None, series=None, script=None, expected=None):
    """Revise an unpublished plan; preserve an audit trail instead of overwriting it."""
    with edit_record(path) as record:
        if record['publication']:
            raise ValueError('已发布，不能事后修改发前计划')
        changes = {k: v for k, v in {'title': title, 'hypothesis': hypothesis, 'series': series, 'script': script}.items() if v is not None}
        for key in ('title', 'hypothesis'):
            if key in changes and not changes[key].strip():
                raise ValueError('标题和假设不能为空')
        if expected is not None:
            changes['expected'] = predictions(expected, record['profile'])
        if not changes:
            raise ValueError('未提供计划变更')
        record.setdefault('plan_history', []).append({'changed_at': utc_now(), 'before': {k: record[k] for k in changes}})
        record.update(changes)


def publish_record(path, url, published_at, traffic_type='unknown'):
    parsed = urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        raise ValueError('发布链接必须是完整 http(s) URL')
    ts = timestamp(published_at)
    if ts is None or ts > datetime.now(timezone.utc).timestamp():
        raise ValueError('发布时间无效或晚于现在；请使用带时区的 ISO 时间')
    if traffic_type not in ('unknown', 'organic', 'paid', 'mixed'):
        raise ValueError('未知流量口径')
    publication = {'url': url, 'published_at': published_at, 'traffic_type': traffic_type}
    with edit_record(path) as record:
        if record['publication'] and record['publication'] != publication:
            raise ValueError('已关联发布，不能改写历史；更正请新建内容记录并注明原因')
        record['publication'] = publication
        latest_plan_time = record.get('plan_history', [{}])[-1].get('changed_at', record['created_at'])
        record['planning_timing'] = ('before_publication' if timestamp(latest_plan_time) <= ts else 'retrospective')
        record['status'] = 'published' if not record['snapshots'] else 'reviewed'


def add_snapshot(path, payload, captured_at=None):
    if not isinstance(payload, dict):
        raise ValueError('快照必须是 JSON 对象')
    for key in ('curves', 'compare'):
        if key in payload and not isinstance(payload[key], dict):
            raise ValueError(f'{key} 必须是对象')
    if 'metrics' in payload.get('compare', {}) and not isinstance(payload['compare']['metrics'], list):
        raise ValueError('compare.metrics 必须是列表')
    if any(not isinstance(m, dict) for m in payload.get('compare', {}).get('metrics', [])):
        raise ValueError('compare.metrics 中每项必须是对象')
    raw = deepcopy(payload.get('raw', payload))
    if not isinstance(raw, dict):
        raise ValueError('raw 必须是对象')
    captured_at = captured_at or payload.get('captured_at') or raw.get('captured_at')
    captured = timestamp(captured_at)
    if captured is None or captured > datetime.now(timezone.utc).timestamp():
        raise ValueError('必须提供真实采集时间 captured_at，且不能晚于现在')
    with edit_record(path) as record:
        pub = record['publication']
        if not pub:
            raise ValueError('先关联发布链接和发布时间，再记快照')
        if captured < timestamp(pub['published_at']):
            raise ValueError('采集时间早于发布时间')
        if record['snapshots'] and captured <= timestamp(record['snapshots'][-1]['captured_at']):
            raise ValueError('快照须按采集时间递增；重复/旧快照不覆盖历史')
        raw.update(published_at=pub['published_at'], captured_at=captured_at, traffic_type=pub['traffic_type'])
        rows, verdict, meta = judge(raw, record['profile'])
        record['snapshots'].append({'captured_at': captured_at, 'raw': raw,
                                    'curves': payload.get('curves', {}), 'compare': payload.get('compare', {}),
                                    'verdict': verdict, 'meta': meta, 'metrics': rows})
        record['status'] = 'reviewed'


def render_record(record):
    pub = record['publication'] or {}
    lines = [f"# 内容记录 · {cell(record['content_id'])} · {cell(record['title'])}",
             f"\n- 系列：{cell(record['series'] or '未设置')}",
             f"- 定稿位置：{cell(record['script'] or '待补；本记录不保存文案草稿')}",
             f"- 发布链接：{cell(pub.get('url', '尚未发布'))}",
             f"- 发前假设：{cell(record['hypothesis'])}",
             '\n> 使用创建记录时保存的档案与目标；历史快照不随当前档案变化。']
    if record.get('planning_timing') == 'retrospective':
        lines.append('\n> 本记录创建于发布之后：假设与数值预期属于回填，不能作为发前预测准确率的证据。')
    if not record['snapshots']:
        return '\n'.join(lines) + '\n\n尚无数据快照。'
    lines += ['\n| 采集时间 | 观察年龄 | 当时判定 |\n|---|---|---|']
    for snap in record['snapshots']:
        age = snap['meta']['age_hours']
        lines.append(f"| {cell(snap['captured_at'])} | {age:.1f}h | {cell(snap['verdict'])} |")
    latest = record['snapshots'][-1]
    lines.append('\n## 发前预期与实际\n\n预期是待验证假设，不是增长承诺。观察中数据不用于校准。\n')
    if record['expected']:
        lines.append('| 指标 | 发前预期 | 最新实际 | 差值（原单位） |\n|---|---|---|---|')
        for metric, expected in record['expected'].items():
            actual = METRIC_REGISTRY[metric](latest['raw'])
            delta = '待补' if actual is None else f'{actual-expected:+.4g}'
            lines.append(f'| {metric} | {format_metric(metric, expected)} | {format_metric(metric, actual)} | {delta} |')
    else:
        lines.append('未填写数值预期；保留发前假设，避免事后编造预测。')
    lines.append('\n' + render_card(latest['raw'], record['profile'], curves=latest['curves'], compare=latest['compare'],
                                    meta_extra={'content_id': record['content_id'], 'hypothesis': record['hypothesis']}))
    return '\n'.join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--store', help='数据根目录，默认 profiles/；自定义目录请勿提交 Git')
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('new', 'plan', 'publish', 'snapshot', 'show'):
        parser = sub.add_parser(name)
        parser.add_argument('profile_id'); parser.add_argument('content_id')
        if name == 'new':
            parser.add_argument('--title', required=True); parser.add_argument('--hypothesis', required=True)
            parser.add_argument('--series', default=''); parser.add_argument('--script', default='')
            parser.add_argument('--expected', help='JSON 文件：指标→预期值')
            parser.add_argument('--profile-file', help='可选档案文件（离线演示/新用户）')
        elif name == 'plan':
            for field in ('title', 'hypothesis', 'series', 'script', 'expected'):
                parser.add_argument('--' + field)
        elif name == 'publish':
            parser.add_argument('--url', required=True); parser.add_argument('--published-at', required=True)
            parser.add_argument('--traffic-type', choices=['unknown','organic','paid','mixed'], default='unknown')
        elif name == 'snapshot':
            parser.add_argument('--input', required=True); parser.add_argument('--captured-at')
    args = ap.parse_args()
    try:
        path = record_path(args.profile_id, args.content_id, args.store)
        if args.cmd == 'new':
            profile = read_json(args.profile_file) if args.profile_file else load_profile(args.profile_id)
            if args.profile_file and profile.get('id') != args.profile_id:
                raise ValueError('档案 id 与命令不一致')
            create_record(path, profile, args.content_id, args.title, args.hypothesis, args.series, args.script,
                          read_json(args.expected) if args.expected else {})
        elif args.cmd == 'plan':
            update_plan(path, args.title, args.hypothesis, args.series, args.script,
                        read_json(args.expected) if args.expected else None)
        elif args.cmd == 'publish':
            publish_record(path, args.url, args.published_at, args.traffic_type)
        elif args.cmd == 'snapshot':
            add_snapshot(path, read_json(args.input), args.captured_at)
        else:
            print(render_record(read_json(path)))
            return
        print(f'已保存：{path}')
    except (ValueError, OSError, KeyError, TypeError) as e:
        ap.exit(1, f'未完成：{e}\n')


if __name__ == '__main__':
    main()

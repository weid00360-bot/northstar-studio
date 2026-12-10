#!/usr/bin/env python3
"""Run the complete content loop with synthetic, offline data."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'engine'))
from content import read_json, record_path, create_record, publish_record, add_snapshot, render_record


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--output-dir', type=Path, default=ROOT/'reports'/'demo'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f'))
    args = ap.parse_args()
    fixtures = ROOT/'examples/content-loop'
    profile = read_json(fixtures/'profile.json')
    path = record_path('demo','ep01',args.output_dir)
    with patch("content.utc_now", return_value="2026-11-30T08:00:00+08:00"):
        create_record(path,profile,'ep01','先交付结论的工具教程（虚构）',
                  '把第一个可执行结论前置，观察72小时完播率是否高于同窗口历史基线。',
                  series='虚构演示系列',expected=read_json(fixtures/'expected.json'))
    publish_record(path,'https://example.com/video/1','2026-12-01T08:00:00+08:00','organic')
    add_snapshot(path,read_json(fixtures/'24h.json'))
    add_snapshot(path,read_json(fixtures/'72h.json'))
    report = args.output_dir/'review.md'
    report.write_text('> 全部为虚构演示数据，不代表账号增长效果。\n\n'+render_record(read_json(path)),encoding='utf-8')
    print(f'离线演示完成（无联网、无cookie）：\n记录：{path.resolve()}\n复盘：{report.resolve()}')
    print('24h：观察中、涨粉缺失不填零。72h：完播10%未达15%目标，但较6%基线提高4个百分点。')


if __name__ == '__main__':
    main()

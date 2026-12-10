#!/usr/bin/env python3
"""
一步到位取数入口 —— 用户在浏览器登录抖音后,一条命令自动拿底表并出结果。

  python3 engine/fetch/pull.py onboarding {id}          # 拉近30条→反推北极星基线
  python3 engine/fetch/pull.py review {id} --latest      # 拉最新一条底表→出复盘卡
  python3 engine/fetch/pull.py review {id} --item-id X   # 指定视频复盘
  python3 engine/fetch/pull.py raw --n 30                 # 只导出原始底表json

自动 cookie(get_cookie)→ 自包含取数(fetch_backend)→ 喂 baseline/review。
不依赖任何私有 repo。需先 pip install(见 requirements.txt)。
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ENGINE)

import fetch_backend as fb
from judge import load_profile
import baseline as bl
import review as rv


def cmd_onboarding(args):
    s = fb.get_session()
    posts = fb.recent_posts_metrics(s, args.n)
    print(f"拉到 {len(posts)} 条底表", file=sys.stderr)
    b = bl.compute_baselines(posts)
    rec, notes = bl.recommend_northstar(b, args.goal)
    print("基线:")
    for k, v in b.items():
        if not k.startswith("_"):
            print(f"  {k}: {v}")
    print(f"\n反推北极星: {rec}")
    for note in notes:
        print(f"  · {note}")


def cmd_review(args):
    prof = load_profile(args.id)
    s = fb.get_session()
    ids = fb.get_creator_item_ids(s)
    ids.sort(key=lambda v: fb.parse_ct(v.get("create_time")), reverse=True)
    if args.latest and not ids:
        raise ValueError("未取得作品列表：请核对登录状态；不生成空数据复盘")
    item_id = ids[0]["item_id"] if args.latest else args.item_id
    item = next((d for d in ids if d["item_id"] == item_id), {})
    m = fb.get_metrics_batch(s, [item_id]).get(item_id, {})
    if not m:
        raise ValueError("未取得该作品指标：请重试或手动导入，不把失败当零播放")
    curves = fb.get_retention_curves(s, item_id)
    psource = fb.get_play_source(s, item_id)
    compare = fb.get_item_compare(s, item_id)
    captured = datetime.now(timezone.utc).isoformat()
    m.update(create_time=item.get("create_time") or m.get("_create_time"), captured_at=captured)
    rec_flow = next((p.get("value") for p in psource if p.get("key") == "homepage_hot"), None)
    if rec_flow is not None:
        m["rec_flow_ratio"] = rec_flow
    if args.content_id:
        from content import record_path, read_json, add_snapshot, render_record
        path = record_path(args.id, args.content_id)
        record = read_json(path)
        publication = record.get("publication") or {}
        import re
        match = re.search(r'/(?:video|note)/(\d+)', publication.get("url", ""))
        if not match or match[1] != str(item_id):
            raise ValueError("内容记录的发布链接须含 /video/或/note/作品编号，且与取数作品一致")
        add_snapshot(path, {"raw": m, "curves": curves, "compare": compare}, captured)
        print(render_record(read_json(path)))
    else:
        print(rv.render_card(m, prof, curves=curves, compare=compare))


def cmd_raw(args):
    s = fb.get_session()
    print(json.dumps(fb.recent_posts_metrics(s, args.n), ensure_ascii=False, indent=2))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("onboarding"); o.add_argument("id"); o.add_argument("--n", type=int, default=30); o.add_argument("--goal")
    r = sub.add_parser("review"); r.add_argument("id"); r.add_argument("--content-id", help="关联已建内容记录，自动保存快照")
    g = r.add_mutually_exclusive_group(required=True)
    g.add_argument("--latest", action="store_true"); g.add_argument("--item-id")
    ra = sub.add_parser("raw"); ra.add_argument("--n", type=int, default=30)
    args = ap.parse_args()
    try:
        {"onboarding": cmd_onboarding, "review": cmd_review, "raw": cmd_raw}[args.cmd](args)
    except (ValueError, OSError) as e:
        ap.exit(1, f"未完成：{e}\n")


if __name__ == "__main__":
    main()

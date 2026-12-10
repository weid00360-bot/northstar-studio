import copy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'engine'), str(ROOT / 'engine/fetch')]
from judge import judge, load_profile, timestamp, METRIC_REGISTRY
from review import render_card
from baseline import compute_baselines, recommend_northstar
from content import update_plan, create_record, publish_record, add_snapshot, read_json, render_record, record_path

PROFILE = {'id': 'demo', 'name': '演示号', 'positioning': '工具教程', 'audience': {'want': ['创作者']},
           'north_star': [{'metric': '涨粉率', 'target': '>1'}, {'metric': '完播率', 'floor': '5%', 'target': '15%'}]}
RAW = {'view_count': 1000, 'subscribe_count': 2, 'completion_rate': .16,
       'like_count': 50, 'favorite_count': 10, 'comment_count': 5, 'share_count': 3,
       'published_at': '2020-01-01T00:00:00+00:00', 'captured_at': '2020-01-04T00:00:00+00:00'}

class JudgeTests(unittest.TestCase):
    def test_mature_pass(self):
        _, verdict, meta = judge(RAW, PROFILE)
        self.assertEqual(verdict, '命中'); self.assertTrue(meta['eligible'])
        self.assertEqual(meta['n_target'], 2)

    def test_missing_is_not_zero(self):
        raw = {k: v for k, v in RAW.items() if k != 'completion_rate'}
        rows, verdict, meta = judge(raw, PROFILE)
        self.assertIsNone(rows[1]['值']); self.assertFalse(meta['eligible']); self.assertIn('观察中', verdict)

    def test_null_invalid_and_nonfinite(self):
        for value in (None, '', 'n/a', float('nan'), float('inf'), -1, True, {}, []):
            with self.subTest(value=value):
                rows, verdict, meta = judge(dict(RAW, subscribe_count=value), PROFILE)
                self.assertIsNone(rows[0]['值']); self.assertFalse(meta['eligible'])

    def test_percentage_outside_range(self):
        self.assertFalse(judge(dict(RAW, completion_rate=80), PROFILE)[2]['eligible'])

    def test_real_zero_stays_zero(self):
        rows, verdict, meta = judge(dict(RAW, subscribe_count=0, completion_rate=0), PROFILE)
        self.assertEqual(rows[0]['值'], 0); self.assertTrue(meta['eligible']); self.assertIn('扑', verdict)

    def test_zero_denominator(self):
        rows, _, meta = judge(dict(RAW, view_count=0), PROFILE)
        self.assertIsNone(rows[0]['值']); self.assertFalse(meta['eligible'])

    def test_small_sample(self):
        self.assertFalse(judge(dict(RAW, view_count=499), PROFILE)[2]['eligible'])

    def test_maturity_boundary(self):
        for ts, expected in [('2020-01-02T23:59:59Z', False), ('2020-01-03T00:00:00Z', True)]:
            self.assertEqual(judge(dict(RAW, captured_at=ts), PROFILE)[2]['eligible'], expected)

    def test_missing_or_invalid_time(self):
        for value in (None, '', 'bad', '2030-01-01T00:00:00Z', '2020-01-01 00:00:00'):
            self.assertFalse(judge(dict(RAW, published_at=value), PROFILE)[2]['eligible'])
        self.assertFalse(judge(dict(RAW, captured_at='bad'), PROFILE)[2]['eligible'])

    def test_old_snapshot_does_not_age_with_wall_clock(self):
        raw = dict(RAW, captured_at='2020-01-02T00:00:00Z')
        self.assertFalse(judge(raw, PROFILE)[2]['eligible'])

    def test_douyin_time_and_epoch(self):
        self.assertEqual(timestamp('发布于2020年01月01日 08:00'), timestamp('2020-01-01T00:00:00Z'))
        self.assertEqual(timestamp(1577836800000), timestamp(1577836800))

    def test_paid_and_mixed_guard(self):
        for traffic in ('paid','mixed'):
            self.assertFalse(judge(dict(RAW, traffic_type=traffic), PROFILE)[2]['eligible'])

    def test_all_metrics_count_in_denominator(self):
        _, _, meta = judge(dict(RAW, completion_rate=.01), PROFILE)
        self.assertEqual(meta['n_target'], 2)

    def test_floor_only_metric(self):
        profile = dict(PROFILE, north_star=[{'metric': '完播率','floor': '5%'}])
        self.assertEqual(judge(RAW, profile)[1], '命中')

    def test_unknown_metric_prevents_pass(self):
        profile = dict(PROFILE, north_star=PROFILE['north_star'] + [{'metric': 'unknown','target': '>1'}])
        self.assertFalse(judge(RAW, profile)[2]['eligible'])

    def test_other_profile_changes_verdict(self):
        self.assertEqual(judge(dict(RAW, gmv=500), load_profile('_测试_带货号'))[1], '平庸')

    def test_review_no_causal_shortcut(self):
        card = render_card(dict(RAW, rec_flow_ratio=.1, bounce_rate_2s=0), PROFILE)
        self.assertIn('不能单凭占比',card); self.assertIn('2秒跳出 0.0%',card)
        self.assertNotIn('算法几乎没推',card); self.assertNotIn('钩子OK',card)

    def test_baseline_separate_from_target(self):
        compare = {'metrics':[{'name':'completion_rate','name_desc':'完播率','self_value':.04,'compare_value':.02}]}
        card = render_card(dict(RAW, completion_rate=.04), PROFILE, compare=compare)
        self.assertIn('未过合格线',card); self.assertIn('+2.00 个百分点',card)

    def test_baselines_ignore_missing(self):
        b = compute_baselines([{'view_count':1000,'subscribe_count':None,'favorite_count':None,'like_count':4}, RAW])
        self.assertEqual(b['涨粉率(涨粉/千播)'],2)
        self.assertEqual(b['收藏率(藏/赞)'],.2)

    def test_business_goal_not_overridden(self):
        rec, notes = recommend_northstar({'收藏率(藏/赞)':.9}, '涨粉')
        self.assertEqual(rec,['涨粉率','完播率'])
        self.assertEqual(recommend_northstar({}, None)[0],[])

class ProfileTests(unittest.TestCase):
    def test_invalid_profile_shapes_and_duplicate_metrics(self):
        from validate_profile import validate
        for profile in ([], dict(PROFILE, north_star={}), dict(PROFILE, north_star=[None]),
                        dict(PROFILE, north_star=PROFILE['north_star'] * 2),
                        dict(PROFILE, anti_metrics='播放量')):
            self.assertTrue(validate(profile)[0])

class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = record_path('demo','ep01',self.tmp.name)
        create_record(self.path,PROFILE,'ep01','演示','先给结论能否改善留存',expected={'完播率':.15})

    def publish(self, traffic='organic'):
        publish_record(self.path,'https://example.com/video/1','2020-01-01T00:00:00Z',traffic)

    def test_no_overwrite_on_duplicate(self):
        old = self.path.read_bytes()
        with self.assertRaises(ValueError):
            create_record(self.path,PROFILE,'ep01','新标题','新假设')
        self.assertEqual(old,self.path.read_bytes())

    def test_snapshot_before_publication_fails(self):
        with self.assertRaises(ValueError): add_snapshot(self.path,RAW)

    def test_full_loop_and_preserved_observation(self):
        self.publish()
        add_snapshot(self.path,dict(RAW,captured_at='2020-01-02T00:00:00Z'))
        first = read_json(self.path)['snapshots'][0]
        add_snapshot(self.path,RAW)
        record = read_json(self.path)
        self.assertEqual(record['snapshots'][0],first)
        self.assertFalse(first['meta']['eligible']); self.assertTrue(record['snapshots'][1]['meta']['eligible'])
        report = render_record(record)
        self.assertIn('发前预期与实际',report); self.assertIn('ep01',report)
        self.assertIn('观察中',report); self.assertIn('命中',report)

    def test_profile_is_captured(self):
        self.assertEqual(read_json(self.path)['profile'],PROFILE)
        changed = copy.deepcopy(PROFILE); changed['north_star'][0]['target'] = '>100'
        self.assertNotEqual(read_json(self.path)['profile'],changed)

    def test_out_of_order_and_duplicate_rejected(self):
        self.publish(); add_snapshot(self.path,RAW)
        for ts in ('2020-01-04T00:00:00Z','2019-01-01T00:00:00Z'):
            with self.assertRaises(ValueError): add_snapshot(self.path,dict(RAW,captured_at=ts))
        self.assertEqual(len(read_json(self.path)['snapshots']),1)

    def test_publication_cannot_be_rewritten(self):
        self.publish()
        with self.assertRaises(ValueError):
            publish_record(self.path,'https://example.com/video/2','2020-01-01T00:00:00Z')

    def test_snapshot_requires_capture_time(self):
        self.publish()
        with self.assertRaises(ValueError): add_snapshot(self.path,{'view_count':1000})

    def test_mixed_traffic_is_kept(self):
        self.publish('mixed'); add_snapshot(self.path,RAW)
        self.assertFalse(read_json(self.path)['snapshots'][0]['meta']['eligible'])

    def test_invalid_identifier(self):
        for key in ('../escape','..','/absolute','a/b'):
            with self.assertRaises(ValueError): record_path(key,'ep01',self.tmp.name)

    def test_rollback_on_bad_payload(self):
        self.publish(); old=self.path.read_bytes()
        with self.assertRaises(ValueError): add_snapshot(self.path,dict(RAW,garbage=float('nan')))
        self.assertEqual(self.path.read_bytes(),old)
        self.assertFalse(self.path.with_suffix('.lock').exists())

    def test_unpublished_plan_update_and_published_lock(self):
        update_plan(self.path, script='文案/定稿.md', hypothesis='新假设')
        record=read_json(self.path)
        self.assertEqual(record['script'], '文案/定稿.md')
        self.assertEqual(len(record['plan_history']), 1)
        self.publish()
        with self.assertRaises(ValueError): update_plan(self.path, hypothesis='事后改写')

    def test_retrospective_plan_is_labeled(self):
        self.publish()
        self.assertEqual(read_json(self.path)['planning_timing'],'retrospective')
        self.assertIn('不能作为发前预测',render_record(read_json(self.path)))

    def test_existing_profile_directory_alias(self):
        result = subprocess.run([sys.executable,str(ROOT/'engine/content.py'),'--store',self.tmp.name,'new','迪迪','alias','--title','标题','--hypothesis','假设'],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(record_path('迪迪','alias',self.tmp.name).exists())

    def test_cli_reads_record(self):
        result = subprocess.run([sys.executable,str(ROOT/'engine/content.py'),'--store',self.tmp.name,'show','demo','ep01'],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr); self.assertIn('尚无数据快照',result.stdout)

class ReportTests(unittest.TestCase):
    def setUp(self):
        import fetch_backend
        self.fb=fetch_backend
        ids = [{'item_id':'1','create_time':'发布于2020年01月01日 08:00','title':'A'},
               {'item_id':'2','create_time':'invalid','title':'B'}]
        for name, value in [('get_session',None),('get_user_info',{'nick_name':'演示','follower_count':None}),
                            ('get_creator_item_ids',ids),('get_metrics_batch',{'1':RAW,'2':{'view_count':1000,'completion_rate':None}}),
                            ('get_item_compare',{}),('get_retention_curves',{}),('get_play_source',[])]:
            p = patch.object(self.fb,name,return_value=value); p.start(); self.addCleanup(p.stop)

    def test_text_daily_denominator(self):
        import daily_report
        with patch('sys.stdout',new_callable=io.StringIO) as output:
            daily_report.report('迪迪',2)
        self.assertIn('1/1',output.getvalue()); self.assertIn('观察中 1',output.getvalue())
        self.assertIn('待补数据',output.getvalue())

    def test_html_missing_values_and_denominator(self):
        import daily_report_html
        doc=daily_report_html.build('迪迪',2)
        self.assertIn('1/1',doc); self.assertIn('观察中 1',doc); self.assertIn('待补数据',doc)
        self.assertIn('null',doc); self.assertNotIn('>None<',doc)

    def test_no_items_does_not_generate_success(self):
        import daily_report_html
        with patch.object(self.fb,'get_creator_item_ids',return_value=[]):
            with self.assertRaises(ValueError): daily_report_html.build('迪迪',2)

    def test_script_data_escape(self):
        from daily_report_html import js
        value=['</script><script>alert(1)</script>']
        self.assertNotIn('</script>',js(value))
        self.assertEqual(json.loads(js(value)),value)

class PullTests(unittest.TestCase):
    def test_online_snapshot_uses_matching_content_id(self):
        from types import SimpleNamespace
        import pull
        with tempfile.TemporaryDirectory() as tmp:
            path = record_path('demo','ep01',tmp)
            create_record(path,PROFILE,'ep01','标题','假设')
            publish_record(path,'https://www.douyin.com/video/1','2020-01-01T00:00:00Z','organic')
            with patch.object(pull,'load_profile',return_value=PROFILE), \
                 patch.object(pull.fb,'get_session'), \
                 patch.object(pull.fb,'get_creator_item_ids',return_value=[{'item_id':'1','create_time':'2020-01-01T00:00:00Z'}]), \
                 patch.object(pull.fb,'get_metrics_batch',return_value={'1':copy.deepcopy(RAW)}), \
                 patch.object(pull.fb,'get_retention_curves',return_value={}), \
                 patch.object(pull.fb,'get_play_source',return_value=[]), \
                 patch.object(pull.fb,'get_item_compare',return_value={}), \
                 patch('content.record_path',return_value=path), \
                 patch('sys.stdout',new_callable=io.StringIO):
                pull.cmd_review(SimpleNamespace(id='demo',latest=False,item_id='1',content_id='ep01'))
            self.assertEqual(len(read_json(path)['snapshots']),1)

    def test_online_latest_empty_is_error(self):
        from types import SimpleNamespace
        import pull
        with patch.object(pull,'load_profile',return_value=PROFILE), \
             patch.object(pull.fb,'get_session'), \
             patch.object(pull.fb,'get_creator_item_ids',return_value=[]):
            with self.assertRaises(ValueError):
                pull.cmd_review(SimpleNamespace(id='demo',latest=True,item_id=None,content_id=None))

if __name__ == '__main__':
    unittest.main()

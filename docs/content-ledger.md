# 内容记录：把选题、发布和复盘接在一起

只需 Python 3.10+。数据保存在 `profiles/<档案目录>/contents/<内容编号>/record.json`，默认不提交 Git。所有命令从仓库根目录运行。先运行 `python3 scripts/demo.py` 可完整体验虚构示例。

## 1. 选题拍板后建记录

```bash
python3 engine/content.py new 迪迪 ep01 --title '第一条内容' --series '工具系列' --hypothesis '前置可执行结论是否改善72小时完播率' --script '文案/迪迪/001-第一条内容.md'
```

这里的“迪迪”是档案目录名。换成你的目录；不会改动档案。标题、系列、假设、定稿文件位置会与同一个内容编号绑定。这里只记录位置，不写文案草稿。`--script` 可以省略。

可选 `--expected expected.json`，记录发前数值预期，例如：

```json
{"涨粉率": 2, "完播率": 0.15}
```

预期不是承诺；没有依据就不填。新记录使用当时的档案副本，之后修改目标不会改写历史。编号重复会报错，不覆盖。

发布前可补充定稿位置或修改计划（保留变更记录，发布后锁定）：

```bash
python3 engine/content.py plan 迪迪 ep01 --script '文案/迪迪/001-已定稿.md'
```

## 2. 发布后关联作品

```bash
python3 engine/content.py publish 迪迪 ep01 --url 'https://www.douyin.com/video/你的作品编号' --published-at '2026-12-10T16:00:00+08:00' --traffic-type organic
```

请填写真实发布时间与时区。流量口径选 `organic`（自然）、`paid`（投放）、`mixed`（混合）、`unknown`（未核实，默认）。含投放的数据只观察，不据此给自然内容下结论。订单粉丝量与作品涨粉不能直接相减。

发布命令只登记已有作品，不会替你发布到平台。若记录创建于发布之后，会标为回填，不冒充发前预测。已关联的发布时间和链接不改写；更正时新建记录并说明原因。

## 3. 留存不同时间的快照

有抖音登录态时：

```bash
.venv/bin/python engine/fetch/pull.py review 迪迪 --item-id 你的作品编号 --content-id ep01
```

要求记录中的发布链接包含同一个作品编号。保存原始指标、留存、平台“比往期”基线、采集时间，再出复盘。不会修改套路库。

没有登录态或其他平台，手动准备 JSON：

```json
{
  "captured_at": "2026-12-13T16:00:00+08:00",
  "raw": {
    "view_count": 2000,
    "subscribe_count": 4,
    "completion_rate": 0.10,
    "like_count": 100,
    "favorite_count": 40
  }
}
```

```bash
python3 engine/content.py snapshot 迪迪 ep01 --input snapshot.json
python3 engine/content.py show 迪迪 ep01
```

按真实采集时间递增，可在24小时、72小时、7天留快照；这版没有替你创建定时任务。缺失字段省略或用 `null`，不要填0。旧快照不会因今天变晚而自动成熟；不重写旧判定。

## 指标口径与判断边界

| 字段/指标 | 单位 |
|---|---|
| `completion_rate` | 0–1小数，0.10代表10% |
| 涨粉率（历史字段名） | 涨粉/千播，2代表每千播放涨2粉 |
| 收藏率（历史字段名） | 收藏/点赞，明确显示为“藏/赞”；不是收藏/播放 |
| `GMV/客单`（兼容旧档案名） | 当前只取GMV，不代表客单价，币种沿用数据源 |
| `published_at` / `captured_at` | 推荐带时区的ISO时间；支持epoch秒/毫秒 |

默认48小时观察期、500播放下限是保守的工程护栏，不是平台推荐门槛或统计显著性保证。缺关键指标、未知发布时间、未过观察期的内容不计入成熟内容命中率分母。未知投放状态仍需人工核实。

“达标”只表示符合自己设定的阈值。平台“比往期”的变化单列展示；推荐流占比、留存掉点、藏赞比都不能单独证明限流、钩子问题或商业转化。

## 验证与后续

```bash
python3 -m pip install requests
python3 -m unittest discover -s tests -v
python3 engine/test_judge.py
python3 engine/test_baseline.py
python3 scripts/demo.py
```

真实平台接口仍依赖登录态与平台响应；离线测试不等于取数接口已在所有账号验证。默认本地保存；使用 `--store` 自定义目录时请自行保持为私有数据目录。

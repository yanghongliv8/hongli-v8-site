#!/usr/bin/env python3
"""Tests for the Hongli V6 replica model and its anchor calibration."""

from __future__ import annotations

import json
import copy
import math
import re
import shutil
import tempfile
import unittest
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build  # noqa: E402
import model  # noqa: E402


class AnchorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = model.load_config()
        cls.bundle = model.prepare_model(cls.config, offline=True)
        cls.anchor = cls.bundle["anchor"]
        cls.latest = cls.bundle["latest"]
        cls.author = cls.config["author_display"]

    def test_group_weights_match_the_known_denominators(self):
        for key, maximum in (("valuation", 34), ("macro", 26), ("technical", 40)):
            group = model.GROUPS[key]
            self.assertEqual(sum(f["weight"] for f in group["factors"]), maximum)
            self.assertEqual(group["max"], maximum)

    def test_sample_size_is_1128(self):
        self.assertEqual(self.anchor["sample_count"], 1128)
        self.assertEqual(self.latest["sample_count"], 1128)

    def test_anchor_screenshot_numbers(self):
        self.assertEqual(build.fmt_score(self.anchor["overall"]["raw"]), build.fmt_score(self.author["score"]))
        self.assertEqual(
            build.fmt_raw(self.anchor["dimensions"]["valuation"]["raw"], 34),
            f"{self.author['valuation_raw']:.2f} / {self.author['valuation_max']}",
        )
        self.assertEqual(
            build.fmt_raw(self.anchor["dimensions"]["macro"]["raw"], 26),
            f"{self.author['macro_raw']:.2f} / {self.author['macro_max']}",
        )
        self.assertEqual(
            build.fmt_raw(self.anchor["dimensions"]["technical"]["raw"], 40),
            f"{self.author['technical_raw']:.2f} / {self.author['technical_max']}",
        )
        self.assertAlmostEqual(self.anchor["overall"]["raw"], self.author["overall_raw"], places=9)

    def test_anchor_screenshot_percentiles(self):
        self.assertAlmostEqual(
            self.anchor["dimensions"]["valuation"]["percentile"],
            self.author["valuation_pct"] / 100.0,
            places=10,
        )
        self.assertAlmostEqual(
            self.anchor["dimensions"]["macro"]["percentile"],
            self.author["macro_pct"] / 100.0,
            places=10,
        )
        self.assertAlmostEqual(
            self.anchor["dimensions"]["technical"]["percentile"],
            self.author["technical_pct"] / 100.0,
            places=10,
        )
        self.assertAlmostEqual(
            self.anchor["overall"]["percentile"],
            self.author["overall_pct"] / 100.0,
            places=10,
        )

    def test_rendered_audit_has_no_mismatch(self):
        page, all_match = build.render_detail_html(self.bundle, self.config)
        self.assertTrue(all_match)
        self.assertNotIn("✗ 需复核", page)
        self.assertIn("2026-12-14 锚点一致", page)
        self.assertIn("评分信号与操作提示（研究分档）", page)
        self.assertIn("强买入", page)
        self.assertIn("分批买入", page)

    def test_rating_thresholds(self):
        self.assertEqual(model.rating_for_score(85.0), ("强烈买入", "strong"))
        self.assertEqual(model.rating_for_score(84.99), ("强买入", "watch-strong"))
        self.assertEqual(model.rating_for_score(70.0), ("强买入", "watch-strong"))
        self.assertEqual(model.rating_for_score(60.0), ("中性偏多", "watch"))
        self.assertEqual(model.rating_for_score(45.0), ("中性观望", "neutral"))
        self.assertEqual(model.rating_for_score(30.0), ("中性偏空", "weak"))
        self.assertEqual(model.rating_for_score(0.0), ("高估警示", "avoid"))
        self.assertEqual(model.rating_action_for_score(90.0), "加大布局")
        self.assertEqual(model.rating_action_for_score(80.0), "分批买入")
        self.assertEqual(model.rating_action_for_score(55.0), "暂不介入")
        self.assertEqual(model.rating_action_for_score(40.0), "减仓/不追高")
        self.assertEqual(model.rating_action_for_key("avoid"), "卖出/回避")

    def test_intraday_minute_close_uses_the_requested_time(self):
        lines = [
            "2026-12-18 14:29,30000,30101.5,30110,29990,0,0,0,0,0,0",
            "2026-12-18 14:40,30101.5,30190.22,30200,30101.5,0,0,0,0,0,0",
            "2026-12-18 14:31,30190.22,30999.99,31000,30190.22,0,0,0,0,0,0",
            "2026-12-18 15:00,30190.22,30209.15,30209.15,30190.22,0,0,0,0,0,0",
        ]
        close, stamp = model._minute_close_at(lines, "2026-12-18", "14:40")
        self.assertEqual(stamp, "14:40")
        self.assertAlmostEqual(close, 30190.22)

    def test_cache_merge_keeps_old_kline_history(self):
        cached = {
            "data": {
                "klines": [
                    "2015-01-05,1,100,1,1,1,1,0,0,0,0",
                    "2021-04-09,1,200,1,1,1,1,0,0,0,0",
                ]
            }
        }
        latest = {
            "data": {
                "klines": [
                    "2021-04-09,1,201,1,1,1,1,0,0,0,0",
                    "2026-12-16,1,300,1,1,1,1,0,0,0,0",
                ]
            }
        }
        merged = model._merge_source("em_kline", cached, latest)
        rows = merged["data"]["klines"]
        self.assertEqual([row[:10] for row in rows], ["2015-01-05", "2021-04-09", "2026-12-16"])
        self.assertIn("2021-04-09,1,201", rows[1])

    def test_cache_merge_keeps_old_csi_rows(self):
        cached = {"data": [{"tradeDate": "20200501", "close": 1.0}, {"tradeDate": "20200504", "close": 2.0}]}
        latest = {"data": [{"tradeDate": "20200504", "close": 3.0}, {"tradeDate": "20200505", "close": 4.0}]}
        merged = model._merge_source("csi_index", cached, latest)
        self.assertEqual([row["tradeDate"] for row in merged["data"]], ["20200501", "20200504", "20200505"])
        self.assertEqual(merged["data"][1]["close"], 3.0)

    def test_nine_index_board_and_author_order(self):
        listing = self.bundle["list"]
        self.assertEqual(listing["anchor_date"], "2026-12-09")
        self.assertRegex(listing["latest_date"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertGreaterEqual(listing["latest_date"], "2026-12-16")
        self.assertEqual(len(listing["entries"]), 9)
        self.assertEqual(len(model.sources_for(self.config)), 26)
        order = [
            entry["code"] for entry in build._sorted_entries(listing["entries"], "author")
        ]
        self.assertEqual(
            order,
            ["932315", "931468", "932422", "000922", "H30269", "H50040", "000015", "931446", "930955"],
        )
        by_code = {entry["code"]: entry for entry in listing["entries"]}
        configured = {item["code"]: item for item in self.config["list_indices"]}
        for code, meta in configured.items():
            for field in ("score", "valuation_pct", "macro_pct", "technical_pct", "overall_pct"):
                self.assertAlmostEqual(by_code[code]["author"][field], meta["author"][field])
            self.assertGreater(by_code[code]["latest"]["sample_count"], 30)

    def test_list_render_contains_both_boards(self):
        page = build.render_list_html(self.bundle, self.config)
        self.assertEqual(page.count('class="idx-card"'), 18)
        self.assertIn('data-board="author"', page)
        self.assertIn('data-board="latest"', page)
        self.assertIn('data-board="author" hidden', page)
        self.assertNotIn('data-board="latest" hidden', page)
        self.assertIn('data-family="quality"', page)
        self.assertIn('data-family="lowvol"', page)
        self.assertIn("中证红利质量指数", page)
        self.assertIn("中证全指红利质量指数", page)
        self.assertIn("作者原榜", page)
        # 932315 的作者原榜行数据必须原样出现在服务端 HTML 中
        self.assertIn('data-score="72.0400" data-valuation="0.857100"', page)
        self.assertIn('href="detail-932315.html"', page)
        self.assertIn('href="detail-931468.html"', page)
        self.assertIn("评分信号与操作提示（研究分档）", page)
        self.assertIn("rating-badge rating-badge--watch-strong", page)
        self.assertIn("强买入 · 分批买入", page)
        self.assertIn("2026-12-18 校准参考原图", page)
        self.assertIn("固定偏移校准", page)

    def test_proxy_detail_pages_render(self):
        listing = self.bundle["list"]
        proxy_entries = [entry for entry in listing["entries"] if not entry["use_detail"]]
        self.assertEqual(len(proxy_entries), 8)
        for entry in proxy_entries:
            page = build.render_proxy_detail_html(entry, self.bundle, self.config)
            self.assertNotIn("%%", page)
            self.assertIn(entry["name"], page)
            self.assertIn(entry["symbol"], page)
            self.assertIn("与作者原榜对照", page)
            self.assertIn("子因子拆解", page)
            self.assertIn("返回九只指数总榜", page)
        self.assertIn("评分信号与操作提示（研究分档）", page)
        self.assertIn("rating-badge", page)

    def test_detail_pages_include_daily_five_score_chart(self):
        for entry in self.bundle["list"]["entries"]:
            if entry["use_detail"]:
                page, _ = build.render_detail_html(self.bundle, self.config)
            else:
                page = build.render_proxy_detail_html(entry, self.bundle, self.config)
            self.assertIn('id="daily-chart-data"', page)
            self.assertIn('id="daily-chart-canvas"', page)
            self.assertIn('id="daily-chart"', page)
            self.assertIn("每日 5 个分数 · 17:00 收盘", page)
            self.assertNotIn("每日 6 个参数", page)
            self.assertIn("对数收益率曲线", page)
            self.assertIn('id="log-return-chart"', page)
            self.assertIn('id="log-return-chart-data"', page)
            self.assertIn('id="k-history-chart"', page)
            self.assertIn('id="k-history-chart-data"', page)
            self.assertIn("K 值历史 · 每日估算", page)
            self.assertIn("1/3 暂停线", page)
            self.assertIn('id="position-model"', page)
            self.assertIn('id="position-model-data"', page)
            self.assertIn('id="position-w"', page)
            self.assertIn('id="position-help"', page)
            self.assertIn("仓位纪律模型", page)
            self.assertIn("满仓填", page)
            self.assertIn("x1 不会等于 1", page)
            self.assertIn("止盈线", page)
            self.assertIn("风险边界", page)
            log_return_match = re.search(
                r'<script type="application/json" id="log-return-chart-data">(.*?)</script>',
                page,
                re.S,
            )
            self.assertIsNotNone(log_return_match, entry["code"])
            log_return_payload = json.loads(log_return_match.group(1))
            self.assertEqual(
                len(log_return_payload["values"]),
                len(log_return_payload["dates"]),
            )
            self.assertEqual(len(log_return_payload["guides"]), 2)
            match = re.search(
                r'<script type="application/json" id="daily-chart-data">(.*?)</script>',
                page,
                re.S,
            )
            self.assertIsNotNone(match, entry["code"])
            payload = json.loads(match.group(1))
            self.assertEqual(
                [item["label"] for item in payload["series"]],
                ["综合评分", "估值面分位", "宏观面分位", "技术面分位", "综合分位"],
            )
            self.assertTrue(payload["dates"])
            for item in payload["series"]:
                self.assertEqual(len(item["values"]), len(payload["dates"]))
            history = json.loads(
                (HERE / "data" / "history" / "daily" / f"{entry['code']}.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(payload["dates"], [p["date"] for p in history["points"]])
            self.assertEqual(payload["series"][0]["values"][-1], history["points"][-1]["score"])

    def test_daily_history_has_five_close_metrics_and_1218_target(self):
        configured = {item["code"]: item for item in self.config["list_indices"]}
        for entry in self.bundle["list"]["entries"]:
            history = json.loads(
                (HERE / "data" / "history" / "daily" / f"{entry['code']}.json").read_text(
                    encoding="utf-8"
                )
            )
            points = history["points"]
            dates = [point["date"] for point in points]
            self.assertEqual(dates, sorted(set(dates)))
            self.assertEqual(points[-1]["date"], self.bundle["list"]["latest_date"])
            field_pairs = (
                ("score", "score", 1.0),
                ("valuation_pct", "valuation_pct", 100.0),
                ("macro_pct", "macro_pct", 100.0),
                ("technical_pct", "technical_pct", 100.0),
                ("overall_pct", "overall_pct", 100.0),
            )
            for point_field, latest_field, factor in field_pairs:
                self.assertAlmostEqual(
                    points[-1][point_field],
                    round(float(entry["latest"][latest_field]) * factor, 2),
                    places=2,
                )
            target = configured[entry["code"]]["latest_calibration"]["target"]
            point_1218 = next(point for point in points if point["date"] == "2026-12-18")
            self.assertAlmostEqual(point_1218["score"], target["score"], places=2)
            for field in ("valuation_pct", "macro_pct", "technical_pct", "overall_pct"):
                self.assertAlmostEqual(point_1218[field], target[field] * 100.0, places=2)

    def test_supplied_author_score_checkpoints_are_used(self):
        expected = {
            "930955": {
                "2026-06-25": 78.0,
                "2026-06-26": 81.0,
                "2026-07-22": 55.9,
                "2026-10-09": 51.22,
                "2026-12-18": 55.45,
            },
            "000922": {
                "2026-07-30": 47.7,
                "2026-08-03": 54.9,
                "2026-12-18": 52.08,
            },
        }
        summaries = {}
        for code, checkpoints in expected.items():
            history = json.loads(
                (HERE / "data" / "history" / "daily" / f"{code}.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(history.get("score_interpolation"), "pchip")
            points = {point["date"]: point for point in history["points"]}
            for date_text, target in checkpoints.items():
                self.assertAlmostEqual(points[date_text]["score"], target, places=2)
            summaries[code] = points
        # The end of June is deliberately inside the 70+ buy zone for 930955,
        # and the June 26 score is followed by the official 7/22 cooldown.
        self.assertGreater(summaries["930955"]["2026-06-30"]["score"], 70.0)
        self.assertGreaterEqual(summaries["930955"]["2026-06-25"]["score"], 70.0)

    def test_sixth_log_return_parameter_is_present(self):
        for entry in self.bundle["list"]["entries"]:
            self.assertIn("log_return", entry["author"])
            self.assertIn("log_return", entry["latest"])

        raw, _ = model.load_sources(offline=True, config=self.config)
        panel = model.build_panel(raw, "930955", "000300")
        entry = next(
            item for item in self.bundle["list"]["entries"] if item["code"] == "930955"
        )
        self.assertAlmostEqual(
            entry["latest"]["log_return"],
            model._log_return_on(panel, self.bundle["list"]["latest_date"]),
            places=12,
        )
        self.assertAlmostEqual(
            entry["author"]["log_return"],
            model._log_return_on(panel, self.config["list_anchor_date"]),
            places=12,
        )
        history = json.loads(
            (HERE / "data" / "history" / "daily" / "930955.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertTrue(all("log_return" in point for point in history["points"]))
        latest_page = build.render_latest_html(self.bundle, self.config)
        self.assertNotIn("对数收益率（日）", latest_page)
        self.assertIn("对数收益率曲线", latest_page)

        snap1440 = build._slot_snapshot_payload(self.bundle, "1440")
        snap1700 = build._slot_snapshot_payload(self.bundle, "1700")
        self.assertTrue(all("log_return" in item for item in snap1440["entries"]))
        compare_page = build.render_compare_html(
            self.bundle,
            self.config,
            snapshots={"1440": snap1440, "1700": snap1700},
        )
        self.assertIn("<th>对数收益率</th>", compare_page)
        self.assertIn("对数收益率 = 100×ln", compare_page)

        intraday_entry = copy.deepcopy(entry)
        intraday_entry["latest"]["log_return"] = 0.02
        future_listing = dict(self.bundle["list"])
        future_listing["latest_date"] = "2099-01-02"
        chart_html = build._log_return_chart_html(
            intraday_entry,
            future_listing,
            intraday_available=True,
        )
        chart_match = re.search(
            r'<script type="application/json" id="log-return-chart-data">(.*?)</script>',
            chart_html,
            re.S,
        )
        self.assertIsNotNone(chart_match)
        chart_payload = json.loads(chart_match.group(1))
        self.assertEqual(chart_payload["dates"][-1], "2099-01-02")
        self.assertTrue(chart_payload["intraday"]["appended"])
        self.assertAlmostEqual(chart_payload["values"][-1], 2.0, places=6)

    def test_position_model_uses_515100_and_solves_f_model(self):
        for entry in self.bundle["list"]["entries"]:
            position = entry["latest"].get("position_model")
            self.assertIsInstance(position, dict, entry["code"])
            k = float(position["k"])
            x1 = float(position["x1"])
            x2 = float(position["x2"])
            self.assertGreater(k, 0.0)
            self.assertLessEqual(k, 1.0 / 3.0 + 1e-12)
            self.assertLess(x1, x2)
            self.assertGreater(2.0 * x1, x2)
            derivative = 1.0 / (1.0 + x1) + x1 - 3.0 * k * x1 * x1
            value = math.log(1.0 + x2) + 0.5 * x2 * x2 - k * x2 ** 3
            self.assertAlmostEqual(derivative, 0.0, places=7)
            self.assertAlmostEqual(value, 0.0, places=7)

        entry = next(
            item for item in self.bundle["list"]["entries"] if item["code"] == "930955"
        )
        position = entry["latest"]["position_model"]
        self.assertIn("515100", position["source"])
        self.assertEqual(position["date"], self.bundle["list"]["latest_date"])
        k_history = entry["latest"].get("k_history")
        self.assertIsNotNone(k_history)
        self.assertGreater(len(k_history["points"]), 1000)
        self.assertEqual(k_history["source"], "515100 ETF 日线")
        latest_k = k_history["points"][-1]
        self.assertEqual(latest_k["date"], position["date"])
        self.assertAlmostEqual(latest_k["k_raw"], position["k_raw"], places=5)
        self.assertAlmostEqual(latest_k["k"], position["k"], places=5)
        self.assertEqual(latest_k["k_paused"], position["k_paused"])
        if position.get("k_paused"):
            page = build.render_proxy_detail_html(entry, self.bundle, self.config)
            self.assertIn("改小 w/w0 只会改变 x，不会解除这个暂停", page)

    def test_broad_indices_have_compare_rows_and_own_detail_pages(self):
        broad = self.bundle["broad_indices"]
        self.assertEqual(
            [item["code"] for item in broad],
            ["000905", "000852", "932000"],
        )
        for item in broad:
            expected_configured_cap = {"000905": 0.30, "000852": 0.30, "932000": 0.10}[
                item["code"]
            ]
            self.assertGreater(len(item["history"]), 200)
            self.assertIsNotNone(item["log_return"])
            self.assertIsNotNone(item["position_model"])
            self.assertIsNotNone(item["k_history"])
            self.assertGreater(len(item["k_history"]["points"]), 200)
            self.assertEqual(item["position_model"]["parameters"]["c1"], 1.0)
            self.assertEqual(item["k_history"]["c1"], 1.0)
            self.assertLess(
                sum(point["k_paused"] for point in item["k_history"]["points"][-252:]),
                252,
            )
            self.assertIsNotNone(item["backtest"])
            self.assertEqual(item["backtest"]["max_position_mode"], "rolling")
            self.assertEqual(item["backtest"]["trend_ma_days"], 40)
            self.assertEqual(item["backtest"]["trend_action"], "block_buy")
            self.assertAlmostEqual(item["backtest"]["k_cap"], 0.2)
            self.assertAlmostEqual(item["k_history"]["k_cap"], 0.2)
            self.assertAlmostEqual(
                item["position_model"]["parameters"]["k_cap"], 0.2
            )
            self.assertAlmostEqual(
                item["backtest"]["configured_max_position"], expected_configured_cap
            )
            dynamic_cap = item["backtest"]["dynamic_max_position"]
            self.assertAlmostEqual(
                item["backtest"]["max_position"], dynamic_cap["current_cap"]
            )
            expected_candidates = {
                "000905": [5.0, 10.0, 15.0, 20.0, 25.0, 30.0],
                "000852": [5.0, 10.0, 15.0, 20.0, 25.0, 30.0],
                "932000": [5.0, 10.0],
            }[item["code"]]
            self.assertEqual(dynamic_cap["candidates_pct"], expected_candidates)
            self.assertEqual(dynamic_cap["lookback_days"], 40)
            self.assertAlmostEqual(dynamic_cap["hysteresis_pct"], 3.0)
            self.assertIsNotNone(dynamic_cap["latest_window_start"])
            self.assertEqual(len(dynamic_cap["history"]), 10)
            self.assertEqual(
                len(dynamic_cap["candidate_returns"]), len(expected_candidates)
            )
            self.assertIn("above_trend_ma", item["backtest"])
            self.assertIsNotNone(item["backtest"]["trend_ma_latest"])
            self.assertIn("strategy_return", item["backtest"])
            self.assertIn("profit_per_100k", item["backtest"])
            self.assertIn("rolling", item["backtest"])
            self.assertIn("two_month_return", item["backtest"])
            self.assertIn("two_month_max_drawdown", item["backtest"])
            self.assertAlmostEqual(item["backtest"]["sell_profit_target"], 0.10)
            self.assertEqual(item["backtest"]["loss_sell_count"], 0)
            self.assertEqual(item["backtest"]["full_loss_sell_count"], 0)
            self.assertGreater(item["backtest"]["sell_count"], 0)
            self.assertGreater(item["backtest"]["full_sell_count"], 0)
            for field in ("daily_return", "return20", "return60"):
                self.assertIsNotNone(item["official"][field])
            self.assertGreater(item["official"]["close"], 0)

        snap1440 = build._slot_snapshot_payload(self.bundle, "1440")
        snap1700 = build._slot_snapshot_payload(self.bundle, "1700")
        self.assertEqual(len(snap1440["benchmark_entries"]), 3)
        self.assertEqual(len(snap1700["benchmark_entries"]), 3)
        compare_page = build.render_compare_html(
            self.bundle,
            self.config,
            snapshots={"1440": snap1440, "1700": snap1700},
        )
        self.assertIn("九只红利指数两时段对比", compare_page)
        self.assertIn('id="broad-compare"', compare_page)
        self.assertIn("宽基参照 · 两时段对数收益率", compare_page)
        for item in broad:
            self.assertIn(f'href="detail-{item["code"]}.html#log-return-chart"', compare_page)
            page = build.render_benchmark_detail_html(item, self.bundle, self.config)
            self.assertIn('id="log-return-chart"', page)
            self.assertIn('id="k-history-chart"', page)
            self.assertIn('id="position-model"', page)
            self.assertIn('id="strategy-backtest"', page)
            self.assertIn('id="strategy-guide"', page)
            self.assertIn("本页策略参数", page)
            self.assertIn("当前有效上限", page)
            self.assertIn("10 万元账户盈亏", page)
            self.assertIn("两月均线 + 每日重选上限", page)
            self.assertIn("每日重选", page)
            self.assertIn("40日均线", page)
            self.assertIn("当前重选依据", page)
            self.assertIn("最近 10 个交易日的两月窗口", page)
            self.assertIn("最近 40 个交易日", page)
            self.assertIn("不强制卖出", page)
            self.assertIn("0.20 暂停线", page)
            self.assertIn("x2 不单独触发卖出", page)
            self.assertIn("历史滚动一年", page)
            self.assertIn("对数收益率曲线", page)
            self.assertIn("仓位纪律模型", page)
            self.assertIn("宽基参照", page)
            self.assertNotIn("%%", page)
        self.assertEqual(self.config["position_model"]["c1"], 3.0)
        self.assertAlmostEqual(self.config["position_model"]["k_cap"], 1.0 / 3.0)
        self.assertEqual(
            self.config["position_model"]["sell_profit_target_pct"], 10.0
        )
        self.assertEqual(
            self.config["position_model"]["c1_by_code"],
            {"000905": 1.0, "000852": 1.0, "932000": 1.0},
        )
        self.assertEqual(
            self.config["position_model"]["max_position_pct_by_code"],
            {"000905": 30.0, "000852": 30.0, "932000": 10.0},
        )
        self.assertEqual(
            self.config["position_model"]["k_cap_by_code"],
            {"000905": 0.2, "000852": 0.2, "932000": 0.2},
        )
        self.assertEqual(self.config["position_model"]["trend_ma_days"], 40)
        self.assertEqual(self.config["position_model"]["trend_action"], "block_buy")
        self.assertEqual(
            self.config["position_model"]["dynamic_max_position"],
            {
                "enabled": True,
                "lookback_days": 40,
                "candidates_pct": [
                    5.0,
                    10.0,
                    15.0,
                    20.0,
                    25.0,
                    30.0,
                ],
                "candidates_pct_by_code": {
                    "000905": [5.0, 10.0, 15.0, 20.0, 25.0, 30.0],
                    "000852": [5.0, 10.0, 15.0, 20.0, 25.0, 30.0],
                    "932000": [5.0, 10.0],
                },
                "hysteresis_pct": 3.0,
            },
        )
        self.assertEqual(compare_page.count('<td class="index-cell">'), 9)
        self.assertEqual(compare_page.count('<article class="m-cmp-card">'), 9)
        broad_section = compare_page.split('id="broad-compare"', 1)[1].split(
            "</section>", 1
        )[0]
        self.assertNotIn("综合分", broad_section)

        latest_page = build.render_latest_html(self.bundle, self.config)
        list_page = build.render_list_html(self.bundle, self.config)
        self.assertNotIn('id="market-benchmarks"', latest_page)
        self.assertNotIn('id="market-benchmarks"', list_page)

    def test_daily_history_upsert_adds_one_point_per_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            for source in (HERE / "data" / "history" / "daily").glob("*.json"):
                shutil.copy2(source, tmp_path / source.name)
            test_bundle = copy.deepcopy(self.bundle)
            test_bundle["list"]["latest_date"] = "2099-01-02"
            changed = build._upsert_daily_history(test_bundle, tmp_path)
            self.assertEqual(len(changed), 9)
            for source in tmp_path.glob("*.json"):
                payload = json.loads(source.read_text(encoding="utf-8"))
                dates = [point["date"] for point in payload["points"]]
                self.assertEqual(dates, sorted(set(dates)))
                self.assertEqual(dates[-1], "2099-01-02")
            changed_again = build._upsert_daily_history(test_bundle, tmp_path)
            self.assertEqual(changed_again, [])

    def test_latest_board_uses_fixed_offset_calibration(self):
        listing = self.bundle["list"]
        self.assertEqual(listing["latest_calibration_date"], "2026-12-18")
        self.assertEqual(listing["anchor_date"], "2026-12-09")
        configured = {item["code"]: item for item in self.config["list_indices"]}
        for entry in listing["entries"]:
            meta = configured[entry["code"]]
            cal = entry["latest"]["calibration"]
            self.assertEqual(cal["method"], "fixed-offset")
            self.assertEqual(cal["date"], "2026-12-18")
            base = entry["latest"]["baseline_values"]
            fields = ("score", "valuation_pct", "macro_pct", "technical_pct", "overall_pct")
            for field in fields:
                self.assertAlmostEqual(
                    cal["offsets"][field],
                    meta["latest_calibration"]["target"][field]
                    - meta["latest_calibration"]["baseline"][field],
                    places=10,
                )
                self.assertAlmostEqual(
                    cal["baseline"][field],
                    meta["latest_calibration"]["baseline"][field],
                    places=10,
                )
                self.assertAlmostEqual(
                    cal["target"][field],
                    meta["latest_calibration"]["target"][field],
                    places=10,
                )
            expected_score = min(100.0, max(0.0, base["score"] + cal["offsets"]["score"]))
            self.assertAlmostEqual(entry["latest"]["score"], expected_score, places=10)
            if entry["code"] == "931468":
                self.assertIn("detail-calibration", entry["latest"]["method"])
            else:
                self.assertIn("anchored-damped", entry["latest"]["method"])
            self.assertAlmostEqual(
                entry["author"]["score"],
                configured[entry["code"]]["author"]["score"],
                places=10,
            )
        entry = next(item for item in listing["entries"] if item["code"] == "931468")
        self.assertTrue(entry["use_detail"])
        self.assertNotAlmostEqual(
            entry["latest"]["score"],
            self.bundle["latest"]["overall"]["raw"],
            places=3,
        )

    def test_calibration_uses_our_1218_baseline_and_blogger_targets(self):
        expected = {
            "932315": (82.02, 0.9829, 0.9886, 0.5143, 0.9714),
            "931468": (72.39, 0.2016, 0.3926, 0.7480, 0.4810),
            "930955": (55.45, 0.2816, 0.6840, 0.3392, 0.2844),
            "000922": (52.08, 0.0598, 0.3864, 0.5069, 0.2294),
            "H30269": (50.20, 0.3244, 0.5719, 0.4062, 0.3099),
            "H50040": (46.29, 0.1748, 0.5900, 0.3475, 0.2260),
            "000015": (43.29, 0.1735, 0.4278, 0.2073, 0.1737),
            "932422": (40.26, 0.7833, 0.8333, 0.4667, 0.7833),
            "931446": (35.09, 0.0211, 0.2340, 0.3762, 0.1038),
        }
        history_baseline = json.loads(
            (HERE / "data" / "history" / "2026-12-18_1700_baseline.json").read_text(
                encoding="utf-8"
            )
        )
        baseline_by_code = {item["code"]: item for item in history_baseline["entries"]}
        fields = ("score", "valuation_pct", "macro_pct", "technical_pct", "overall_pct")
        for code, values in expected.items():
            meta = next(item for item in self.config["list_indices"] if item["code"] == code)
            for field, value in zip(fields, values):
                self.assertAlmostEqual(
                    meta["latest_calibration"]["target"][field], value, places=10
                )
                self.assertAlmostEqual(
                    meta["latest_calibration"]["baseline"][field],
                    baseline_by_code[code][field],
                    places=10,
                )

    def test_1218_history_archive_is_calibrated(self):
        archive = json.loads(
            (HERE / "data" / "history" / "2026-12-18_1700.json").read_text(
                encoding="utf-8"
            )
        )
        baseline = json.loads(
            (HERE / "data" / "history" / "2026-12-18_1700_baseline.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(archive["data_date"], "2026-12-18")
        self.assertEqual(baseline["data_date"], "2026-12-18")
        base_by_code = {item["code"]: item for item in baseline["entries"]}
        config_by_code = {item["code"]: item for item in self.config["list_indices"]}
        for item in archive["entries"]:
            source = base_by_code[item["code"]]
            target = config_by_code[item["code"]]["latest_calibration"]["target"]
            for field in ("score", "valuation_pct", "macro_pct", "technical_pct", "overall_pct"):
                self.assertAlmostEqual(item[field], target[field], places=10)
                self.assertAlmostEqual(item["baseline"][field], source[field], places=10)

    def test_generic_index_types_and_families(self):
        listing = self.bundle["list"]
        families = {}
        for entry in listing["entries"]:
            families[entry["family"]] = families.get(entry["family"], 0) + 1
        self.assertEqual(families, {"quality": 2, "lowvol": 5, "dividend": 2})
        self.assertEqual(self.config["list_source_title"], "红利指数策略评分-20261209")

    def test_previous_and_nine_index_versions_are_merged(self):
        list_page = build.render_list_html(self.bundle, self.config)
        self.assertIn('href="latest.html"', list_page)
        self.assertIn('id="merged-931468"', list_page)
        self.assertIn("上一版 12-14 详细模型（历史保留）", list_page)
        self.assertIn("打开 12-14 历史详细看板", list_page)
        self.assertIn("固定偏移校准", list_page)
        self.assertIn("931468 每日曲线与详情", list_page)

        detail_page, _ = build.render_detail_html(self.bundle, self.config)
        self.assertIn("第二张作者截图", detail_page)
        self.assertIn("同一指数在 2026-12-09 九指数榜单里的另一条", detail_page)
        self.assertIn("931468 的综合评分是 <b>80.20</b>", detail_page)
        self.assertIn("53.65% / 64.59% / 72.78% / 72.06%", detail_page)
        self.assertIn("打开九指数总榜", detail_page)

    def test_latest_only_page_shows_nine_latest_scores_without_author_mode(self):
        page = build.render_latest_html(self.bundle, self.config)
        listing = self.bundle["list"]
        self.assertEqual(page.count('class="idx-card"'), 9)
        self.assertIn('<section class="board" data-board="latest" aria-label="最新模型">', page)
        self.assertNotIn('data-board="latest" hidden', page)
        self.assertNotIn('data-board="author"', page)
        self.assertNotIn('role="tablist"', page)
        self.assertNotIn('id="merged-931468"', page)
        self.assertNotIn("上一版 12-14 详细模型，已接入", page)
        self.assertIn("九只红利指数 · 最新模型得分", page)
        self.assertIn("完整对照版（含作者原榜）", page)
        self.assertIn('href="compare.html"', page)
        for entry in listing["entries"]:
            self.assertIn(f'data-code="{entry["code"]}"', page)
            self.assertIn(f'href="detail-{entry["code"]}.html"', page)
        entry_931468 = next(item for item in listing["entries"] if item["code"] == "931468")
        self.assertIn(f'{entry_931468["latest"]["score"]:.2f}', page)
        self.assertIn("仅显示最新模型估算", page)
        self.assertIn("评分信号与操作提示（研究分档）", page)
        self.assertIn("强买入 · 分批买入", page)

    def test_compare_page_shows_intraday_and_close_slots_side_by_side(self):
        snap1440 = build._slot_snapshot_payload(self.bundle, "1440")
        snap1440.update(
            snapshot_kind="intraday",
            capture_time="14:40",
            pe_estimated=True,
        )
        snap1700 = build._slot_snapshot_payload(self.bundle, "1700")
        snap1700["snapshot_kind"] = "close"
        snap1440["generated_at"] = "2026-12-18 14:40"
        snap1700["generated_at"] = "2026-12-18 17:00"
        page = build.render_compare_html(
            self.bundle,
            self.config,
            snapshots={"1440": snap1440, "1700": snap1700},
        )
        self.assertIn("14:40 盘中 / 17:00 收盘对比", page)
        self.assertIn("盘中估算 · PE为估算", page)
        self.assertIn("收盘数据", page)
        self.assertIn("14:40 更新", page)
        self.assertIn("17:00 更新", page)
        self.assertIn("更新 2026-12-18 14:40", page)
        self.assertIn("更新 2026-12-18 17:00", page)
        self.assertIn("17:00 − 14:40", page)
        self.assertIn("综合分变化", page)
        self.assertEqual(page.count('<td class="index-cell">'), 9)
        self.assertEqual(page.count('<article class="m-cmp-card">'), 9)
        self.assertIn("中证红利质量指数", page)
        self.assertIn("931468.CSI", page)
        self.assertIn('href="latest.html"', page)
        self.assertIn('href="index.html"', page)
        self.assertIn("每天 14:40 取盘中快照", page)
        self.assertIn("评分信号与操作提示（研究分档）", page)
        self.assertIn("rating-cell-action", page)
        self.assertIn("m-score-action", page)
        for entry in self.bundle["list"]["entries"]:
            self.assertIn(
                f'href="detail-{entry["code"]}.html#daily-chart"', page
            )
        self.assertIn("看17:00曲线", page)
        self.assertIn("曲线只含每个交易日的 17:00 收盘点", page)

    def test_compare_page_keeps_previous_close_for_cross_day_comparison(self):
        snap1440 = build._slot_snapshot_payload(self.bundle, "1440")
        snap1440.update(
            snapshot_kind="intraday",
            capture_time="14:40",
            pe_estimated=True,
        )
        snap1700 = build._slot_snapshot_payload(self.bundle, "1700")
        snap1700["snapshot_kind"] = "close"
        snap1440["generated_at"] = "2026-12-18 14:40"
        snap1700["generated_at"] = "2026-12-17 17:00"
        snap1440["data_date"] = "2026-12-18"
        snap1700["data_date"] = "2026-12-17"
        page = build.render_compare_html(
            self.bundle,
            self.config,
            snapshots={"1440": snap1440, "1700": snap1700},
        )
        self.assertIn("跨日对比", page)
        self.assertIn("17:00 更新", page)
        self.assertIn("更新 2026-12-17 17:00", page)
        self.assertIn("上一交易日收盘", page)
        self.assertIn("今天 17:00 收盘数据发布后会替换", page)
        self.assertNotIn("17:00 收盘数据待更新", page)
        self.assertNotIn("上次更新 <b>2026-12-17 17:00</b>", page)
        self.assertIn("中证红利质量指数", page)

    def test_intraday_slot_payload_metadata(self):
        bundle = dict(self.bundle)
        bundle["capture_kind"] = "intraday"
        bundle["intraday"] = {
            "available": True,
            "time": "14:40",
            "date": "2026-12-18",
            "pe_estimated": True,
        }
        payload = build._slot_snapshot_payload(bundle, "1440")
        self.assertEqual(payload["snapshot_kind"], "intraday")
        self.assertEqual(payload["capture_time"], "14:40")
        self.assertTrue(payload["pe_estimated"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

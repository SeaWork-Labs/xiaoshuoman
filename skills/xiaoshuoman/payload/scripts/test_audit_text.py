#!/usr/bin/env python3
"""Regression checks for source membership, layout switches and delivery scope."""

import argparse
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
import audit_text as checker

ROOT = Path(__file__).resolve().parents[1]
TOP = "主画面上方文字区，左对齐"
BOTTOM = "主画面下方文字区，左对齐"
BUBBLE = "主画面配图对话框，说话者嘴边"
SCREEN = "主画面手机屏幕中央，界面字体"


def page(number, items, layout="上文下图", multi=False):
    picture = "单页画格。" if multi else layout + "。人物在绘画区。"
    lines = [f"第{number}页 | 检查样本", "分镜构图：单页大图", "主画面：",
             "景别：中景", "画面：" + picture, "文字嵌入："]
    for literal, kind, position in items:
        lines.extend([f'文字："{literal}"', f"类型与位置：{kind}｜{position}"])
    return "\n".join(lines)


def auxiliary(item, text, page_number=9, panel="主画面"):
    return {"page": page_number, "panel": panel, "item": item,
            "text": text, "basis": "测试来源明确提供该辅助文字。"}


def full_v1(pages=None, characters="", scenes=""):
    if pages is None:
        pages = page(1, [("门关着。", "旁白", TOP)])
    pages = pages.replace("分镜构图：", "【出场角色—无】\n【场景描述：无】\n【画面描述】\n分镜构图：")
    return "\n".join([
        "【悠悠漫完整分镜导入V1】", "一.分镜", "【逐页分镜】", pages,
        "二.角色设定", "【角色设定】", characters,
        "三.场景设定", "【场景设定】", scenes, "【导入结束】",
    ])


def two_panel_page(number=9, dialogue=False, bubble=False):
    lines = [f"第{number}页 | 两格样本", "分镜构图：上下两格"]
    for name, literal in (("上格", "甲。"), ("下格", "乙。")):
        location = name + ("配图对话框" if bubble else "内上方")
        kind = "对白" if dialogue else "旁白"
        lines.extend([name + "：", "景别：中景", "画面：当前人物。", "文字嵌入：",
                      f'文字："{literal}"', f"类型与位置：{kind}｜{location}"])
    return "\n".join(lines)


class AuditTests(unittest.TestCase):
    def assert_clean(self, storyboard, source=None, **options):
        result = checker.audit_text(storyboard, source, **options)
        self.assertEqual(result[0], [], result[0])
        return result

    def assert_rejected(self, storyboard, source=None, **options):
        result = checker.audit_text(storyboard, source, **options)
        self.assertTrue(result[0], "Invalid storyboard was accepted")
        return result

    def test_existing_examples(self):
        for stem in ("example", "example_rent"):
            with self.subTest(stem=stem):
                exceptions = json.loads((ROOT / "assets/example_auxiliary.json").read_text(encoding="utf-8")) if stem == "example" else None
                self.assert_clean(
                    (ROOT / "assets" / (stem + "_v1.md")).read_text(encoding="utf-8-sig"),
                    (ROOT / "assets" / (stem + "_source.txt")).read_text(encoding="utf-8-sig"),
                    auxiliary=exceptions)

    def test_existing_complete_examples_pass_full_v1(self):
        for stem in ("example", "example_rent"):
            with self.subTest(stem=stem):
                exceptions = json.loads((ROOT / "assets/example_auxiliary.json").read_text(encoding="utf-8")) if stem == "example" else None
                self.assert_clean(
                    (ROOT / "assets" / (stem + "_v1.md")).read_text(encoding="utf-8-sig"),
                    (ROOT / "assets" / (stem + "_source.txt")).read_text(encoding="utf-8-sig"),
                    auxiliary=exceptions, full_v1=True)

    def test_full_v1_empty_assets_and_multiple_shapes_are_legal(self):
        self.assert_clean(full_v1(), "门关着。", full_v1=True)
        roles = "角色名：林晚\n外貌：圆脸，长发。\n气质：\n形象：默认形象\n服装：白上衣。\n形象：童年形象\n服装：红上衣。"
        board = full_v1(characters=roles).replace("【出场角色—无】", "【出场角色—林晚（默认形象）、林晚（童年形象）】")
        self.assert_clean(board, "门关着。", full_v1=True)

    def test_full_v1_requires_unique_ordered_markers(self):
        board = full_v1()
        for marker in checker.FULL_MARKERS:
            with self.subTest(marker=marker):
                self.assert_rejected(board.replace(marker, ""), full_v1=True)
                self.assert_rejected(board.replace(marker, marker + "\n" + marker), full_v1=True)
                self.assert_rejected(board.replace(marker, " " + marker), full_v1=True)
        self.assert_rejected(board.replace("一.分镜\n【逐页分镜】", "【逐页分镜】\n一.分镜"), full_v1=True)
        self.assert_rejected("说明\n" + board, full_v1=True)
        self.assert_rejected(board + "\n说明", full_v1=True)
        self.assert_rejected(board.replace("一.分镜", "过程说明\n一.分镜"), full_v1=True)

    def test_full_v1_pages_must_be_in_story_section(self):
        board = full_v1()
        extra = page(2, [("尾声。", "旁白", TOP)])
        for marker in ("【角色设定】", "【场景设定】", "【导入结束】"):
            with self.subTest(marker=marker):
                self.assert_rejected(board.replace(marker, marker + "\n" + extra), full_v1=True)
        self.assert_rejected(extra.replace("第2页", "第1页") + "\n" + board, full_v1=True)

    def test_full_v1_page_metadata_required_unique_and_ordered(self):
        board = full_v1()
        for field in ("【出场角色—无】", "【场景描述：无】", "【画面描述】"):
            with self.subTest(field=field):
                self.assert_rejected(board.replace(field, ""), full_v1=True)
                self.assert_rejected(board.replace(field, field + "\n" + field), full_v1=True)
                self.assert_rejected(board.replace(field, " " + field), full_v1=True)
                self.assert_rejected(board.replace(field, "").replace("主画面：", field + "\n主画面："), full_v1=True)
        self.assert_rejected(board.replace("【出场角色—无】\n【场景描述：无】", "【场景描述：无】\n【出场角色—无】"), full_v1=True)
        self.assert_rejected(board.replace("分镜构图：单页大图\n主画面：", "主画面：\n分镜构图：单页大图"), full_v1=True)
        self.assert_rejected(board.replace("第1页 | 检查样本", "第1页 |  "), full_v1=True)

    def test_full_v1_asset_fields_required_unique_nonempty_and_ordered(self):
        roles = "角色名：林晚\n外貌：圆脸。\n气质：\n形象：默认形象\n服装：白上衣。"
        scenes = "场景名：走廊\n固定描述：左侧有门。\n参考图要求：空场景四视图。"
        board = full_v1(characters=roles, scenes=scenes)
        self.assert_clean(board, full_v1=True)
        for field in roles.splitlines() + scenes.splitlines():
            with self.subTest(field=field):
                self.assert_rejected(board.replace(field, ""), full_v1=True)
                self.assert_rejected(board.replace(field, field + "\n" + field), full_v1=True)
                if field != "气质：":
                    self.assert_rejected(board.replace(field, field.split("：", 1)[0] + "："), full_v1=True)
        self.assert_rejected(board.replace(roles, roles + "\n" + roles), full_v1=True)
        self.assert_rejected(board.replace(scenes, scenes + "\n" + scenes), full_v1=True)
        self.assert_rejected(board.replace("形象：默认形象\n服装：白上衣。", "服装：白上衣。\n形象：默认形象"), full_v1=True)
        self.assert_rejected(board.replace("形象：默认形象", "形象：童年形象"), full_v1=True)
        self.assert_rejected(board.replace(roles, roles + "\n形象：默认形象\n服装：红上衣。"), full_v1=True)
        self.assert_rejected(board.replace("【角色设定】", "【角色设定】\n服装：游离字段"), full_v1=True)
        self.assert_rejected(board.replace("【场景设定】", "【场景设定】\n固定描述：游离字段"), full_v1=True)

    def test_full_v1_asset_references_must_exist(self):
        roles = "角色名：林晚\n外貌：圆脸。\n气质：\n形象：默认形象\n服装：白上衣。"
        scenes = "场景名：走廊\n固定描述：左侧有门。\n参考图要求：空场景四视图。"
        board = full_v1(characters=roles, scenes=scenes).replace("【出场角色—无】", "【出场角色—林晚（默认形象）】").replace("【场景描述：无】", "【场景描述：走廊】")
        self.assert_clean(board, full_v1=True)
        mutations = [
            board.replace("【出场角色—林晚（默认形象）】", "【出场角色—无名（默认形象）】"),
            board.replace("【出场角色—林晚（默认形象）】", "【出场角色—林晚（童年形象）】"),
            board.replace("【出场角色—林晚（默认形象）】", "【出场角色—林晚】"),
            board.replace("【出场角色—林晚（默认形象）】", "【出场角色—林晚（默认形象）、林晚（默认形象）】"),
            board.replace("【场景描述：走廊】", "【场景描述：病房】"),
        ]
        for draft in mutations:
            with self.subTest(draft=draft):
                self.assert_rejected(draft, full_v1=True)

    def test_full_v1_is_opt_in_for_legacy_local_pages(self):
        board = page(9, [("甲。", "旁白", TOP)])
        self.assert_clean(board, "甲。")
        self.assert_rejected(board, "甲。", full_v1=True)

    def test_fixed_two_panels_rejects_other_layouts(self):
        self.assert_clean(two_panel_page(), "甲。乙。", two_panels=True)
        self.assert_clean(full_v1(two_panel_page(1)), "甲。乙。", full_v1=True, two_panels=True)
        self.assert_rejected(page(9, [("正文", "旁白", "主画面内上方")], multi=True), two_panels=True)
        for layout in ("上小下大", "上大下小"):
            with self.subTest(layout=layout):
                self.assert_rejected(two_panel_page().replace("分镜构图：上下两格", "分镜构图：" + layout), two_panels=True)
        self.assert_rejected(two_panel_page(), two_panels=True, multi_layout=True)

    def test_fixed_two_panels_dialogue_default_and_overrides(self):
        caption = two_panel_page(dialogue=True)
        bubble = two_panel_page(dialogue=True, bubble=True)
        self.assert_clean(caption, two_panels=True)
        self.assert_clean(caption, two_panels=True, dialogue_boxes=False)
        self.assert_rejected(caption, two_panels=True, dialogue_boxes=True)
        self.assert_rejected(bubble, two_panels=True)
        self.assert_clean(bubble, two_panels=True, dialogue_boxes=True)
        self.assert_rejected(bubble, two_panels=True, dialogue_boxes=False)

    def test_fixed_two_panels_each_panel_still_requires_body(self):
        board = two_panel_page()
        self.assert_rejected(board.replace('文字："乙。"\n类型与位置：旁白｜下格内上方', ""), two_panels=True)
        record = auxiliary(1, "乙。", panel="下格")
        self.assert_rejected(board, "甲。", auxiliary=[record], two_panels=True)

    def test_locked_page_sources_detect_cross_page_text_movement(self):
        originals = [{"page": 9, "text": "甲乙。"}, {"page": 12, "text": "丙丁。"}]
        old = page(9, [("甲乙。", "旁白", TOP)]) + "\n" + page(12, [("丙丁。", "旁白", TOP)])
        moved = page(9, [("甲", "旁白", TOP)]) + "\n" + page(12, [("乙。丙丁。", "旁白", TOP)])
        self.assert_clean(old, "甲乙。丙丁。", page_sources=originals, expected_pages=[9, 12])
        self.assert_clean(moved, "甲乙。丙丁。", expected_pages=[9, 12])
        errors, _, _ = self.assert_rejected(moved, "甲乙。丙丁。", page_sources=originals, expected_pages=[9, 12])
        self.assertTrue(any("第9页正文" in error for error in errors))
        self.assertTrue(any("第12页正文" in error for error in errors))

    def test_locked_page_sources_only_check_registered_pages(self):
        board = page(9, [("甲。", "旁白", TOP)]) + "\n" + page(12, [("乙。", "旁白", TOP)])
        records = [{"page": 9, "text": "甲。"}]
        self.assert_clean(board, page_sources=records)
        self.assert_clean(board.replace('文字："乙。"', '文字："丙。"'), page_sources=records)
        self.assert_rejected(board, "甲。错误", page_sources=records)
        self.assertEqual(records, [{"page": 9, "text": "甲。"}])

    def test_locked_page_sources_share_newline_and_auxiliary_rules(self):
        board = page(9, [("甲 乙。", "旁白", TOP), ("120元", "道具文字", SCREEN)])
        records = [{"page": 9, "text": "甲 \r\n乙。"}]
        self.assert_clean(board, page_sources=records, auxiliary=[auxiliary(2, "120元")])
        self.assert_rejected(board, page_sources=records)
        for literal in ("甲乙。", "甲 乙！"):
            with self.subTest(literal=literal):
                self.assert_rejected(board, page_sources=[{"page": 9, "text": literal}], auxiliary=[auxiliary(2, "120元")])

    def test_locked_page_source_schema_duplicates_and_absent_pages(self):
        board = page(9, [("甲。", "旁白", TOP)])
        cases = [
            {}, [None], [{"page": 9}], [{"page": True, "text": "甲。"}],
            [{"page": 0, "text": "甲。"}], [{"page": "9", "text": "甲。"}],
            [{"page": 9, "text": []}], [{"page": 9, "text": ""}],
            [{"page": 12, "text": "甲。"}],
            [{"page": 9, "text": "甲。"}, {"page": 9, "text": "甲。"}],
        ]
        for records in cases:
            with self.subTest(records=records):
                self.assert_rejected(board, page_sources=records)

    def test_fixed_layout_dialogue_switches(self):
        text = "“别开门！”"
        for layout, caption in (("上文下图", TOP), ("上图下文", BOTTOM)):
            for kind in ("对白", "画外对白", "电话音"):
                with self.subTest(layout=layout, kind=kind):
                    in_caption = page(9, [(text, kind, caption)], layout)
                    in_bubble = page(9, [(text, kind, BUBBLE)], layout)
                    self.assert_rejected(in_caption, text, dialogue_boxes=True)
                    self.assert_clean(in_caption, text, dialogue_boxes=False)
                    self.assert_clean(in_bubble, text, dialogue_boxes=True)
                    self.assert_rejected(in_bubble, text, dialogue_boxes=False)

    def test_multi_layout_defaults_and_explicit_override(self):
        text = "“别开门！”"
        caption = page(9, [(text, "对白", "主画面内上方")], multi=True)
        bubble = page(9, [(text, "对白", BUBBLE)], multi=True)
        self.assert_rejected(caption, text, multi_layout=True)
        self.assert_clean(caption, text, multi_layout=True, dialogue_boxes=False)
        self.assert_clean(bubble, text, multi_layout=True)
        self.assert_rejected(bubble, text, multi_layout=True, dialogue_boxes=False)

    def test_narration_and_inner_voice_cannot_be_bubbles(self):
        for kind in ("旁白", "内心OS", "短信"):
            with self.subTest(kind=kind):
                self.assert_rejected(page(9, [("门锁坏了。", kind, BUBBLE)]),
                                     "门锁坏了。", dialogue_boxes=True)

    def test_fixed_default_keeps_narration_and_quoted_speech(self):
        text = "她说：“别开门！”"
        self.assert_clean(page(9, [(text, "旁白", TOP)]), text)

    def test_fixed_layout_requires_real_single_panel_structure(self):
        board = page(9, [("正文", "旁白", TOP)])
        invalid = [
            board.replace("主画面：\n", ""),
            board.replace("主画面：", "下格："),
            board.replace("景别：中景\n", ""),
            board.replace("文字嵌入：\n", ""),
            board.replace("主画面：", "主画面：\n主画面："),
        ]
        for draft in invalid:
            with self.subTest(draft=draft):
                self.assert_rejected(draft, "正文")

    def test_indented_extra_text_cannot_escape_source_comparison(self):
        for multi in (False, True):
            caption = "主画面内上方" if multi else TOP
            board = page(9, [("正文", "旁白", caption)], multi=multi)
            for indent in (" ", "\t", "　"):
                with self.subTest(multi=multi, indent=indent):
                    extra = f'\n{indent}文字："新增情节。"\n{indent}类型与位置：旁白｜{caption}'
                    self.assert_rejected(board + extra, "正文", multi_layout=multi)

    def test_panel_fields_and_text_must_follow_contract_order(self):
        for multi in (False, True):
            caption = "主画面内上方" if multi else TOP
            board = page(9, [("正文", "旁白", caption)], multi=multi)
            cases = [
                board.replace("文字嵌入：\n", "") + "\n文字嵌入：",
                board.replace("景别：中景\n", "").replace("文字嵌入：", "景别：中景\n文字嵌入："),
            ]
            for draft in cases:
                with self.subTest(multi=multi, draft=draft):
                    self.assert_rejected(draft, "正文", multi_layout=multi)

    def test_sms_on_screen_is_body_and_counted(self):
        sms = "“今晚别回家。”"
        board = page(9, [("她收到短信：", "旁白", TOP), (sms, "短信", SCREEN)])
        _, warnings, stats = self.assert_clean(board, "她收到短信：" + sms)
        self.assertEqual(warnings, [])
        self.assertEqual(stats, [(9, 10)])

    def test_screen_only_panel_satisfies_body_requirement(self):
        text = "“今晚别回家。”"
        for multi in (False, True):
            with self.subTest(multi=multi):
                _, _, stats = self.assert_clean(page(9, [(text, "短信", SCREEN)], multi=multi),
                                                text, multi_layout=multi)
                self.assertEqual(stats, [(9, 5)])

    def test_source_carrier_types_are_not_implicitly_auxiliary(self):
        for kind in ("短信", "系统文字", "UI文字", "屏幕文字", "道具文字", "弹幕", "拟声词"):
            with self.subTest(kind=kind):
                self.assert_clean(page(9, [("原字120元。", kind, "主画面对应载体中央")]), "原字120元。")

    def test_multiple_panels_count_carrier_body_and_preserve_order(self):
        board = "\n".join([
            "第9页 | 消息与反应", "分镜构图：上下两格",
            "上格：", "景别：近景", "画面：手机屏幕。", "文字嵌入：",
            '文字："“今晚别回家。”"', "类型与位置：短信｜上格手机屏幕中央",
            "下格：", "景别：中景", "画面：她停在门外。", "文字嵌入：",
            '文字："她停在门外。"', "类型与位置：旁白｜下格内上方",
        ])
        self.assert_clean(board, "“今晚别回家。”她停在门外。", multi_layout=True)
        self.assert_rejected(board, "她停在门外。“今晚别回家。”", multi_layout=True)

    def test_auxiliary_requires_exact_explicit_registration(self):
        board = page(9, [("她读完通知。", "旁白", TOP), ("120元", "道具文字", "主画面通知中央")])
        self.assert_rejected(board, "她读完通知。")
        _, warnings, stats = self.assert_clean(board, "她读完通知。", auxiliary=[auxiliary(2, "120元")])
        self.assertEqual(len(warnings), 1)
        self.assertEqual(stats, [(9, 5)])

    def test_auxiliary_registration_cannot_hide_missing_source_text(self):
        sms = "“今晚别回家。”"
        board = page(9, [("她收到短信：", "旁白", TOP), (sms, "短信", SCREEN)])
        self.assert_rejected(board, "她收到短信：" + sms, auxiliary=[auxiliary(2, sms)])

    def test_same_literal_is_excluded_by_item_not_substring(self):
        board = page(9, [("收到", "旁白", TOP), ("收到", "UI文字", SCREEN), ("！", "旁白", TOP)])
        _, warnings, stats = self.assert_clean(board, "收到！", auxiliary=[auxiliary(2, "收到")])
        self.assertEqual(stats, [(9, 2)])
        self.assertEqual(len(warnings), 1)

    def test_stale_and_duplicate_records_are_errors(self):
        board = page(9, [("她读完通知。", "旁白", TOP), ("120元", "道具文字", SCREEN)])
        cases = [
            [auxiliary(2, "121元")], [auxiliary(3, "120元")],
            [auxiliary(2, "120元", page_number=12)],
            [auxiliary(2, "120元", panel="上格")],
            [auxiliary(2, "120元"), auxiliary(2, "120元")],
        ]
        for records in cases:
            with self.subTest(records=records):
                self.assert_rejected(board, "她读完通知。", auxiliary=records)

    def test_auxiliary_record_schema(self):
        board = page(9, [("正文", "旁白", TOP)])
        cases = [{}, [None], [{"page": 9}],
                 [dict(auxiliary(2, "字"), page=True)],
                 [dict(auxiliary(2, "字"), item=0)],
                 [dict(auxiliary(2, "字"), basis="  ")],
                 [dict(auxiliary(2, "字"), panel=[])]]
        for records in cases:
            with self.subTest(records=records):
                self.assert_rejected(board, "正文", auxiliary=records)

    def test_auxiliary_cannot_bypass_placement_or_type_validation(self):
        for kind, position in (("未知类型", SCREEN), ("旁白", SCREEN),
                               ("UI文字", "上格手机中央"), ("UI文字", BOTTOM)):
            with self.subTest(kind=kind, position=position):
                board = page(9, [("正文", "旁白", TOP), ("辅助", kind, position)])
                self.assert_rejected(board, "正文", auxiliary=[auxiliary(2, "辅助")])

    def test_auxiliary_only_panel_does_not_count_as_body(self):
        board = page(9, [("发送", "UI文字", SCREEN)], multi=True)
        self.assert_rejected(board, "", multi_layout=True, auxiliary=[auxiliary(1, "发送")])

    def test_carrier_type_does_not_bypass_caption_mode(self):
        self.assert_rejected(page(9, [("短信", "短信", "主画面内上方")]), "短信")
        self.assert_rejected(page(9, [("短信", "短信", TOP)], multi=True), "短信", multi_layout=True)

    def test_local_page_order_even_without_source(self):
        p9 = page(9, [("先发现坏锁。", "旁白", TOP)])
        p10 = page(10, [("再推开门。", "旁白", TOP)])
        self.assert_clean(p9 + "\n" + p10)
        self.assert_rejected(p10 + "\n" + p9)
        # Even source supplied in the same wrong order must not hide bad page order.
        self.assert_rejected(p10 + "\n" + p9, "再推开门。先发现坏锁。")
        self.assert_rejected(p9 + "\n" + p9)
        self.assert_rejected(page(0, [("正文", "旁白", TOP)]))

    def test_malformed_page_headers_cannot_be_merged_into_previous_page(self):
        board = page(9, [("甲", "旁白", TOP)])
        for heading in ("第10页| 标题", "第10页 ｜ 标题", " 第10页 | 标题", "第10页 | ",
                        "第10页：标题", "第10页:标题", "第10页标题", "第10页"):
            with self.subTest(heading=heading):
                draft = board + f'\n{heading}\n文字："乙"\n类型与位置：旁白｜{TOP}'
                result = self.assert_rejected(
                    draft, "甲乙", expected_pages=[9],
                    page_sources=[{"page": 9, "text": "甲乙"}])
                self.assertTrue(any("页标题格式错误" in error for error in result[0]))

    def test_similar_asset_headings_cannot_hide_local_text(self):
        board = page(9, [("甲", "旁白", TOP)])
        for heading in ("二.角色设定说明", "二.角色设定", "二.角色设定 "):
            with self.subTest(heading=heading):
                draft = board + f'\n{heading}\n文字："新增情节。"\n类型与位置：旁白｜{TOP}'
                self.assert_rejected(
                    draft, "甲", expected_pages=[9],
                    page_sources=[{"page": 9, "text": "甲"}])

    def test_text_fields_before_first_page_are_rejected(self):
        board = page(9, [("甲", "旁白", TOP)])
        for indent in ("", " ", "\t", "　"):
            for field in ('文字："新增情节。"', f"类型与位置：旁白｜{TOP}"):
                for source in (None, "甲"):
                    with self.subTest(indent=indent, field=field, source=source):
                        result = self.assert_rejected(
                            indent + field + "\n" + board, source, expected_pages=[9])
                        self.assertTrue(any("第1行" in error for error in result[0]))

    def test_full_v1_asset_sections_do_not_hide_text_fields(self):
        extra = f'文字："新增情节。"\n类型与位置：旁白｜{TOP}'
        drafts = (full_v1(characters=extra), full_v1(scenes=extra),
                  full_v1() + "\n" + extra)
        for draft in drafts:
            for full_check in (False, True):
                with self.subTest(draft=draft, full_check=full_check):
                    self.assert_rejected(draft, "门关着。", full_v1=full_check)

    def test_structure_words_inside_body_remain_literal(self):
        literal = "第10页：二.角色设定说明，写着【悠悠漫完整分镜导入V1】。"
        self.assert_clean(
            page(9, [(literal, "旁白", TOP)]), literal, expected_pages=[9],
            page_sources=[{"page": 9, "text": literal}])
        self.assert_clean(full_v1(page(1, [(literal, "旁白", TOP)])), literal, full_v1=True)

    def test_complete_asset_boundary_remains_supported(self):
        for full_check in (False, True):
            with self.subTest(full_check=full_check):
                self.assert_clean(full_v1(), "门关着。", full_v1=full_check)

    def test_cli_rejects_hidden_text_and_malformed_page_headers(self):
        board = page(9, [("甲", "旁白", TOP)])
        cases = (
            (board + f'\n二.角色设定说明\n文字："乙"\n类型与位置：旁白｜{TOP}', "甲"),
            (board + f'\n第10页：标题\n文字："乙"\n类型与位置：旁白｜{TOP}', "甲乙"),
        )
        with tempfile.TemporaryDirectory(prefix="xiaoshuoman_boundary_audit_") as directory:
            folder = Path(directory)
            for draft, source in cases:
                with self.subTest(draft=draft):
                    (folder / "draft.md").write_text(draft, encoding="utf-8")
                    (folder / "source.txt").write_text(source, encoding="utf-8")
                    (folder / "locked.json").write_text(
                        json.dumps([{"page": 9, "text": source}], ensure_ascii=False),
                        encoding="utf-8")
                    result = subprocess.run(
                        [sys.executable, "-B", str(ROOT / "scripts/audit_text.py"),
                         str(folder / "draft.md"), "--source", str(folder / "source.txt"),
                         "--pages", "9", "--page-sources", str(folder / "locked.json")],
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertNotIn("检查通过", result.stdout)

    def test_disjoint_pages_and_requested_coverage(self):
        board = page(9, [("甲", "旁白", TOP)]) + "\n" + page(12, [("乙", "旁白", TOP)])
        self.assert_clean(board, "甲乙", expected_pages=[9, 12])
        self.assert_rejected(board, "甲乙", expected_pages=[9, 10, 11, 12])
        self.assert_rejected(board, "甲乙", expected_pages=[9])
        self.assert_rejected(board, "甲中间未交付内容乙", expected_pages=[9, 12])

    def test_complete_wrapper_still_requires_one_through_n(self):
        board = "【悠悠漫完整分镜导入V1】\n" + page(1, [("甲", "旁白", TOP)]) + "\n" + page(2, [("乙", "旁白", TOP)])
        self.assert_clean(board, "甲乙")
        self.assert_rejected("【悠悠漫完整分镜导入V1】\n" + page(9, [("甲", "旁白", TOP)]), "甲", expected_pages=[9])

    def test_page_argument_parser(self):
        self.assertEqual(checker.parse_pages("9-10, 12"), [9, 10, 12])
        self.assertEqual(checker.parse_pages("9-12"), [9, 10, 11, 12])
        for invalid in ("", "0", "9-8", "9,9", "12,9", "9-10,10", "9,,12", "abc"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(argparse.ArgumentTypeError):
                    checker.parse_pages(invalid)

    def test_authorized_quote_baseline_is_not_global_normalization(self):
        converted = "她说：“别开门！”"
        board = page(9, [(converted, "旁白", TOP)])
        self.assert_clean(board, converted)
        self.assert_rejected(board, '她说："别开门！"')
        self.assert_rejected(board, "她说：“别开门。”")
        self.assert_rejected(page(9, [('她说："别开门！"', "旁白", TOP)]))

    def test_only_source_line_breaks_are_ignored(self):
        board = page(9, [("甲 乙。", "旁白", TOP)])
        self.assert_clean(board, "甲 \r\n乙。")
        self.assert_rejected(board, "甲乙。")
        self.assert_rejected(board, "甲 乙！")

    def test_outside_reference_word_counts_do_not_reject_pages(self):
        for count in (25, 52):
            with self.subTest(count=count):
                literal = "字" * count
                _, _, stats = self.assert_clean(page(9, [(literal, "旁白", TOP)]), literal)
                self.assertEqual(stats, [(9, count)])

    def test_documented_cli_and_scope_report(self):
        args = [sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts/audit_text.py"),
                str(ROOT / "assets/example_v1.md"), "--source", str(ROOT / "assets/example_source.txt"),
                "--auxiliary", str(ROOT / "assets/example_auxiliary.json"), "--pages", "1-2"]
        result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("对应制作正文逐字一致", result.stdout)
        self.assertIn("指定页码范围与顺序一致", result.stdout)
        self.assertIn("来源与权限须单独审读", result.stdout)
        self.assertNotIn("原文逐字一致", result.stdout)

    def test_cli_without_source_does_not_claim_fidelity_or_scope(self):
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts/audit_text.py"),
                                 str(ROOT / "assets/example_rent_v1.md")],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("未验证整稿正文保真", result.stdout)
        self.assertIn("未验证任务范围齐全", result.stdout)
        self.assertIn("未启用完整V1字段与引用检查", result.stdout)
        self.assertIn("未验证逐页正文归属", result.stdout)

    def test_cli_full_v1_two_panels_and_locked_page_scope(self):
        board = full_v1(two_panel_page(1) + "\n" + two_panel_page(2))
        with tempfile.TemporaryDirectory(prefix="xiaoshuoman_full_audit_") as directory:
            folder = Path(directory)
            (folder / "draft.md").write_text(board, encoding="utf-8")
            (folder / "locked.json").write_text(
                json.dumps([{"page": 1, "text": "甲。乙。"}], ensure_ascii=False), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-B", str(ROOT / "scripts/audit_text.py"),
                 str(folder / "draft.md"), "--full-v1", "--two-panels", "--pages", "1-2",
                 "--page-sources", str(folder / "locked.json")],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("完整V1标记、栏目、必填字段及已列资产名称/形象引用存在性通过", result.stdout)
            self.assertIn("未验证整稿正文保真", result.stdout)
            self.assertIn("登记锁定页（1）与逐页来源逐字一致，仅证明这些页的正文归属", result.stdout)
            self.assertNotIn("登记锁定页（1、2）", result.stdout)
            self.assertIn("不代表权限、语义、应建资产是否齐全", result.stdout)
            self.assertIn("实际导入", result.stdout)

    def test_cli_two_panel_and_multi_layout_flags_are_exclusive(self):
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "scripts/audit_text.py"), "unused.md",
             "--multi-layout", "--two-panels"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        self.assertEqual(result.returncode, 2)

    def test_cli_empty_locked_pages_does_not_claim_page_fidelity(self):
        board = page(9, [("正文", "旁白", TOP)])
        output = io.StringIO()
        with patch.object(sys, "argv", ["audit_text.py", "draft.md", "--page-sources", "locked.json"]):
            with patch.object(Path, "read_text", side_effect=[board, "[]"]), redirect_stdout(output):
                self.assertEqual(checker.main(), 0)
        self.assertIn("未登记锁定页，未验证逐页正文归属", output.getvalue())

    def test_cli_rejects_invalid_page_source_json_and_null(self):
        board = page(9, [("正文", "旁白", TOP)])
        for bad_json in ("{broken", "null"):
            with self.subTest(bad_json=bad_json), patch.object(sys, "argv", ["audit_text.py", "draft.md", "--page-sources", "locked.json"]):
                with patch.object(Path, "read_text", side_effect=[board, bad_json]), redirect_stdout(io.StringIO()):
                    self.assertEqual(checker.main(), 1)

    def test_cli_handles_utf8_auxiliary_on_cp936_stdout(self):
        with tempfile.TemporaryDirectory(prefix="xiaoshuoman_audit_") as directory:
            folder = Path(directory)
            (folder / "draft.md").write_text(
                page(9, [("正文", "旁白", TOP), ("❤️", "UI文字", SCREEN)]), encoding="utf-8")
            (folder / "source.txt").write_text("正文", encoding="utf-8")
            (folder / "aux.json").write_text(
                json.dumps([auxiliary(2, "❤️")], ensure_ascii=False), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-B", str(ROOT / "scripts/audit_text.py"),
                 str(folder / "draft.md"), "--source", str(folder / "source.txt"),
                 "--auxiliary", str(folder / "aux.json")],
                env=dict(os.environ, PYTHONIOENCODING="cp936"),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("❤️", result.stdout)
            self.assertIn("检查通过", result.stdout)

    def test_cli_invalid_page_range_returns_argument_error(self):
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts/audit_text.py"),
                                 str(ROOT / "assets/example_rent_v1.md"), "--pages", "12,9"],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        self.assertEqual(result.returncode, 2)

    def test_cli_rejects_invalid_auxiliary_json_and_null(self):
        board = page(9, [("正文", "旁白", TOP)])
        for bad_json in ("{broken", "null"):
            with self.subTest(bad_json=bad_json), patch.object(sys, "argv", ["audit_text.py", "draft.md", "--auxiliary", "aux.json"]):
                with patch.object(Path, "read_text", side_effect=[board, bad_json]), redirect_stdout(io.StringIO()):
                    self.assertEqual(checker.main(), 1)


if __name__ == "__main__":
    unittest.main()

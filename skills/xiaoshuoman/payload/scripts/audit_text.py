#!/usr/bin/env python3
"""Read-only audit of source fidelity and xiaoshuoman page/panel structure."""

import argparse
import json
from pathlib import Path
import re
import sys
import unicodedata


PAGE = re.compile(r"^第(\d+)页 \| ([^\r\n]+)$", re.MULTILINE)
BODY = re.compile(r'文字："([^"\r\n]+)"')
PLACEMENT = re.compile(r"类型与位置：([^｜\r\n]+)｜([^｜\r\n]+)")
COMPOSITIONS = {
    "单页大图": ("主画面",),
    "上下两格": ("上格", "下格"),
    "上小下大": ("上格", "下格"),
    "上大下小": ("上格", "下格"),
    "两小一大": ("小格1", "小格2", "大格"),
    "一大两小": ("大格", "小格1", "小格2"),
    "三格递进": ("第一格", "第二格", "第三格"),
}
PANEL_NAMES = sorted({name for names in COMPOSITIONS.values() for name in names})
PANEL = re.compile(r"(" + "|".join(PANEL_NAMES) + r")：")
REGION = re.compile(r"(" + "|".join(PANEL_NAMES) + r")(.+)")
LAYOUTS = {
    "上文下图。": "主画面上方文字区",
    "上图下文。": "主画面下方文字区",
}
TEXT_REGIONS = tuple(LAYOUTS.values())
DIALOGUE_REGION = "主画面配图对话框"
DIALOGUE_TYPES = {"对白", "画外对白", "电话音"}
TYPES = {
    "旁白", "对白", "画外对白", "电话音", "内心OS", "短信",
    "系统文字", "UI文字", "屏幕文字", "道具文字", "弹幕", "拟声词",
}
# Display types that may use a carrier/overlay position. This is NOT a
# classification of source membership: carrier text is body text by default.
CARRIER_TYPES = TYPES - {"旁白", "内心OS"} - DIALOGUE_TYPES
FULL_MARKERS = (
    "【悠悠漫完整分镜导入V1】", "一.分镜", "【逐页分镜】",
    "二.角色设定", "【角色设定】", "三.场景设定", "【场景设定】", "【导入结束】",
)
PAGE_CHARACTERS = re.compile(r"【出场角色—([^\r\n]+)】")
PAGE_SCENE = re.compile(r"【场景描述：([^\r\n]+)】")
CHARACTER_REFERENCE = re.compile(r"([^（）、]+)（([^（）、]+)）")


def net_count(text):
    """Count letters (including Han) and numbers, not punctuation or whitespace."""
    return sum(unicodedata.category(char)[0] in "LN" for char in text)


def continuous(text):
    """Source line breaks are layout; spaces and punctuation remain significant."""
    return text.replace("\r", "").replace("\n", "")


def parse_pages(value):
    """Parse task-selected pages without sorting or silently deduplicating."""
    pages = []
    for part in value.split(","):
        match = re.fullmatch(r"([1-9][0-9]*)(?:\s*-\s*([1-9][0-9]*))?", part.strip())
        if not match:
            raise argparse.ArgumentTypeError("页码范围须为正整数单页或区间，例如9-10,12")
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) else start
        if end < start or (pages and start <= pages[-1]):
            raise argparse.ArgumentTypeError("指定页码须严格递增、不重复，区间不能倒序")
        pages.extend(range(start, end + 1))
    return pages


def auxiliary_index(records):
    """Validate explicit exceptions; source/permission evidence needs review."""
    if records is None:
        return {}, []
    if not isinstance(records, list):
        return {}, ["辅助文字核对记录须为JSON数组"]
    indexed, errors = {}, []
    required = {"page", "panel", "item", "text", "basis"}
    for ordinal, record in enumerate(records, 1):
        label = f"辅助记录第{ordinal}项"
        if not isinstance(record, dict) or not required.issubset(record):
            errors.append(f"{label}须包含page、panel、item、text、basis")
            continue
        valid = (
            type(record["page"]) is int and record["page"] > 0
            and isinstance(record["panel"], str) and record["panel"] in PANEL_NAMES
            and type(record["item"]) is int and record["item"] > 0
            and isinstance(record["text"], str) and bool(record["text"])
            and isinstance(record["basis"], str) and bool(record["basis"].strip())
        )
        if not valid:
            errors.append(f"{label}须有正整数页码及项序号、合法格名、非空原字及依据")
            continue
        key = (record["page"], record["panel"], record["item"])
        if key in indexed:
            errors.append(f"{label}重复登记第{key[0]}页{key[1]}第{key[2]}项")
            continue
        indexed[key] = record
    return indexed, errors


def page_source_index(records):
    """Index only explicitly supplied locked pages, without inferring new locks."""
    if records is None:
        return {}, []
    if not isinstance(records, list):
        return {}, ["逐页来源记录须为JSON数组"]
    indexed, errors = {}, []
    for ordinal, record in enumerate(records, 1):
        label = f"逐页来源第{ordinal}项"
        if not isinstance(record, dict) or not {"page", "text"}.issubset(record):
            errors.append(f"{label}须包含page、text")
            continue
        if not (type(record["page"]) is int and record["page"] > 0
                and isinstance(record["text"], str) and record["text"]):
            errors.append(f"{label}须有正整数页码和非空正文字符串")
            continue
        number = record["page"]
        if number in indexed:
            errors.append(f"{label}重复登记第{number}页")
            continue
        indexed[number] = record["text"]
    return indexed, errors


def text_difference(expected, actual, label):
    expected = continuous(expected)
    if expected == actual:
        return None
    offset = next((i for i, pair in enumerate(zip(expected, actual))
                   if pair[0] != pair[1]), min(len(expected), len(actual)))
    start = max(0, offset - 10)
    return (f"{label}不一致，首个差异在第{offset + 1}个字符（含标点空格）；"
            f"制作正文附近={expected[start:offset + 20]!r}；"
            f"分镜附近={actual[start:offset + 20]!r}")


def asset_blocks(lines, name_field, label, errors):
    """Keep every nonblank line so malformed or misplaced fields cannot vanish."""
    blocks = []
    for line in lines:
        if not line.strip():
            continue
        if line.startswith(name_field):
            blocks.append([line])
        elif blocks:
            blocks[-1].append(line)
        else:
            errors.append(f"{label}栏目中存在卡片外字段：{line}")
    return blocks


def audit_full_v1(text):
    """Check deterministic V1 syntax/references, not visual asset requirements."""
    errors, positions = [], []
    lines = text.splitlines()
    for marker in FULL_MARKERS:
        found = [i for i, line in enumerate(lines) if line == marker]
        if len(found) != 1:
            errors.append(f"完整V1须有且仅有一个独立行标记：{marker}")
        positions.append(found[0] if len(found) == 1 else None)
    if any(position is None for position in positions):
        return errors
    if positions != sorted(positions):
        return errors + ["完整V1标记须按起始、分镜、角色设定、场景设定、结束顺序排列"]
    start, story_heading, story_tag, role_heading, role_tag, scene_heading, scene_tag, end = positions
    if any(line.strip() for line in lines[:start] + lines[end + 1:]):
        errors.append("完整V1起始与结束标记之外不能有内容")
    for left, right in ((start, story_heading), (story_heading, story_tag),
                        (role_heading, role_tag), (scene_heading, scene_tag)):
        if any(line.strip() for line in lines[left + 1:right]):
            errors.append(f"{FULL_MARKERS[positions.index(left)]}与后续标记之间不能有额外内容")

    characters = {}
    for block in asset_blocks(lines[role_tag + 1:scene_heading], "角色名：", "角色设定", errors):
        name = block[0][len("角色名："):]
        label = f"角色{name or '（空名）'}"
        if not name.strip() or name != name.strip() or name == "无":
            errors.append(f"{label}须使用非空且非“无”的准确名称，名称首尾不能有空白")
        if name in characters:
            errors.append(f"角色名重复定义：{name}")
        shapes = set()
        characters[name] = shapes
        prefixes = ("角色名：", "外貌：", "气质：")
        if len(block) < 5 or any(not line.startswith(prefix)
                                 for line, prefix in zip(block, prefixes)):
            errors.append(f"{label}须依次包含角色名、外貌、气质及至少一组形象、服装")
        if len(block) < 2 or not block[1].startswith("外貌：") or not block[1][3:].strip():
            errors.append(f"{label}外貌字段须非空")
        if len(block) < 3 or not block[2].startswith("气质："):
            errors.append(f"{label}须有气质字段，值可空")
        remainder = block[3:]
        if len(remainder) % 2:
            errors.append(f"{label}形象与服装须相邻成对")
        for i in range(0, len(remainder), 2):
            pair = remainder[i:i + 2]
            if (len(pair) != 2 or not pair[0].startswith("形象：")
                    or not pair[1].startswith("服装：")):
                errors.append(f"{label}形象与服装字段缺失、重复或顺序错误")
                continue
            shape = pair[0][3:]
            if not shape.strip() or shape != shape.strip():
                errors.append(f"{label}形象名须非空且首尾无空白")
            if i == 0 and shape != "默认形象":
                errors.append(f"{label}第一形象须为默认形象")
            if shape in shapes:
                errors.append(f"{label}形象重复定义：{shape}")
            shapes.add(shape)
            if not pair[1][3:].strip():
                errors.append(f"{label}形象{shape}服装字段须非空")

    scenes = set()
    for block in asset_blocks(lines[scene_tag + 1:end], "场景名：", "场景设定", errors):
        name = block[0][len("场景名："):]
        if not name.strip() or name != name.strip() or name == "无":
            errors.append("场景须使用非空且非“无”的准确名称，名称首尾不能有空白")
        if name in scenes:
            errors.append(f"场景名重复定义：{name}")
        scenes.add(name)
        prefixes = ("场景名：", "固定描述：", "参考图要求：")
        if len(block) != 3 or any(not line.startswith(prefix)
                                  for line, prefix in zip(block, prefixes)):
            errors.append(f"场景{name}须依次且各一次包含场景名、固定描述、参考图要求")
        for prefix in prefixes[1:]:
            values = [line[len(prefix):] for line in block if line.startswith(prefix)]
            if len(values) != 1 or not values[0].strip():
                errors.append(f"场景{name}{prefix}须有且仅有一行非空值")

    page_lines = [(i, PAGE.fullmatch(line)) for i, line in enumerate(lines) if PAGE.fullmatch(line)]
    for i, match in page_lines:
        if not match.group(2).strip():
            errors.append(f"第{match.group(1)}页页面标题须非空")
        if not story_tag < i < role_heading:
            errors.append(f"第{match.group(1)}页必须位于分镜栏目内")
    in_story = [(i, match) for i, match in page_lines if story_tag < i < role_heading]
    first_page = in_story[0][0] if in_story else role_heading
    if any(line.strip() for line in lines[story_tag + 1:first_page]):
        errors.append("逐页分镜标记后、首个页标题前不能有额外字段")
    for p, (begin, match) in enumerate(in_story):
        stop = in_story[p + 1][0] if p + 1 < len(in_story) else role_heading
        section = lines[begin + 1:stop]
        label = f"第{match.group(1)}页"
        fields = (("【出场角色", PAGE_CHARACTERS), ("【场景描述", PAGE_SCENE),
                  ("【画面描述", re.compile(r"【画面描述】")))
        field_positions, references = [], []
        for prefix, pattern in fields:
            values = [(i, pattern.fullmatch(line)) for i, line in enumerate(section)
                      if line.startswith(prefix)]
            if len(values) != 1 or values[0][1] is None:
                errors.append(f"{label}{prefix}字段须正确填写且各出现一次")
                references.append(None)
                continue
            field_positions.append(values[0][0])
            references.append(values[0][1])
        compositions = [i for i, line in enumerate(section) if line.startswith("分镜构图：")]
        if (len(field_positions) == 3 and len(compositions) == 1
                and not field_positions[0] < field_positions[1] < field_positions[2] < compositions[0]):
            errors.append(f"{label}须依次填写出场角色、场景描述、画面描述，再写分镜构图")
        panel_positions = [i for i, line in enumerate(section) if PANEL.fullmatch(line)]
        if compositions and panel_positions and compositions[0] >= panel_positions[0]:
            errors.append(f"{label}分镜构图须位于首个格名之前")
        known_prefixes = ("分镜构图：", "景别：", "画面：", "文字嵌入：", "文字：", "类型与位置：")
        for line in section:
            if (line.strip() and not line.startswith(known_prefixes)
                    and not PANEL.fullmatch(line)
                    and not any(pattern.fullmatch(line) for _, pattern in fields)):
                errors.append(f"{label}存在无法识别或位置错误的字段：{line}")
        if references[0] is not None:
            value = references[0].group(1)
            if value != "无":
                seen = set()
                for reference in value.split("、"):
                    entry = CHARACTER_REFERENCE.fullmatch(reference)
                    if not entry:
                        errors.append(f"{label}角色引用格式错误：{reference}")
                        continue
                    name, shape = entry.groups()
                    if (name, shape) in seen:
                        errors.append(f"{label}角色及形象引用重复：{reference}")
                    seen.add((name, shape))
                    if name not in characters:
                        errors.append(f"{label}引用未定义角色：{name}")
                    elif shape not in characters[name]:
                        errors.append(f"{label}引用角色{name}未定义形象：{shape}")
        if references[1] is not None:
            name = references[1].group(1)
            if name != "无" and name not in scenes:
                errors.append(f"{label}引用未定义场景：{name}")
    return errors


def audit_page(lines, number, dialogue_boxes, multi_layout, auxiliary_records=None,
               two_panels=False):
    errors, body_text, auxiliary = [], [], []
    auxiliary_records = auxiliary_records or {}
    label = f"第{number}页"
    field_prefixes = ("分镜构图：", "景别：", "画面：", "文字嵌入：", "文字：", "类型与位置：")
    for line in lines:
        candidate = line.lstrip()
        if line != candidate and (candidate.startswith(field_prefixes)
                                  or PANEL.fullmatch(candidate)):
            errors.append(f"{label}字段或格名须从行首开始，不能缩进：{candidate}")
    layouts = [line[len("分镜构图："):] for line in lines
               if line.startswith("分镜构图：")]
    allowed = ({"上下两格": COMPOSITIONS["上下两格"]} if two_panels else
               COMPOSITIONS if multi_layout else {"单页大图": ("主画面",)})
    layout = layouts[0] if len(layouts) == 1 else None
    if layout not in allowed:
        errors.append(f"{label}须有且仅有一个当前模式支持的构图标签")

    panels, owners = [], {}
    current = None
    for i, line in enumerate(lines):
        panel = PANEL.fullmatch(line)
        if panel:
            current = panel.group(1)
            panels.append((i, current))
        owners[i] = current

    text_region = None
    expected = allowed.get(layout, ())
    if tuple(name for _, name in panels) != expected or not panels:
        errors.append(f"{label}格名或格序与构图不符，应为{'、'.join(expected)}")
    first = panels[0][0] if panels else len(lines)
    if any(line.startswith(("景别：", "画面：", "文字嵌入："))
           for line in lines[:first]):
        errors.append(f"{label}景别、画面及文字嵌入须位于所属格名之后")
    for p, (start, name) in enumerate(panels):
        end = panels[p + 1][0] if p + 1 < len(panels) else len(lines)
        section = lines[start + 1:end]
        for field in ("景别：", "画面："):
            values = [line[len(field):] for line in section if line.startswith(field)]
            if len(values) != 1 or not values[0].strip():
                errors.append(f"{label}{name}须有且仅有一行非空{field}")
        if section.count("文字嵌入：") != 1:
            errors.append(f"{label}{name}须有且仅有一个文字嵌入字段")
        fields = ("景别：", "画面：", "文字嵌入：")
        field_order = [field for line in section for field in fields if line.startswith(field)]
        if field_order != list(fields):
            errors.append(f"{label}{name}字段须按景别、画面、文字嵌入顺序排列")
        if "文字嵌入：" in section:
            embedded = section.index("文字嵌入：")
            if any(line.startswith("文字：") for line in section[:embedded]):
                errors.append(f"{label}{name}文字项须位于文字嵌入字段之后")
    if not multi_layout:
        pictures = [line[3:] for line in lines if line.startswith("画面：")]
        text_region = next((region for prefix, region in LAYOUTS.items()
                            if len(pictures) == 1 and pictures[0].startswith(prefix)), None)
        if text_region is None:
            errors.append(f"{label}须有且仅有一行画面，并以布局标识“上文下图。”或“上图下文。”开头")

    bodies = [i for i, line in enumerate(lines) if line.startswith("文字：")]
    positions = [i for i, line in enumerate(lines) if line.startswith("类型与位置：")]
    if positions != [i + 1 for i in bodies]:
        errors.append(f"{label}文字与类型位置没有按相邻双行一一配对")
    body_counts = {name: 0 for _, name in panels}
    item_counts = {}
    for i in bodies:
        expected_owner = owners[i]
        item_counts[expected_owner] = item_counts.get(expected_owner, 0) + 1
        key = (number, expected_owner, item_counts[expected_owner])
        body = BODY.fullmatch(lines[i])
        place = PLACEMENT.fullmatch(lines[i + 1]) if i + 1 < len(lines) else None
        region = REGION.fullmatch(place.group(2)) if place else None
        if not body or not place or not region:
            errors.append(f"{label}文字项格式错误（单行正文、半角引号、一个全角竖线、所属格名）")
            continue
        kind, location = place.groups()
        owner = region.group(1)
        if kind not in TYPES:
            errors.append(f"{label}未知文字类型：{kind}")
        if owner != expected_owner:
            errors.append(f"{label}文字归属错误：位于{expected_owner or '格外'}，位置却指向{owner}")
        captions = (owner + "内上方",) if multi_layout else TEXT_REGIONS
        dialogue_region = owner + "配图对话框" if multi_layout else DIALOGUE_REGION
        if location.startswith(captions):
            if not multi_layout and text_region and not location.startswith(text_region):
                errors.append(f"{label}正文位置与所选排版不一致，应使用{text_region}")
            if dialogue_boxes and kind in DIALOGUE_TYPES:
                errors.append(f"{label}{owner}已开启对白框，所标注的对白应放入本格配图对话框")
        elif location.startswith(dialogue_region):
            if not dialogue_boxes:
                errors.append(f"{label}含独立对话框，但当前未启用对话框模式")
            if kind not in DIALOGUE_TYPES:
                errors.append(f"{label}对话框文字类型不正确：{kind}")
        elif location.startswith(TEXT_REGIONS + (owner + "内上方",)):
            errors.append(f"{label}{owner}文字区位置不属于当前排版模式")
        elif kind not in CARRIER_TYPES:
            errors.append(f"{label}{owner}正文位置应使用{captions[0]}或{dialogue_region}")

        # Format and placement are checked even for explicitly excluded items.
        # A screen/prop location alone never removes text from comparison.
        record = auxiliary_records.get(key)
        if record is not None:
            if body.group(1) == record["text"]:
                auxiliary.append(key)
                continue
            errors.append(f"{label}{expected_owner}第{key[2]}项与辅助记录原字不一致")
        body_text.append(body.group(1))
        if expected_owner in body_counts:
            body_counts[expected_owner] += 1
    if multi_layout:
        for name, count in body_counts.items():
            if count == 0:
                errors.append(f"{label}{name}未找到正文文字项")
    if not body_text:
        errors.append(f"{label}未找到正文文字项")
    return errors, body_text, auxiliary


def audit_text(storyboard, source=None, dialogue_boxes=None, multi_layout=False,
               auxiliary=None, expected_pages=None, full_v1=False,
               two_panels=False, page_sources=None):
    # None follows the mode default; explicit True/False always takes precedence.
    dialogue_boxes = multi_layout if dialogue_boxes is None else dialogue_boxes
    text = storyboard.replace("\r\n", "\n").replace("\r", "\n")
    auxiliary_records, errors = auxiliary_index(auxiliary)
    locked_pages, record_errors = page_source_index(page_sources)
    errors.extend(record_errors)
    if multi_layout and two_panels:
        errors.append("多构图与固定上下两格模式不能同时启用")
    if full_v1:
        errors.extend(audit_full_v1(text))
    warnings, stats, combined = [], [], []
    lines = text.splitlines()
    has_full_marker = FULL_MARKERS[0] in lines
    # Local pages have no asset boundary. In a complete file, only the exact
    # standalone V1 heading can end the storyboard section.
    story_end = next((i for i, line in enumerate(lines) if line == "二.角色设定"),
                     len(lines)) if has_full_marker else len(lines)
    matches = []
    for i, line in enumerate(lines):
        match = PAGE.fullmatch(line)
        if re.match(r"^\s*第\d+页", line) and not match:
            errors.append(f"第{i + 1}行页标题格式错误，应为第X页 | 标题：{line}")
        if match:
            matches.append((i, match))
    if not matches:
        return errors + ["未发现有效页标题：第X页 | 标题"], [], []
    seen, matched_auxiliary, checked_lines = set(), set(), set()
    numbers = [int(match.group(1)) for _, match in matches]
    for index, (begin, match) in enumerate(matches):
        number = numbers[index]
        if number < 1:
            errors.append("页码须为正整数")
        if number in seen:
            errors.append(f"第{number}页页码重复")
        if index and number < numbers[index - 1]:
            errors.append(f"页码须按文件顺序严格递增：第{numbers[index - 1]}页后出现第{number}页")
        seen.add(number)
        end = min(matches[index + 1][0] if index + 1 < len(matches) else len(lines),
                  story_end)
        checked_lines.update(range(begin + 1, end))
        page_errors, body_text, auxiliary_keys = audit_page(
            lines[begin + 1:end], number, dialogue_boxes, multi_layout or two_panels,
            auxiliary_records, two_panels=two_panels)
        errors.extend(page_errors)
        joined = "".join(body_text)
        combined.append(joined)
        if number in locked_pages:
            difference = text_difference(locked_pages[number], joined,
                                         f"第{number}页正文与所提供的逐页来源")
            if difference:
                errors.append(difference)
        count = net_count(joined)
        stats.append((number, count))
        for key in auxiliary_keys:
            matched_auxiliary.add(key)
            record = auxiliary_records[key]
            warnings.append(
                f"第{number}页{key[1]}第{key[2]}项辅助文字{record['text']!r}"
                f"（{net_count(record['text'])}个净字）未纳入正文拼合；"
                f"依据记录={record['basis']!r}；来源与权限须单独审读"
            )
    # Text fields outside all checked page blocks must never disappear from
    # source comparison, including before the first page and in asset sections.
    for i, line in enumerate(lines):
        if (line.lstrip().startswith(("文字嵌入：", "文字：", "类型与位置："))
                and i not in checked_lines):
            errors.append(f"第{i + 1}行文字字段未归入分镜页，不能跳过检查：{line}")
    for key in auxiliary_records:
        if key not in matched_auxiliary:
            errors.append(f"辅助记录未准确命中第{key[0]}页{key[1]}第{key[2]}项及原字")
    for number in locked_pages:
        if number not in seen:
            errors.append(f"逐页来源登记的第{number}页未在分镜中找到")
    if has_full_marker:
        if numbers != list(range(1, len(numbers) + 1)):
            errors.append("完整稿页码必须从1连续递增；局部稿不应套完整导入外壳")
    if expected_pages is not None and numbers != list(expected_pages):
        missing = [number for number in expected_pages if number not in seen]
        extra = [number for number in numbers if number not in expected_pages]
        errors.append(f"页码与指定范围或顺序不一致；缺页={missing}；范围外页={extra}")
    if source is not None:
        difference = text_difference(source, "".join(combined), "正文与所提供的制作正文")
        if difference:
            errors.append(difference)
    return errors, warnings, stats


def main():
    # Windows pipe output may otherwise use CP936 and crash on valid UTF-8 text.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("storyboard", type=Path, help="UTF-8分镜文件")
    parser.add_argument("--source", type=Path, help="预先确定的对应范围UTF-8制作正文，不自动转换标点")
    parser.add_argument("--auxiliary", type=Path, help="稿外辅助文字核对JSON数组；未登记的文字全部计入正文")
    parser.add_argument("--pages", type=parse_pages, help="任务指定的页码范围，例如9-12或9,12；须递增且不重复")
    parser.add_argument("--page-sources", type=Path,
                        help='锁定页的UTF-8 JSON数组，如[{"page":9,"text":"本页正文"}]；只比对登记页')
    parser.add_argument("--full-v1", action="store_true",
                        help="增加完整V1标记、栏目、页级字段、资产字段及名称/形象引用存在性检查")
    layout = parser.add_mutually_exclusive_group()
    layout.add_argument("--multi-layout", action="store_true",
                        help="校验七种多构图，按文件页、格、文字项顺序拼合制作正文；对白框默认开启")
    layout.add_argument("--two-panels", action="store_true",
                        help="只接受固定上下两格，每格须有正文；对白框默认关闭")
    dialogue = parser.add_mutually_exclusive_group()
    dialogue.add_argument("--dialogue-boxes", action="store_true", default=None,
                          help="明确开启独立对白框，覆盖模式默认值")
    dialogue.add_argument("--no-dialogue-boxes", action="store_false", dest="dialogue_boxes",
                          help="明确关闭独立对白框，覆盖模式默认值")
    args = parser.parse_args()
    try:
        storyboard = args.storyboard.read_text(encoding="utf-8-sig")
        source = args.source.read_text(encoding="utf-8-sig") if args.source else None
        auxiliary = json.loads(args.auxiliary.read_text(encoding="utf-8-sig")) if args.auxiliary else None
        if args.auxiliary and auxiliary is None:
            print("读取失败：辅助文字核对记录须为JSON数组，不能为null")
            return 1
        page_sources = json.loads(args.page_sources.read_text(encoding="utf-8-sig")) if args.page_sources else None
        if args.page_sources and page_sources is None:
            print("读取失败：逐页来源记录须为JSON数组，不能为null")
            return 1
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"读取失败：{exc}")
        return 1
    errors, warnings, stats = audit_text(storyboard, source,
                                       dialogue_boxes=args.dialogue_boxes,
                                       multi_layout=args.multi_layout,
                                       auxiliary=auxiliary, expected_pages=args.pages,
                                       full_v1=args.full_v1, two_panels=args.two_panels,
                                       page_sources=page_sources)
    for number, count in stats:
        print(f"第{number}页：正文{count}个净字")
    for warning in warnings:
        print(f"提示：{warning}")
    for error in errors:
        print(f"错误：{error}")
    if errors:
        return 1
    scope = "与所提供的对应制作正文逐字一致；" if source is not None else "未提供整稿制作正文，未验证整稿正文保真；"
    pages_scope = "指定页码范围与顺序一致；" if args.pages is not None else "未提供指定页码范围，未验证任务范围齐全；"
    if page_sources:
        locked = "、".join(str(record["page"]) for record in page_sources)
        locked_scope = f"登记锁定页（{locked}）与逐页来源逐字一致，仅证明这些页的正文归属；"
    else:
        locked_scope = "未登记锁定页，未验证逐页正文归属；"
    full_scope = ("完整V1标记、栏目、必填字段及已列资产名称/形象引用存在性通过；"
                  if args.full_v1 else "未启用完整V1字段与引用检查；")
    print(f"检查通过：结构子集及页序通过；{full_scope}{scope}{pages_scope}{locked_scope}净字数仅作统计。"
          "辅助文字依据须另行审读，不代表权限、语义、应建资产是否齐全、实际读序、实际导入、实际行宽或成图通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

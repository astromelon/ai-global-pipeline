"""eval_into_format.py 단위 테스트.

SKILL.md가 단일 진실원천이므로 항목 이름·템플릿 제목을 테스트에 적지 않고
SKILL.md 파싱 결과에서 동적으로 가져와 검증한다.

실행: python test_eval_into_format.py -v
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import eval_into_format as E  # noqa: E402

SCRIPT = HERE / "eval_into_format.py"
FIXTURES_DIR = HERE / "eval-fixtures"
SKILL_PATH = Path(E.DEFAULT_SKILL)

SKILL = None
RAW_SKILL_TEXT = ""


def setUpModule():
    global SKILL, RAW_SKILL_TEXT
    if not SKILL_PATH.exists():
        raise unittest.SkipTest("~/.claude/skills/into/SKILL.md 없음")
    RAW_SKILL_TEXT = SKILL_PATH.read_text(encoding="utf-8")
    SKILL = E.load_skill(SKILL_PATH)


def _render_items(items: list[dict], style: str = "heading", use_label_only: bool = False) -> str:
    lines: list[str] = []
    for idx, item in enumerate(items, start=1):
        name = item["label"] if use_label_only else item["text"]
        if style == "heading":
            lines.append(f"## {name}\n\n내용 한 줄.\n")
        elif style == "bullet_bold":
            lines.append(f"- **{name}:** 내용 한 줄.")
        elif style == "num_bold":
            lines.append(f"{idx}. **{name}** 내용 한 줄.")
        elif style == "num_colon":
            lines.append(f"{idx}. {name}: 내용 한 줄.")
        else:
            raise ValueError(f"Unknown style: {style}")
    return "\n".join(lines) + "\n"


def _allowed_items_for(tmpl: dict, level: str, levels: list[str]) -> list[dict]:
    idx = levels.index(level)
    items: list[dict] = []
    for kind in E.ITEM_KINDS[: idx + 1]:
        items.extend(tmpl["items"][kind])
    return items


def _unique_title_fragment(templates: list[dict], target: dict) -> str:
    title = target["title"]
    for length in range(1, len(title) + 1):
        for start in range(0, len(title) - length + 1):
            frag = title[start : start + length]
            nf = E.norm(frag)
            if not nf:
                continue
            hits = [t for t in templates if nf in E.norm(t["title"])]
            if len(hits) == 1:
                return frag
    raise AssertionError(f"유일한 제목 조각을 찾지 못했습니다: {title!r}")


def _find_ambiguous_fragment(templates: list[dict]) -> str | None:
    for tmpl in templates:
        title = tmpl["title"]
        for length in range(2, len(title) + 1):
            for start in range(0, len(title) - length + 1):
                frag = title[start : start + length]
                nf = E.norm(frag)
                if not nf:
                    continue
                hits = [t for t in templates if nf in E.norm(t["title"])]
                if len(hits) >= 2:
                    return frag
    return None


def _build_broken_variants(raw_text: str) -> dict[str, str]:
    lines = raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    # 1. ### 12. 로 시작하는 블록 삭제
    v1_lines: list[str] = []
    skip_12 = False
    for line in lines:
        if line.startswith("### 12."):
            skip_12 = True
            continue
        if skip_12 and line.startswith("## "):
            skip_12 = False
        if not skip_12:
            v1_lines.append(line)

    # 2. 템플릿 1의 - **기본:** 줄 삭제
    v2_lines = list(lines)
    t1_idx = next(i for i, ln in enumerate(v2_lines) if ln.startswith("### 1."))
    for i in range(t1_idx + 1, len(v2_lines)):
        if v2_lines[i].startswith("- **기본:**"):
            del v2_lines[i]
            break

    # 3. ## 12가지 템플릿 제목 한 줄 더 삽입
    v3_lines = list(lines)
    sec_idx = next(i for i, ln in enumerate(v3_lines) if ln.strip() == "## 12가지 템플릿")
    v3_lines.insert(sec_idx + 1, "## 12가지 템플릿")

    # 4. 템플릿 1의 - **기본:** 본문을 빈 문자열로 만듦
    v4_lines = list(lines)
    for i in range(t1_idx + 1, len(v4_lines)):
        if v4_lines[i].startswith("- **기본:**"):
            v4_lines[i] = "- **기본:**"
            break

    # 5. ## 분량 3단계 표에서 아주 자세히 행 삭제
    v5_lines = [ln for ln in lines if not re.match(r"^\|\s*`아주 자세히`\s*\|", ln.strip())]

    # 6. 템플릿 1 블록에 - **보통:** 가 → 나 삽입
    v6_lines = list(lines)
    v6_lines.insert(t1_idx + 2, "- **보통:** 가 → 나")

    # 7. 템플릿 1 기본 첫 항목에 전각 괄호 부착
    v7_lines = list(lines)
    for i in range(t1_idx + 1, len(v7_lines)):
        if v7_lines[i].startswith("- **기본:**"):
            prefix, rest = v7_lines[i].split(":**", 1)
            first, sep, tail = rest.partition("→")
            v7_lines[i] = f"{prefix}:** {first.strip()}（요약, 범위） {sep}{tail}"
            break

    return {
        "missing_template_12": "\n".join(v1_lines),
        "missing_basic_line": "\n".join(v2_lines),
        "duplicate_templates_heading": "\n".join(v3_lines),
        "empty_basic_body": "\n".join(v4_lines),
        "missing_level_row": "\n".join(v5_lines),
        "unknown_item_kind": "\n".join(v6_lines),
        "fullwidth_paren": "\n".join(v7_lines),
    }


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONIOENCODING", None)
    return env


class IntoSkillParseTest(unittest.TestCase):
    def test_twelve_templates_in_order(self):
        templates = SKILL["templates"]
        self.assertEqual(len(templates), 12)
        self.assertEqual([t["number"] for t in templates], list(range(1, 13)))

    def test_levels_structure(self):
        self.assertEqual(SKILL["levels"], ["간단히", "자세히", "아주 자세히"])

    def test_all_templates_have_all_kinds_and_counts(self):
        for tmpl in SKILL["templates"]:
            for kind in E.ITEM_KINDS:
                self.assertIn(kind, tmpl["items"])
            self.assertGreaterEqual(len(tmpl["items"]["기본"]), 2)
            self.assertGreaterEqual(len(tmpl["items"]["자세히 추가"]), 1)
            self.assertGreaterEqual(len(tmpl["items"]["아주 자세히 추가"]), 1)

    def test_items_cleanly_split_and_labels_unique(self):
        paren_items = []
        for tmpl in SKILL["templates"]:
            seen = set()
            for kind in E.ITEM_KINDS:
                for item in tmpl["items"][kind]:
                    self.assertNotIn("→", item["text"])
                    self.assertNotIn(",", item["text"])
                    self.assertNotIn(";", item["text"])
                    self.assertNotIn("**", item["text"])
                    if "(" in item["text"]:
                        paren_items.append(item)
                        self.assertNotIn("(", item["label"])
                        self.assertIsNotNone(item["qualifier"])
                    nl = E.norm(item["label"])
                    self.assertNotIn(nl, seen)
                    seen.add(nl)
        self.assertGreaterEqual(len(paren_items), 1)

    def test_template1_first_item_near_recorded_line(self):
        t1 = SKILL["templates"][0]
        first_item_text = t1["items"]["기본"][0]["text"]
        lines = RAW_SKILL_TEXT.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        start = t1["line"]  # 1-based line number; slice starts right after heading line
        window = "\n".join(lines[start : start + 5])
        self.assertIn(first_item_text, window)


class IntoSkillParseFailureTest(unittest.TestCase):
    def test_all_seven_broken_variants_raise(self):
        variants = _build_broken_variants(RAW_SKILL_TEXT)
        self.assertEqual(len(variants), 7)
        with tempfile.TemporaryDirectory() as tmp:
            for name, content in variants.items():
                with self.subTest(variant=name):
                    path = Path(tmp) / f"{name}.md"
                    path.write_text(content, encoding="utf-8", newline="\n")
                    with self.assertRaises(E.SkillFormatError):
                        E.load_skill(path)

    def test_cli_broken_skill_exits_2_with_empty_stdout(self):
        variants = _build_broken_variants(RAW_SKILL_TEXT)
        fixture = FIXTURES_DIR / "into-pass-simple.md"
        with tempfile.TemporaryDirectory() as tmp:
            broken_path = Path(tmp) / "broken_skill.md"
            broken_path.write_text(variants["missing_template_12"], encoding="utf-8", newline="\n")
            for extra_args in ([], ["--json"]):
                with self.subTest(extra_args=extra_args):
                    proc = subprocess.run(
                        [sys.executable, str(SCRIPT), "--template", "1", "--skill", str(broken_path),
                         *extra_args, str(fixture)],
                        capture_output=True,
                        encoding="utf-8",
                        env=_clean_env(),
                    )
                    self.assertEqual(proc.returncode, 2)
                    self.assertEqual(proc.stdout.strip(), "")
                    self.assertIn("SKILL.md 형식 오류", proc.stderr)


class IntoVerdictTest(unittest.TestCase):
    def test_all_templates_all_levels_pass(self):
        for tmpl in SKILL["templates"]:
            for level in SKILL["levels"]:
                with self.subTest(template=tmpl["number"], level=level):
                    items = _allowed_items_for(tmpl, level, SKILL["levels"])
                    doc = _render_items(items)
                    res = E.evaluate(SKILL, tmpl["number"], level, doc)
                    self.assertTrue(res["ok"])
                    self.assertEqual(res["exit_code"], 0)
                    self.assertEqual(res["failures"], [])

    def test_missing_last_item_fails(self):
        level = SKILL["levels"][0]
        for tmpl in SKILL["templates"]:
            with self.subTest(template=tmpl["number"]):
                items = _allowed_items_for(tmpl, level, SKILL["levels"])
                doc = _render_items(items[:-1])
                res = E.evaluate(SKILL, tmpl["number"], level, doc)
                self.assertFalse(res["ok"])
                self.assertIn("missing_items", res["failures"])
                self.assertIn(items[-1]["text"], res["missing"])

    def test_swapped_first_two_items_fail_order(self):
        level = SKILL["levels"][0]
        for tmpl in SKILL["templates"]:
            with self.subTest(template=tmpl["number"]):
                items = _allowed_items_for(tmpl, level, SKILL["levels"])
                swapped = [items[1], items[0], *items[2:]]
                doc = _render_items(swapped)
                res = E.evaluate(SKILL, tmpl["number"], level, doc)
                self.assertFalse(res["ok"])
                self.assertIn("order", res["failures"])
                self.assertEqual(res["missing"], [])

    def test_level_violation_all_advanced_items_individually(self):
        level = SKILL["levels"][0]
        for tmpl in SKILL["templates"]:
            base_items = _allowed_items_for(tmpl, level, SKILL["levels"])
            for adv in tmpl["items"]["아주 자세히 추가"]:
                with self.subTest(template=tmpl["number"], added=adv["text"]):
                    doc = _render_items([*base_items, adv])
                    res = E.evaluate(SKILL, tmpl["number"], level, doc)
                    self.assertFalse(res["ok"])
                    self.assertIn("level", res["failures"])
                    self.assertEqual(res["level_violations"][0]["belongs_to"], "아주 자세히 추가")
                    self.assertEqual(len(res["level_violations"]), 1)
                    self.assertEqual(res["level_violations"][0]["item"], adv["text"])

    def test_highest_level_allows_all_items(self):
        level = SKILL["levels"][2]
        for tmpl in SKILL["templates"]:
            with self.subTest(template=tmpl["number"]):
                items = _allowed_items_for(tmpl, level, SKILL["levels"])
                doc = _render_items(items)
                res = E.evaluate(SKILL, tmpl["number"], level, doc)
                self.assertEqual(res["level_violations"], [])
                self.assertTrue(res["ok"])

    def test_parenthetical_items_pass_with_label_only(self):
        level = SKILL["levels"][2]
        for tmpl in SKILL["templates"]:
            all_items = _allowed_items_for(tmpl, level, SKILL["levels"])
            if not any("(" in it["text"] for it in all_items):
                continue
            with self.subTest(template=tmpl["number"]):
                doc = _render_items(all_items, use_label_only=True)
                res = E.evaluate(SKILL, tmpl["number"], level, doc)
                self.assertTrue(res["ok"])

    def test_empty_input_fails(self):
        res = E.evaluate(SKILL, 1, SKILL["levels"][0], "")
        self.assertFalse(res["ok"])
        self.assertIn("missing_items", res["failures"])

    def test_tier2_prose_bullet_does_not_break_pass_or_order(self):
        level = SKILL["levels"][0]
        tmpl = SKILL["templates"][0]
        items = _allowed_items_for(tmpl, level, SKILL["levels"])
        forbidden_norms = {
            E.norm(it["label"])
            for kind in E.ITEM_KINDS[1:]
            for it in tmpl["items"][kind]
        }
        part = items[-1]["label"].split()[0]
        if E.norm(part) in forbidden_norms:
            part = items[-1]["label"]
        prose_bullet = f"- {part} 요소: 본문 산문 안의 부연 설명이다.\n\n"
        doc = prose_bullet + _render_items(items)
        res = E.evaluate(SKILL, tmpl["number"], level, doc)
        self.assertTrue(res["ok"])
        self.assertEqual(res["out_of_order"], [])
        self.assertGreaterEqual(len(res["extra_markers"]), 1)

    def test_headings_inside_code_block_ignored(self):
        level = SKILL["levels"][0]
        tmpl = SKILL["templates"][0]
        items = _allowed_items_for(tmpl, level, SKILL["levels"])
        first = items[0]
        rest_doc = _render_items(items[1:])
        code_fenced = f"```markdown\n## {first['text']}\n\n예시 코드.\n```\n\n{rest_doc}"
        res = E.evaluate(SKILL, tmpl["number"], level, code_fenced)
        self.assertFalse(res["ok"])
        self.assertIn(first["text"], res["missing"])

    def test_unclosed_code_fence_does_not_hide_level_violation(self):
        """닫히지 않은 코드 펜스 뒤의 상위 단계 항목도 단계 위반으로 잡힌다(회귀).

        열린 채 끝난 펜스를 코드 블록으로 보면 그 뒤의 단계·순서 위반이 조용히 사라진다.
        """
        level = SKILL["levels"][0]
        for tmpl in SKILL["templates"]:
            base_items = _allowed_items_for(tmpl, level, SKILL["levels"])
            adv = tmpl["items"]["아주 자세히 추가"][0]
            with self.subTest(template=tmpl["number"]):
                doc = _render_items(base_items) + '\n```\n## ' + adv["text"] + chr(10)
                res = E.evaluate(SKILL, tmpl["number"], level, doc)
                self.assertFalse(res["ok"], "닫히지 않은 펜스 뒤 위반을 놓쳤다")
                self.assertIn("level", res["failures"])
                self.assertEqual(res["level_violations"][0]["item"], adv["text"])

    def test_alternative_marker_styles_pass(self):
        level = SKILL["levels"][0]
        tmpl = SKILL["templates"][0]
        items = _allowed_items_for(tmpl, level, SKILL["levels"])
        for style in ("bullet_bold", "num_bold", "num_colon"):
            with self.subTest(style=style):
                doc = _render_items(items, style=style)
                res = E.evaluate(SKILL, tmpl["number"], level, doc)
                self.assertTrue(res["ok"])

    def test_select_template_by_unique_fragment(self):
        level = SKILL["levels"][0]
        for tmpl in SKILL["templates"]:
            frag = _unique_title_fragment(SKILL["templates"], tmpl)
            with self.subTest(template=tmpl["number"], fragment=frag):
                items = _allowed_items_for(tmpl, level, SKILL["levels"])
                res = E.evaluate(SKILL, frag, level, _render_items(items))
                self.assertTrue(res["ok"])
                self.assertEqual(res["template"]["number"], tmpl["number"])

    def test_ambiguous_fragment_raises_value_error(self):
        frag = _find_ambiguous_fragment(SKILL["templates"])
        if frag is None:
            self.skipTest("모호한 제목 조각이 없음")
        with self.assertRaises(ValueError):
            E.evaluate(SKILL, frag, SKILL["levels"][0], "")

    def test_invalid_template_or_level_raises_value_error(self):
        with self.assertRaises(ValueError):
            E.evaluate(SKILL, 99, SKILL["levels"][0], "")
        with self.assertRaises(ValueError):
            E.evaluate(SKILL, 1, "존재하지않는단계", "")


class IntoFixtureTest(unittest.TestCase):
    EXPECTED_FIXTURES = (
        ("into-pass-simple.md", 1, "간단히"),
        ("into-fail-order.md", 1, "간단히"),
        ("into-fail-level.md", 1, "간단히"),
        ("into-pass-paren.md", 4, "아주 자세히"),
    )

    def test_all_four_fixtures_exist(self):
        for fname, _, _ in self.EXPECTED_FIXTURES:
            with self.subTest(fixture=fname):
                self.assertTrue((FIXTURES_DIR / fname).is_file(), f"픽스처 파일 없음: {fname}")

    def test_into_pass_simple(self):
        text = (FIXTURES_DIR / "into-pass-simple.md").read_text(encoding="utf-8")
        res = E.evaluate(SKILL, 1, "간단히", text)
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(len(res["extra_markers"]), 2)

    def test_into_fail_order(self):
        text = (FIXTURES_DIR / "into-fail-order.md").read_text(encoding="utf-8")
        res = E.evaluate(SKILL, 1, "간단히", text)
        self.assertFalse(res["ok"])
        self.assertIn("order", res["failures"])
        self.assertEqual(res["missing"], [])

    def test_into_fail_level(self):
        text = (FIXTURES_DIR / "into-fail-level.md").read_text(encoding="utf-8")
        res = E.evaluate(SKILL, 1, "간단히", text)
        self.assertFalse(res["ok"])
        self.assertIn("level", res["failures"])

    def test_into_pass_paren(self):
        text = (FIXTURES_DIR / "into-pass-paren.md").read_text(encoding="utf-8")
        res = E.evaluate(SKILL, 4, "아주 자세히", text)
        self.assertTrue(res["ok"])


class IntoCliTest(unittest.TestCase):
    def _run_cli(self, args: list[str], stdin_text: str | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            input=stdin_text,
            capture_output=True,
            encoding="utf-8",
            env=_clean_env(),
        )

    def test_list_human_and_json(self):
        proc = self._run_cli(["--list"])
        self.assertEqual(proc.returncode, 0)
        for tmpl in SKILL["templates"]:
            self.assertIn(tmpl["title"], proc.stdout)

        proc_json = self._run_cli(["--list", "--json"])
        self.assertEqual(proc_json.returncode, 0)
        parsed = json.loads(proc_json.stdout)
        self.assertEqual(len(parsed["templates"]), 12)

    def test_pass_fixture_summary_and_home_shortened(self):
        fixture = FIXTURES_DIR / "into-pass-simple.md"
        proc = self._run_cli(["--template", "1", "--level", "간단히", str(fixture)])
        self.assertEqual(proc.returncode, 0)
        lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
        self.assertTrue(lines[-1].endswith("판정: 통과"), f"마지막 줄: {lines[-1]!r}")
        home = Path.home()
        self.assertNotIn(str(home), proc.stdout)
        self.assertNotIn(home.as_posix(), proc.stdout)

    def test_fail_order_fixture_exit_1_and_json(self):
        fixture = FIXTURES_DIR / "into-fail-order.md"
        proc = self._run_cli(["--template", "1", "--level", "간단히", str(fixture)])
        self.assertEqual(proc.returncode, 1)

        proc_json = self._run_cli(["--template", "1", "--level", "간단히", "--json", str(fixture)])
        self.assertEqual(proc_json.returncode, 1)
        self.assertIs(json.loads(proc_json.stdout)["ok"], False)

    def test_stdin_input_passes(self):
        content = (FIXTURES_DIR / "into-pass-simple.md").read_text(encoding="utf-8")
        proc = self._run_cli(["--template", "1", "--level", "간단히", "-"], stdin_text=content)
        self.assertEqual(proc.returncode, 0)

    def test_error_cases_exit_2(self):
        fixture = str(FIXTURES_DIR / "into-pass-simple.md")
        self.assertEqual(
            self._run_cli(["--template", "1", str(FIXTURES_DIR / "does-not-exist.md")]).returncode,
            2,
        )
        self.assertEqual(
            self._run_cli(["--template", "99", fixture]).returncode,
            2,
        )
        self.assertEqual(
            self._run_cli(["--template", "1", "--level", "없는단계", fixture]).returncode,
            2,
        )
        ambiguous = _find_ambiguous_fragment(SKILL["templates"])
        if ambiguous is not None:
            self.assertEqual(
                self._run_cli(["--template", ambiguous, fixture]).returncode,
                2,
            )

        variants = _build_broken_variants(RAW_SKILL_TEXT)
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken.md"
            broken.write_text(variants["missing_template_12"], encoding="utf-8", newline="\n")
            proc = self._run_cli(["--template", "1", "--skill", str(broken), fixture])
            self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    unittest.main()

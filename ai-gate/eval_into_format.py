"""`into` 스킬 출력이 `~/.claude/skills/into/SKILL.md` 포맷을 지키는지 LLM 없이 판정한다.

SKILL.md가 단일 진실원천이며, SKILL.md 형식이 깨지면 조용히 통과시키지 않고
종료 코드 2로 실패한다.

사용:
  python eval_into_format.py --template <번호|제목조각> [--level <단계>] [--skill <경로>] [--json] <파일|->
  python eval_into_format.py --list [--skill <경로>] [--json]

종료 코드:
  0  판정 통과 (--list 포함)
  1  판정 실패 (누락·순서 오류·단계 위반)
  2  SKILL.md 형식 오류, 사용법 오류(모호한 템플릿 조각 포함), 입력 파일 없음
"""
import argparse
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

DEFAULT_SKILL = os.environ.get("INTO_SKILL_MD") or str(Path.home() / ".claude" / "skills" / "into" / "SKILL.md")
ITEM_KINDS = ("기본", "자세히 추가", "아주 자세히 추가")
EXPECTED_LEVELS = ["간단히", "자세히", "아주 자세히"]

_LEVEL_SECTION_RE = re.compile(r"^##\s+분량 3단계(?:\s|$)")
_TEMPLATE_SECTION_RE = re.compile(r"^##\s+12가지 템플릿\s*$")
_TEMPLATE_HEADER_RE = re.compile(r"^### (\d+)\. (.+)$")
_ITEM_LINE_RE = re.compile(r"^-\s+\*\*(?P<kind>기본|자세히 추가|아주 자세히 추가):\*\*\s*(?P<body>.*)$")
_ANY_KIND_LINE_RE = re.compile(r"^-\s+\*\*[^*]+:\*\*")

_MARKER_PATTERNS = (
    (1, re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*$")),
    (1, re.compile(r"^\s*[-*+]\s+\*\*(.+?)\*\*\s*[:：]?")),
    (1, re.compile(r"^\s*\d+[.)]\s+\*\*(.+?)\*\*\s*[:：]?")),
    (1, re.compile(r"^\s*\*\*(.+?)\*\*\s*[:：]?\s*$")),
    (2, re.compile(r"^\s*\d+[.)]\s+(.+?)\s*[:：]")),
    (2, re.compile(r"^\s*[-*+]\s+(.+?)\s*[:：]")),
)


class SkillFormatError(Exception):
    """SKILL.md 형식이 기대와 달라 항목을 뽑을 수 없을 때. 메시지에 줄 번호와 무엇이 어긋났는지를 담는다."""


def norm(s: str) -> str:
    """비교용 정규화: NFC -> 모든 공백 제거 -> 끝의 ':', '：', '.' 제거 -> casefold."""
    s = unicodedata.normalize("NFC", s)
    s = re.sub(r"\s+", "", s)
    s = s.rstrip(":：.")
    return s.casefold()


def _shorten_home(path_str: str) -> str:
    """사람용 출력에서 홈 디렉터리 접두어를 `~`로 줄인다."""
    if not path_str or path_str == "-":
        return path_str
    home = Path.home()
    for prefix in (str(home), home.as_posix()):
        if path_str == prefix:
            return "~"
        if path_str.startswith(prefix + "/") or path_str.startswith(prefix + "\\"):
            return "~" + path_str[len(prefix):]
    return path_str


def _split_items_body(body: str, source: str, lineno: int) -> list[str]:
    """괄호 깊이 0에서 `→`와 `,`로 항목 본문을 나눈다. 전각 괄호·미닫힘·빈 조각은 오류."""
    if "\uff08" in body or "\uff09" in body:
        raise SkillFormatError(f"{source}:{lineno}: 본문에 전각 괄호(（）)가 있습니다")
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in body:
        if ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth -= 1
            if depth < 0:
                raise SkillFormatError(f"{source}:{lineno}: 닫는 괄호 ')'가 짝 없이 나왔습니다")
            buf.append(ch)
        elif depth == 0 and ch in ("→", ","):
            piece = "".join(buf).strip()
            if not piece:
                raise SkillFormatError(f"{source}:{lineno}: 구분자 앞뒤에 빈 항목 조각이 있습니다")
            parts.append(piece)
            buf = []
        else:
            buf.append(ch)
    if depth != 0:
        raise SkillFormatError(f"{source}:{lineno}: 여는 괄호 '('가 닫히지 않았습니다")
    tail = "".join(buf).strip()
    if not tail:
        raise SkillFormatError(f"{source}:{lineno}: 항목 본문 끝이 비어 있습니다")
    parts.append(tail)
    return parts


def _split_label_qualifier(item_text: str, source: str, lineno: int) -> dict:
    """항목 문자열 맨 뒤의 `(...)` 꼬리를 떼어 `label`과 `qualifier`로 나눈다."""
    if item_text.endswith(")"):
        depth = 0
        open_idx = -1
        for i in range(len(item_text) - 1, -1, -1):
            ch = item_text[i]
            if ch == ")":
                depth += 1
            elif ch == "(":
                depth -= 1
                if depth == 0:
                    open_idx = i
                    break
        if open_idx > 0:
            label = item_text[:open_idx].strip()
            qualifier = item_text[open_idx + 1:-1].strip()
            if not label:
                raise SkillFormatError(f"{source}:{lineno}: 항목 라벨이 비어 있습니다: {item_text!r}")
            return {"text": item_text, "label": label, "qualifier": qualifier}
    return {"text": item_text, "label": item_text, "qualifier": None}


def _find_section_bounds(lines: list[str], heading_idx: int) -> int:
    """`## ` 제목 줄 다음부터 다음 `## ` 제목 직전(또는 파일 끝)까지의 끝 인덱스를 반환한다."""
    for i in range(heading_idx + 1, len(lines)):
        if lines[i].startswith("## "):
            return i
    return len(lines)


def parse_skill(text: str, source: str = "<skill>") -> dict:
    """SKILL.md 텍스트를 파싱해 단계 이름과 템플릿 12종 구조를 반환한다."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")

    level_headings = [i for i, line in enumerate(lines) if _LEVEL_SECTION_RE.match(line)]
    if not level_headings:
        raise SkillFormatError(f"{source}: '## 분량 3단계' 제목이 없습니다")
    if len(level_headings) > 1:
        raise SkillFormatError(f"{source}:{level_headings[1] + 1}: '## 분량 3단계' 제목이 중복됩니다")

    lv_start = level_headings[0]
    lv_end = _find_section_bounds(lines, lv_start)
    levels: list[str] = []
    for i in range(lv_start + 1, lv_end):
        stripped = lines[i].strip()
        if not stripped.startswith("|"):
            continue
        m = re.match(r"^\|\s*`([^`]+)`\s*\|", stripped)
        if m:
            levels.append(m.group(1).strip())
    if levels != EXPECTED_LEVELS:
        raise SkillFormatError(
            f"{source}:{lv_start + 1}: 분량 단계 표가 기대({EXPECTED_LEVELS})와 다릅니다: {levels}"
        )

    tmpl_headings = [i for i, line in enumerate(lines) if _TEMPLATE_SECTION_RE.match(line)]
    if not tmpl_headings:
        raise SkillFormatError(f"{source}: '## 12가지 템플릿' 제목이 없습니다")
    if len(tmpl_headings) > 1:
        raise SkillFormatError(f"{source}:{tmpl_headings[1] + 1}: '## 12가지 템플릿' 제목이 중복됩니다")

    sec_start = tmpl_headings[0]
    sec_end = _find_section_bounds(lines, sec_start)

    header_positions: list[tuple[int, int, str]] = []
    for i in range(sec_start + 1, sec_end):
        m = _TEMPLATE_HEADER_RE.match(lines[i])
        if m:
            header_positions.append((i, int(m.group(1)), m.group(2).strip()))

    if len(header_positions) != 12:
        raise SkillFormatError(
            f"{source}:{sec_start + 1}: 템플릿 개수가 12개가 아닙니다: {len(header_positions)}개"
        )

    seen_titles: set[str] = set()
    templates: list[dict] = []
    for idx, (h_idx, num, title) in enumerate(header_positions):
        expected_num = idx + 1
        if num != expected_num:
            raise SkillFormatError(
                f"{source}:{h_idx + 1}: 템플릿 번호가 {expected_num} 이어야 하는데 {num} 입니다"
            )
        if not title or title in seen_titles:
            raise SkillFormatError(f"{source}:{h_idx + 1}: 템플릿 제목이 비었거나 중복됩니다: {title!r}")
        seen_titles.add(title)

        block_end = header_positions[idx + 1][0] if idx + 1 < len(header_positions) else sec_end
        items_by_kind: dict[str, list[dict]] = {}
        seen_labels: set[str] = set()

        for line_idx in range(h_idx + 1, block_end):
            line = lines[line_idx]
            lineno = line_idx + 1
            m_item = _ITEM_LINE_RE.match(line)
            if m_item:
                kind = m_item.group("kind")
                if kind in items_by_kind:
                    raise SkillFormatError(
                        f"{source}:{lineno}: 템플릿 {num}에 '{kind}' 항목 줄이 중복됩니다"
                    )
                pieces = _split_items_body(m_item.group("body"), source, lineno)
                min_count = 2 if kind == "기본" else 1
                if len(pieces) < min_count:
                    raise SkillFormatError(
                        f"{source}:{lineno}: 템플릿 {num} '{kind}' 항목이 {min_count}개 미만입니다"
                    )
                parsed_items: list[dict] = []
                for piece in pieces:
                    parsed = _split_label_qualifier(piece, source, lineno)
                    nl = norm(parsed["label"])
                    if nl in seen_labels:
                        raise SkillFormatError(
                            f"{source}:{lineno}: 템플릿 {num}에 라벨이 중복됩니다: {parsed['label']!r}"
                        )
                    seen_labels.add(nl)
                    parsed_items.append(parsed)
                items_by_kind[kind] = parsed_items
            elif _ANY_KIND_LINE_RE.match(line):
                raise SkillFormatError(
                    f"{source}:{lineno}: 템플릿 {num}에 알 수 없는 항목 종류가 있습니다: {line.strip()!r}"
                )

        for kind in ITEM_KINDS:
            if kind not in items_by_kind:
                raise SkillFormatError(
                    f"{source}:{h_idx + 1}: 템플릿 {num}에 '{kind}' 항목 줄이 없습니다"
                )

        templates.append(
            {
                "number": num,
                "title": title,
                "line": h_idx + 1,
                "items": {k: items_by_kind[k] for k in ITEM_KINDS},
            }
        )

    return {"source": source, "levels": levels, "templates": templates}


def load_skill(path: str | Path) -> dict:
    """파일에서 SKILL.md를 읽어 파싱한다. 파일이 없거나 읽지 못하면 SkillFormatError."""
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise SkillFormatError(f"{p}: SKILL.md 파일을 읽을 수 없습니다 ({exc})") from exc
    return parse_skill(text, source=str(p))


def _clean_marker_label(raw_label: str) -> str:
    """추출한 마커 라벨에서 앞의 `숫자.`·`숫자)`, 뒤의 `:`·`：`, 양끝 `*`·`#`·공백을 제거한다."""
    label = raw_label.strip()
    while True:
        prev = label
        label = label.strip(" \t*#")
        label = re.sub(r"^\d+[.)]\s*", "", label)
        label = label.rstrip(":：")
        label = label.strip(" \t*#")
        if label == prev:
            break
    return label


def extract_markers(text: str) -> list[dict]:
    """검사 대상 텍스트에서 코드 블록 밖의 항목 표지 줄만 추출한다.

    닫히지 않은 코드 펜스(짝이 없는 마지막 여는 펜스)는 블록을 열지 않은 것으로 본다.
    열린 채 끝난 펜스 뒤를 코드로 취급하면 그 뒤의 단계 위반·순서 위반이 조용히 사라진다.
    """
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    body = normalized.split("\n")
    fences = [i for i, line in enumerate(body) if line.lstrip().startswith('```')]
    if len(fences) % 2:
        fences.pop()  # 짝이 없는 마지막 여는 펜스는 블록으로 보지 않는다
    fence_lines = set(fences)
    markers: list[dict] = []
    in_code_block = False
    for idx, line in enumerate(body):
        lineno = idx + 1
        if line.lstrip().startswith('```'):
            if idx in fence_lines:
                in_code_block = not in_code_block
            continue
        if in_code_block:
            continue
        for tier, pat in _MARKER_PATTERNS:
            m = pat.match(line)
            if m:
                label = _clean_marker_label(m.group(1))
                if label:
                    markers.append({"line": lineno, "tier": tier, "label": label, "raw": line.strip()})
                break
    return markers


def _select_template(skill: dict, template_key: str | int) -> dict:
    """번호 또는 제목 조각으로 템플릿 1개를 고른다. 0개 또는 2개 이상이면 ValueError."""
    key_str = str(template_key).strip()
    templates = skill["templates"]
    if key_str.isdigit():
        num = int(key_str)
        for tmpl in templates:
            if tmpl["number"] == num:
                return tmpl
        raise ValueError(f"없는 템플릿 번호입니다: {num}")

    nk = norm(key_str)
    if not nk:
        raise ValueError("템플릿 키가 비어 있습니다")
    matches = [tmpl for tmpl in templates if nk in norm(tmpl["title"])]
    if not matches:
        raise ValueError(f"일치하는 템플릿이 없습니다: {template_key!r}")
    if len(matches) > 1:
        candidates = ", ".join(str(t["number"]) for t in matches)
        raise ValueError(f"모호한 템플릿 조각입니다 ({template_key!r}): 후보 번호 {candidates}")
    return matches[0]


def evaluate(skill: dict, template_key: str | int, level: str, text: str, input_source: str = "-") -> dict:
    """주어진 템플릿·단계 기준으로 텍스트의 포맷 준수 여부를 판정한다."""
    tmpl = _select_template(skill, template_key)
    levels = skill["levels"]
    if level not in levels:
        raise ValueError(f"없는 단계입니다: {level!r} (가능: {', '.join(levels)})")

    level_idx = levels.index(level)
    allowed_kinds = ITEM_KINDS[:level_idx + 1]
    forbidden_kinds = ITEM_KINDS[level_idx + 1:]

    allowed_items: list[dict] = []
    for kind in allowed_kinds:
        for item in tmpl["items"][kind]:
            allowed_items.append({"kind": kind, "allowed": True, **item})

    forbidden_items: list[dict] = []
    for kind in forbidden_kinds:
        for item in tmpl["items"][kind]:
            forbidden_items.append({"kind": kind, "allowed": False, **item})

    all_items = allowed_items + forbidden_items
    item_norms = [norm(it["label"]) for it in all_items]

    markers = extract_markers(text)
    marker_norms = [norm(m["label"]) for m in markers]

    assigned_markers: set[int] = set()
    assigned_items: set[int] = set()
    item_to_marker: dict[int, int] = {}

    def assign(mi: int, ii: int) -> None:
        assigned_markers.add(mi)
        assigned_items.add(ii)
        item_to_marker[ii] = mi

    for tier_target in (1, 2):
        # 패스 A / C: 완전 일치
        for mi, marker in enumerate(markers):
            if marker["tier"] != tier_target or mi in assigned_markers:
                continue
            mn = marker_norms[mi]
            for ii, inorm in enumerate(item_norms):
                if ii not in assigned_items and mn == inorm:
                    assign(mi, ii)
                    break

        # 패스 B / D: 포함 일치 중 label이 가장 긴 항목
        for mi, marker in enumerate(markers):
            if marker["tier"] != tier_target or mi in assigned_markers:
                continue
            mn = marker_norms[mi]
            candidates = [
                ii for ii, inorm in enumerate(item_norms)
                if ii not in assigned_items and inorm and inorm in mn
            ]
            if candidates:
                best = max(candidates, key=lambda ii: (len(all_items[ii]["label"]), -ii))
                assign(mi, best)

    found: list[dict] = []
    missing: list[str] = []
    for ii in range(len(allowed_items)):
        it = all_items[ii]
        if ii in item_to_marker:
            marker = markers[item_to_marker[ii]]
            found.append(
                {
                    "item": it["text"],
                    "line": marker["line"],
                    "tier": marker["tier"],
                    "raw": marker["raw"],
                }
            )
        else:
            missing.append(it["text"])

    out_of_order: list[dict] = []
    if found:
        max_item = found[0]["item"]
        max_line = found[0]["line"]
        for entry in found[1:]:
            if entry["line"] <= max_line:
                out_of_order.append(
                    {
                        "item": entry["item"],
                        "line": entry["line"],
                        "after": max_item,
                        "after_line": max_line,
                    }
                )
            else:
                max_item = entry["item"]
                max_line = entry["line"]

    level_violations: list[dict] = []
    for offset in range(len(forbidden_items)):
        ii = len(allowed_items) + offset
        if ii in item_to_marker:
            it = all_items[ii]
            marker = markers[item_to_marker[ii]]
            level_violations.append(
                {
                    "item": it["text"],
                    "belongs_to": it["kind"],
                    "line": marker["line"],
                }
            )

    extra_markers: list[dict] = [
        {"label": m["label"], "line": m["line"], "tier": m["tier"]}
        for mi, m in enumerate(markers)
        if mi not in assigned_markers
    ]

    failures: list[str] = []
    if missing:
        failures.append("missing_items")
    if out_of_order:
        failures.append("order")
    if level_violations:
        failures.append("level")

    ok = not failures
    return {
        "skill": "into",
        "skill_md": skill["source"],
        "input": input_source,
        "template": {"number": tmpl["number"], "title": tmpl["title"]},
        "level": level,
        "ok": ok,
        "failures": failures,
        "expected": [it["text"] for it in allowed_items],
        "found": found,
        "missing": missing,
        "out_of_order": out_of_order,
        "level_violations": level_violations,
        "extra_markers": extra_markers,
        "exit_code": 0 if ok else 1,
    }


def _format_list(skill: dict) -> str:
    lines = [
        f"into 템플릿 목록 ({len(skill['templates'])}종) — SKILL.md: {_shorten_home(skill['source'])}",
        f"단계: {', '.join(skill['levels'])}",
    ]
    for tmpl in skill["templates"]:
        lines.append(f"\n{tmpl['number']}. {tmpl['title']}")
        for kind in ITEM_KINDS:
            names = ", ".join(it["text"] for it in tmpl["items"][kind])
            lines.append(f"  - {kind}: {names}")
    return "\n".join(lines)


def _format_summary(res: dict) -> str:
    tmpl = res["template"]
    missing = res["missing"]
    order = res["out_of_order"]
    lviol = res["level_violations"]
    extra = res["extra_markers"]

    order_desc = (
        ", ".join(f"{o['item']}(줄 {o['line']} <= {o['after']} 줄 {o['after_line']})" for o in order)
        if order else "없음"
    )
    level_desc = (
        ", ".join(f"{v['item']}({v['belongs_to']}, 줄 {v['line']})" for v in lviol)
        if lviol else "없음"
    )
    extra_desc = (
        f"{len(extra)}개 (" + ", ".join(f"{e['label']}@{e['line']}" for e in extra) + ")"
        if extra else "0개"
    )
    verdict = (
        "[통과] 판정: 통과"
        if res["ok"]
        else f"[실패] 판정: 실패 ({', '.join(res['failures'])})"
    )

    lines = [
        f"into 포맷 검사 — 템플릿 {tmpl['number']}. {tmpl['title']} / 단계 {res['level']}",
        f"입력: {_shorten_home(res['input'])} | SKILL.md: {_shorten_home(res['skill_md'])}",
        f"항목 수: {len(res['found'])}/{len(res['expected'])}",
        f"누락: {', '.join(missing) if missing else '없음'}",
        f"순서: {order_desc}",
        f"단계 위반: {level_desc}",
        f"참고(extra): {extra_desc}",
        verdict,
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(description="into 스킬 출력 포맷 결정적 검사기")
    ap.add_argument("--template", help="템플릿 번호(1~12) 또는 유일한 제목 조각")
    ap.add_argument("--level", help="분량 단계 (기본: SKILL.md 첫 번째 단계)")
    ap.add_argument("--skill", default=DEFAULT_SKILL, help="SKILL.md 경로")
    ap.add_argument("--list", action="store_true", help="SKILL.md의 템플릿과 항목 목록 출력")
    ap.add_argument("--json", action="store_true", dest="as_json", help="stdout에 JSON만 출력")
    ap.add_argument("file", nargs="?", help="검사할 마크다운 파일 경로 또는 '-' (표준입력)")
    args = ap.parse_args(argv)

    try:
        skill = load_skill(args.skill)
    except SkillFormatError as exc:
        print(f"[SKILL.md 형식 오류] {exc}", file=sys.stderr)
        return 2

    if args.list:
        if args.as_json:
            print(json.dumps(skill, ensure_ascii=False, indent=2))
        else:
            print(_format_list(skill))
        return 0

    if not args.template:
        print("[사용법 오류] --template 이 필요합니다 (또는 --list)", file=sys.stderr)
        return 2
    if not args.file:
        print("[사용법 오류] 검사할 파일 경로 또는 '-' 가 필요합니다", file=sys.stderr)
        return 2

    level = args.level if args.level is not None else skill["levels"][0]

    if args.file == "-":
        text = sys.stdin.read()
    else:
        try:
            text = Path(args.file).read_text(encoding="utf-8")
        except OSError as exc:
            print(f"[입력 파일 오류] {args.file}: {exc}", file=sys.stderr)
            return 2

    try:
        result = evaluate(skill, args.template, level, text, input_source=args.file)
    except ValueError as exc:
        print(f"[사용법 오류] {exc}", file=sys.stderr)
        return 2

    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(_format_summary(result))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())

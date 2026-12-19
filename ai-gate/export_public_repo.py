"""실제 설정(~/.ai-gate, ~/.claude 등)을 공개 저장소 폴더로 내보낸다. 경로·계정 ID·사내 고유 값은 자리표시자로 바꾼다.

사용:
  python export_public_repo.py                 # 임시 폴더에 만들고 → 유출 검사 → 통과하면 저장소에 복사
  python export_public_repo.py --check         # 쓰지 않고 저장소와 다른 파일만 보고. 다르면 종료 코드 1
  python export_public_repo.py --test          # 복사 후 저장소 사본으로 동기화 테스트도 실행
  python export_public_repo.py --repo D:/path  # 저장소 위치(기본 C:/dev/ai-global-pipeline)
  python export_public_repo.py --no-private    # export-private.json 없이 진행(사내 값 치환·금지어 검사 생략, 경고 출력)

하지 않는 것: 커밋·push·파일 삭제. 원본에서 사라져 저장소에만 남은 파일은 목록만 보여 준다(직접 git rm).

자리표시자 규칙
- 홈 경로(이 PC의 Path.home())는 Python 문자열이면 os.path.expanduser(r"~\\..."), JSON 이면 C:/Users/<you>/, README 는 $HOME/ 또는 ~
- Orca Codex 계정 id 는 ORCA_CODEX_ACCOUNT_ID 환경변수, Orca Claude 프로필 id 는 <orca-claude-profile-id>
- 그 밖의 사내 고유 값은 이 스크립트에 적지 않고 비공개 파일 export-private.json 에 둔다(이 파일은 내보내지 않는다):
    {"replacements": {"원래 문자열": "바꿀 문자열", ...}, "forbidden": ["결과에 남으면 안 되는 단어", ...]}
export-private.json 이 없으면 기본은 종료 코드 2 로 실패한다(--no-private 로만 생략 가능).
결과에 홈 사용자명·계정 id·forbidden 단어·토큰 형태 문자열이 남으면 저장소에 쓰지 않고 실패한다.
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HOME = Path.home()
HERE = Path(__file__).resolve().parent
APPDATA = Path(os.environ.get("APPDATA", HOME / "AppData" / "Roaming"))
DEFAULT_REPO = Path(os.environ.get("AI_PIPELINE_PUBLIC_REPO", r"C:\dev\ai-global-pipeline"))
PRIVATE = HERE / "export-private.json"
ENV_ID = 'os.environ.get("ORCA_CODEX_ACCOUNT_ID", "<orca-codex-account-id>")'
# --check/--내보내기가 "저장소에만 있음"을 찾는 폴더. 루트의 손으로 쓰는 문서(README.md 등)는 여기에 없으므로 대상이 아니다.
MANAGED_DIRS = {"pipeline", "hooks", "config", "ai-gate", "skills"}
GATE_HOOK_MARKS = ("node4-approval-gate", "sync_test_hook")  # 설정 스니펫에 남길 훅 명령 표식

# 저장소 경로 → 원본
FILES = {
    "pipeline/ai-global-pipeline.md": HOME / ".ai-global-pipeline.md",
    "hooks/claude/node4-approval-gate.py": HOME / ".claude/hooks/node4-approval-gate.py",
    "hooks/agy/node4-approval-gate-agy.py": HOME / ".gemini/config/hooks/node4-approval-gate-agy.py",
    "hooks/codex/node4-approval-gate-codex.py": HOME / ".codex/hooks/node4-approval-gate-codex.py",
    "config/gemini/ai-global-pipeline.toml": HOME / ".gemini/policies/ai-global-pipeline.toml",
    "config/codex/default.rules": HOME / ".codex/rules/default.rules",
    "config/agy/hooks.json": HOME / ".gemini/config/hooks.json",
}
for _name in ("README.md", "bench_sync_hook.py", "eval_into_format.py", "gate_report.py", "scan_allow_overlap.py",
              "sync_pipeline_rules.py", "sync_prompt_skills.py", "sync_test_hook.py",
              "test_eval_into_format.py", "test_gate_hooks_in_sync.py", "export_public_repo.py"):
    FILES["ai-gate/" + _name] = HERE / _name
for _skill in sorted((HERE / "prompt-skills").glob("*/SKILL.md")):
    FILES[f"ai-gate/prompt-skills/{_skill.parent.name}/SKILL.md"] = _skill
for _f in sorted((HERE / "eval-fixtures").glob("*.md")):
    FILES[f"ai-gate/eval-fixtures/{_f.name}"] = _f
# 공공 SI 스킬(takgon-*): 마스터가 ~/.claude/skills 에 바로 있다(프롬프트 스킬과 달리 동기화 대상이 아님).
# ECC(MIT) 기반 수정판이라 폴더의 LICENSE-ECC.txt 고지도 같이 내보낸다.
for _f in sorted((HOME / ".claude" / "skills").glob("takgon-*/*")):
    if _f.is_file() and _f.name in ("SKILL.md", "LICENSE-ECC.txt"):
        FILES[f"skills/{_f.parent.name}/{_f.name}"] = _f

TOKEN_PATTERNS = [r"gh[pousr]_[A-Za-z0-9]{20,}", r"glpat-[A-Za-z0-9_-]{20,}", r"sk-[A-Za-z0-9_-]{20,}",
                  r"AKIA[0-9A-Z]{16}", r"xox[baprs]-[A-Za-z0-9-]{10,}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"]


def load_private(allow_missing: bool = False) -> dict:
    if not PRIVATE.exists():
        if not allow_missing:
            raise FileNotFoundError(PRIVATE)
        print(f"[경고] {PRIVATE.name} 이 없어 사내 값 치환·금지어 검사를 건너뜁니다(--no-private). 공개 전에 직접 확인하세요.")
        return {"replacements": {}, "forbidden": []}
    data = json.loads(PRIVATE.read_text(encoding="utf-8"))
    return {"replacements": data.get("replacements", {}), "forbidden": data.get("forbidden", [])}


def account_ids() -> tuple:
    codex = [Path(p).name for p in glob.glob(str(APPDATA / "orca" / "codex-accounts" / "*"))]
    claude = [Path(p).name for p in glob.glob(str(APPDATA / "orca" / "claude-profiles" / "*"))]
    return codex, claude


def home_forms() -> dict:
    win = str(HOME)                       # C:\Users\name
    fwd = win.replace("\\", "/")          # C:/Users/name
    msys = "/" + fwd[0].lower() + fwd[2:]  # /c/Users/name
    return {"win": win, "fwd": fwd, "msys": msys}


def sanitize(rel: str, text: str, private: dict) -> str:
    h = home_forms()
    codex_ids, claude_ids = account_ids()
    for old, new in private["replacements"].items():
        text = text.replace(old, new)
    if rel.endswith(".py"):
        for cid in codex_ids:  # 원시 문자열 경로 속 계정 id → 환경변수
            text = re.sub(r'r"' + re.escape(h["win"]) + r'\\([^"]*?)\\' + re.escape(cid) + r'\\([^"]*)"',
                          lambda m: f'os.path.join(os.path.expanduser(r"~\\{m.group(1)}"), {ENV_ID}, r"{m.group(2)}")',
                          text)
            text = text.replace(f'"{cid}"', ENV_ID)
        text = re.sub(r'r"' + re.escape(h["win"]) + r'\\([^"]*)"',
                      lambda m: f'os.path.expanduser(r"~\\{m.group(1)}")', text)
        text = text.replace(h["fwd"] + "/", "~/")
    elif rel.endswith(".json"):
        text = text.replace(h["fwd"] + "/", "C:/Users/<you>/")
        text = text.replace(h["win"].replace("\\", "\\\\"), "C:\\\\Users\\\\<you>")
    else:
        text = text.replace(h["fwd"] + "/", "$HOME/").replace(h["win"], "~").replace(h["msys"], "~")
    for cid in codex_ids:
        text = text.replace(cid, "<orca-codex-account-id>")
    for pid in claude_ids:
        text = text.replace(pid, "<orca-claude-profile-id>")
    return text


def gate_hooks(hooks):
    """훅 설정에서 게이트·동기화 훅 핸들러만 남긴다(Orca 상태 훅 등은 뺀다). 남는 핸들러가 없는 그룹·이벤트는 지운다."""
    kept = {}
    for event, groups in (hooks or {}).items():
        new_groups = []
        for group in groups:
            handlers = [h for h in group.get("hooks", []) if any(m in h.get("command", "") for m in GATE_HOOK_MARKS)]
            if handlers:
                new_groups.append({**group, "hooks": handlers})
        if new_groups:
            kept[event] = new_groups
    return kept or None


def snippets() -> dict:
    """설정 파일에서 게이트 관련 부분만 뽑는다(인증·개인 허용 목록·Orca 상태 훅 제외)."""
    def load(p):
        return json.loads((HOME / p).read_text(encoding="utf-8"))
    c = load(".claude/settings.json")
    perm = c.get("permissions", {})
    a = load(".gemini/antigravity-cli/settings.json")
    g = load(".gemini/settings.json")
    x = load(".codex/hooks.json")  # Orca 가 넣는 상태 훅(.orca/agent-hooks)은 개인 환경이라 뺀다
    data = {
        "config/claude/settings.gate-snippet.json":
            {"permissions": {k: perm[k] for k in ("ask", "deny") if perm.get(k)}, "hooks": gate_hooks(c.get("hooks"))},
        "config/agy/settings.deny-snippet.json": {"permissions": {"deny": a.get("permissions", {}).get("deny")}},
        "config/gemini/settings.hooks-snippet.json": {"hooks": gate_hooks(g.get("hooks"))},
        "config/codex/hooks.json": {**x, "hooks": gate_hooks(x.get("hooks"))},
    }
    return {rel: json.dumps(obj, ensure_ascii=False, indent=2) + "\n" for rel, obj in data.items()}


def build(private: dict) -> dict:
    out = {}
    for rel, src in FILES.items():
        out[rel] = sanitize(rel, src.read_text(encoding="utf-8"), private)
    for rel, text in snippets().items():
        out[rel] = sanitize(rel, text, private)
    return out


def leaks(files: dict, private: dict) -> list:
    codex_ids, claude_ids = account_ids()
    words = [HOME.name] + codex_ids + claude_ids + private["forbidden"]
    pattern = re.compile("|".join([re.escape(w) for w in words if w] + TOKEN_PATTERNS), re.IGNORECASE)
    found = []
    for rel, text in files.items():
        for no, line in enumerate(text.splitlines(), 1):
            m = pattern.search(line)
            if m:
                found.append(f"{rel}:{no}: '{m.group(0)}'")
    return found


def normalize(text: str) -> str:
    return text.replace("\r\n", "\n")


def compare(repo: Path, files: dict) -> tuple:
    changed = [rel for rel, text in files.items()
               if not (repo / rel).exists() or normalize((repo / rel).read_text(encoding="utf-8")) != normalize(text)]
    existing = {p.relative_to(repo).as_posix() for p in repo.rglob("*")
                if p.is_file() and ".git" not in p.relative_to(repo).parts and "__pycache__" not in p.parts}
    stale = [rel for rel in sorted(existing - set(files)) if rel.split("/", 1)[0] in MANAGED_DIRS]
    ignored = git_ignored(repo, stale)  # --test 가 저장소 사본 훅 옆에 남기는 *.log 등은 커밋 대상이 아니다
    return changed, [rel for rel in stale if rel not in ignored]


GIT_ARGS_CHUNK = 200  # 경로 200개 × 평균 100자 안팎이면 명령줄 한도 안에 든다


def git_ignored(repo: Path, rels: list) -> set:
    """rels 중 .gitignore 로 무시되는 경로. 추적 중인 파일은 무시 대상이 아니다. git 이 판정 못 하면 빈 집합."""
    ignored = set()
    # --stdin 은 Git for Windows 에서 일부 줄을 빠뜨려(2026-11-18 실측) 경로를 인자로 넘긴다.
    # Windows 명령줄 한도(32K자)를 넘지 않게 나눠 넘긴다. -z 는 --stdin 전용이라, 한글 경로가 "\352..." 로
    # 이스케이프되지 않도록 이 호출에만 core.quotePath=false 를 준다(설정 파일은 바꾸지 않는다).
    for i in range(0, len(rels), GIT_ARGS_CHUNK):
        try:
            r = subprocess.run(["git", "-C", str(repo), "-c", "core.quotePath=false", "check-ignore", "--",
                                *rels[i:i + GIT_ARGS_CHUNK]], capture_output=True, text=True, encoding="utf-8")
        except OSError:
            return ignored
        if r.returncode in (0, 1):
            ignored.update(r.stdout.splitlines())
    return ignored


def repo_test_env(repo: Path) -> dict:
    """저장소 사본에 있는 훅·정책만 테스트 대상으로 지정한다(없는 파일은 설치된 위치를 그대로 읽는다)."""
    mapping = {
        "NODE4_CLAUDE_HOOK": "hooks/claude/node4-approval-gate.py",
        "NODE4_AGY_HOOK": "hooks/agy/node4-approval-gate-agy.py",
        "NODE4_CODEX_HOOK": "hooks/codex/node4-approval-gate-codex.py",
        "NODE4_GEMINI_POLICY_DIR": "config/gemini",
        "NODE4_AGY_HOOKS_JSON": "config/agy/hooks.json",
    }
    return {k: str(repo / rel) for k, rel in mapping.items() if (repo / rel).exists()}


def run_tests(repo: Path) -> int:
    env = dict(os.environ)
    env.update(repo_test_env(repo))
    codex_ids, _ = account_ids()
    if codex_ids and "ORCA_CODEX_ACCOUNT_ID" not in env:
        env["ORCA_CODEX_ACCOUNT_ID"] = codex_ids[0]
    if (HERE / "skip-orca-codex").exists():  # 표시 파일은 공개하지 않으므로 저장소 사본에는 환경변수로 알린다
        env["NODE4_SKIP_ORCA_CODEX"] = "1"
    return subprocess.run([sys.executable, "-B", str(repo / "ai-gate" / "test_gate_hooks_in_sync.py")], env=env).returncode


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, default=DEFAULT_REPO)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--no-private", action="store_true", help="export-private.json 없이 진행(경고 출력)")
    args = ap.parse_args()
    if not (args.repo / ".git").exists():
        print(f"저장소가 아닙니다: {args.repo}")
        return 2

    try:
        private = load_private(args.no_private)
    except FileNotFoundError as e:
        print(f"[중단] 비공개 치환표가 없습니다: {e}")
        print("  만들거나, 사내 값 검사를 건너뛰려면 --no-private 를 주세요.")
        return 2
    files = build(private)
    found = leaks(files, private)
    if found:
        print("[중단] 공개하면 안 되는 값이 남았습니다. 자리표시자 규칙이나 export-private.json 을 고치세요:")
        print("\n".join("  " + f for f in found))
        return 3

    changed, stale = compare(args.repo, files)
    for rel in changed:
        print(f"[{'다름' if args.check else '갱신'}] {rel}")
    for rel in stale:
        print(f"[저장소에만 있음] {rel}  (원본에서 사라졌으면 git rm 으로 지운다)")
    if not changed:
        print("변경 없음")
    if args.check:
        return 1 if changed or stale else 0

    with tempfile.TemporaryDirectory() as tmp:  # 모두 만든 뒤 한꺼번에 옮긴다
        for rel in changed:
            dst = Path(tmp) / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(files[rel], encoding="utf-8", newline="\n")
        for rel in changed:
            target = args.repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(tmp) / rel, target)

    if args.test:
        code = run_tests(args.repo)
        print("저장소 사본 동기화 테스트:", "통과" if code == 0 else f"실패(종료 코드 {code})")
        if code:
            return 4
    if changed:
        print(f"\n다음: cd {args.repo} && git diff 로 확인 후 커밋·push")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())

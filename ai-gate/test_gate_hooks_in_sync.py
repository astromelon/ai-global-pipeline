"""Node 4 게이트 훅 동기화·판정 테스트.

Claude·agy·Codex 훅은 같은 판정 목록(GATED), 따옴표 처리 규칙, 자격증명 가림 목록(REDACTIONS)을
각자 들고 있다. 한쪽만 고치면 도구마다 게이트 범위·로그 가림이 조용히 달라지므로 이 테스트로 고정한다.

실행:  python ~/.ai-gate/test_gate_hooks_in_sync.py -v
경로 덮어쓰기(검증용): 환경변수 NODE4_CLAUDE_HOOK, NODE4_AGY_HOOK, NODE4_CODEX_HOOK
"""
import importlib.util
import os
import re
import shutil
import subprocess
import unittest

HOOKS = {
    "claude": os.environ.get("NODE4_CLAUDE_HOOK", os.path.expanduser(r"~\.claude\hooks\node4-approval-gate.py")),
    "agy": os.environ.get("NODE4_AGY_HOOK", os.path.expanduser(r"~\.gemini\config\hooks\node4-approval-gate-agy.py")),
    "codex": os.environ.get("NODE4_CODEX_HOOK", os.path.expanduser(r"~\.codex\hooks\node4-approval-gate-codex.py")),
}

# 모든 훅이 똑같이 판정해야 하는 명령 (명령, 걸려야 하는 항목 목록)
SAMPLE_COMMANDS = [
    # 기본 판정
    ("git status", []),
    ("git log --grep push", []),
    ("git -C x log", []),
    ("docker run --rm img", []),
    ("./mvnw test -Dtest=A", []),
    ("git branch -d fix/a", []),
    ("git push -u origin HEAD", ["git push"]),
    ("git -C . merge --abort", ["git merge"]),
    ("git --no-pager push", ["git push"]),
    ("git -c a=b rebase origin/main", ["git rebase"]),
    ("git reset --hard HEAD~1", ["git reset --hard"]),
    ("git clean -fd", ["git clean"]),
    ("git branch -D fix/a", ["git branch -D"]),
    ("glab mr merge 1", ["glab mr"]),
    ("rm -rf build", ["rm"]),
    ("Remove-Item foo", ["Remove-Item"]),
    ("del foo.txt", ["del/rmdir"]),
    ("git add a; git push", ["git push"]),
    # 하이픈이 붙은 읽기 전용 git 하위 명령은 게이트 대상이 아니다 (2026-11-09 agy merge-base 오탐)
    ("git merge-base feat/sample-alert origin/dev", []),
    ("git merge-tree a b", []),
    ("git checkout-index -f -a", ["git checkout-index -f"]),  # 2026-11-13 부터 게이트 대상(-f 는 작업 트리 덮어쓰기)
    ("git push-certs", []),
    ('$env:LC_ALL="C.UTF-8"; cd C:\\workspace\\app; git merge-base a origin/dev', []),
    ("git merge-base a b; git merge --ff-only a", ["git merge"]),
    # 커밋 안 된 작업을 지우는 명령: checkout -- / restore / stash drop·clear
    ("git checkout main", []),
    ("git checkout -b fix/a", []),
    ("git checkout -- src/a.java", ["git checkout --"]),
    ("git checkout .", ["git checkout --"]),
    ("git checkout HEAD -- src/a.java", ["git checkout --"]),
    ("git checkout -f main", ["git checkout --"]),
    ("git -C repo checkout --force main", ["git checkout --"]),
    ("git checkout main && git pull --ff-only", []),
    ("git restore src/a.java", ["git restore"]),
    ("git restore .", ["git restore"]),
    ("git restore --staged src/a.java", []),
    ("git restore -S src/a.java", []),
    ("git restore --staged --worktree src/a.java", ["git restore"]),
    ("git stash", []),
    ("git stash pop", []),
    ("git stash list", []),
    ("git stash drop", ["git stash drop/clear"]),
    ("git stash drop stash@{1}", ["git stash drop/clear"]),
    ("git stash clear", ["git stash drop/clear"]),
    ('git commit -m "restore old checkout -- behavior"', []),
    # 오탐 제거: 따옴표 안의 단순 문자열은 판정하지 않는다
    ('git commit -m "fix rm bug"', []),
    ('echo "git push origin main"', []),
    ("$x.Replace('(r\"\\bglab\\s+mr\\b\", \"glab mr\"),','')", []),
    ("python -c \"print('git push')\"", []),
    ('Write-Output "run git merge later"', []),
    # 계속 막아야 함: 셸에 넘기는 따옴표 안 명령
    ('cmd /c "git push origin main"', ["git push"]),
    ('cmd.exe /d /c "git push"', ["git push"]),
    ('pwsh -NoProfile -ExecutionPolicy Bypass -Command "git -C . merge --abort"', ["git merge"]),
    ("bash -c 'rm -rf build'", ["rm"]),
    ('Invoke-Expression "git push"', ["git push"]),
    ('ssh deploy@host "git push origin main"', ["git push"]),
    ("cmd /c \"echo 'git push'\"", []),  # 셸 명령 안의 echo 문자열은 여전히 문자열
    # 계속 막아야 함: 따옴표로 감싼 실행 파일 경로
    ('& "C:\\Program Files\\Git\\cmd\\git.exe" push origin main', ["git push"]),
    # 계속 막아야 함: 따옴표 인자 / 닫히지 않은 따옴표 / 따옴표 뒤 실제 명령
    ('git push "origin" "main"', ["git push"]),
    ('Remove-Item "C:\\tmp\\x"', ["Remove-Item"]),
    ('git push "origin', ["git push"]),
    ('echo "done" && git push', ["git push"]),
    # 2026-11-09 우회 변형 보강: 실행 파일 이름·별칭·.NET 직접 호출·다른 CLI 머지
    ("git.exe push origin main", ["git push"]),
    ("/usr/bin/rm -rf build", ["rm"]),
    ("ri build -Recurse", ["del/rmdir"]),
    ("erase a.txt", ["del/rmdir"]),
    ("[IO.File]::Delete('a.txt')", [".NET Delete"]),
    ("[System.IO.Directory]::Delete('build', $true)", [".NET Delete"]),
    ("Start-Process git -ArgumentList 'push'", ["Start-Process git"]),
    ("Start-Process -FilePath git.exe -ArgumentList @('push','origin')", ["Start-Process git"]),
    ("git switch --discard-changes main", ["git switch --discard-changes"]),
    ("git switch -f main", ["git switch --discard-changes"]),
    ("glab api -X PUT projects/6/merge_requests/1/merge", ["glab api 쓰기"]),
    ("glab api --method POST projects/6/repository/branches", ["glab api 쓰기"]),
    ("gh pr merge 12 --rebase", ["gh pr merge"]),
    # 대조: 막지 않아야 함
    ("git switch main", []),
    ("git switch -c feat/a", []),
    ("glab api projects/6", []),
    ("gh pr view 12", []),
    ("Start-Process notepad", []),
    ("git config --get remote.origin.url", []),
    ("echo prime", []),  # 'ri' 가 단어 중간에 있는 경우
    # 2026-11-10 우회 보강: 결합 셸 옵션(-lc), 따옴표로 쪼갠 단어, 줄 끝 rm, 중괄호·백틱 뒤, cmd 슬래시 옵션, 긴 옵션·축약
    ("bash -lc 'git push'", ["git push"]),
    ('bash -ic "rm -rf build"', ["rm"]),
    ('git "push" origin main', ["git push"]),
    ("git 'reset' --hard", ["git reset --hard"]),
    ('git pu""sh origin main', ["git push"]),
    ('"rm" -rf build', ["rm"]),
    ("find . -name x | xargs rm", ["rm"]),
    ("if ($x) {rm a.txt}", ["rm"]),
    ("&{ri a.txt}", ["del/rmdir"]),
    ("del/q a.txt", ["del/rmdir"]),
    ("rd/s/q build", ["del/rmdir"]),
    ("git branch -Df x", ["git branch -D"]),
    ("git branch --delete --force x", ["git branch -D"]),
    ("git checkout HEAD src/a.java", ["git checkout --"]),
    # 오탐 제거·대조: 막지 않아야 함
    ("docker rm c1", []),
    ("git rm --cached a", []),
    ("echo rm x", []),
    ('git commit -m "rm"', []),
    ('echo "rm"', []),
    ("git branch --delete fix/a", []),
    ("git branch -a", []),
    ("git checkout -b fix/a origin/main", []),
    ("git checkout main 2>&1", []),
    ("cd ri/x", []),
    # 2026-11-13 우회 보강(H1): 따옴표로 감싼 옵션·하위 명령
    ('git reset "--hard" HEAD', ["git reset --hard"]),
    ("git branch '-D' x", ["git branch -D"]),
    ('git checkout "."', ["git checkout --"]),
    ('git stash "drop"', ["git stash drop/clear"]),
    ('glab "mr" merge 1', ["glab mr"]),
    ('gh pr "merge" 1', ["gh pr merge"]),
    ('glab api -X "DELETE" /x', ["glab api 쓰기"]),
    # (H2) 셸별 따옴표·이스케이프·주석·heredoc
    (r'echo "a\\" ; rm -rf build ; echo "b"', ["rm"]),
    (r'echo "C:\tmp\" ; Remove-Item build ; echo "b"', ["Remove-Item"]),
    ("echo hi # don't\nrm -rf build\necho 'done'", ["rm"]),
    ("cat <<EOF\nit's\nEOF\nrm -rf build; echo 'x'", ["rm"]),
    # (H3) 실행 파일 이름 변형
    ("rm.exe -rf build", ["rm"]),
    ('"/bin/rm" -rf build', ["rm"]),
    ('env "rm" -rf build', ["rm"]),
    ('FOO=1 "rm" -rf build', ["rm"]),
    (r'"C:\tools\rm.exe" -rf build', ["rm"]),
    ("gh.exe pr merge 1", ["gh pr merge"]),
    ("glab.exe mr merge 1", ["glab mr"]),
    ("git.cmd push", ["git push"]),
    # (M1) 셸 전달 경로
    ('powershell "Remove-Item build -Recurse"', ["Remove-Item"]),
    ('echo "rm -rf build" | bash', ["rm"]),
    ('bash <<< "rm -rf build"', ["rm"]),
    ('Start-Process cmd -ArgumentList "/c git push"', ["git push"]),
    ('Start-Process pwsh -ArgumentList "-c","rm x"', ["rm"]),
    ('echo "$(git push)"', ["git push"]),
    ("bash <<EOF\ngit push origin main\nEOF", ["git push"]),
    ('iex @"\ngit push\n"@', ["git push"]),
    # (M2) 옵션 약어·묶음, 줄 이음·이스케이프
    ("git reset --har HEAD", ["git reset --hard"]),
    ("git reset --h HEAD", ["git reset --hard"]),
    ("git branch --del --for x", ["git branch -D"]),
    ("git branch -d --force x", ["git branch -D"]),
    ("git branch -d x -f", ["git branch -D"]),
    ("git switch --discard main", ["git switch --discard-changes"]),
    ("git switch --di main", ["git switch --discard-changes"]),
    ("git checkout --fo main", ["git checkout --"]),
    ("git checkout -qf main", ["git checkout --"]),
    ("git restore --staged --w a", ["git restore"]),
    ("git restore -SW a", ["git restore"]),
    ("git \\\npush origin main", ["git push"]),
    (r"git pu\sh origin main", ["git push"]),
    ("git pu`sh origin main", ["git push"]),
    # 오탐 대조(2026-11-13): 막지 않아야 함
    ('git commit -m "fix: git push later"', []),
    ('git log --grep "push"', []),
    ('./build.sh "x"', []),
    ('git commit -m "del"', []),
    ("cat <<EOF > notes.md\nrun git push origin main\nrm -rf build\nEOF", ["git push", "rm"]),  # pwsh 는 heredoc 미인식으로 합집합 오탐(bash 단독은 [])
    ("cat <<'EOF' > notes.md\nrun git push $(x)\nEOF", ["git push"]),  # pwsh 는 heredoc 미인식으로 합집합 오탐(bash 단독은 [])
    ("git commit -m \"$(cat <<'EOF'\nfix: don't git push or rm -rf\nEOF\n)\"", ["git push", "rm"]),  # pwsh 는 heredoc 미인식(bash 단독은 [])
    ("git commit -m @'\nmsg rm and git push\n'@", []),
    ('git branch --format="%(refname:short)"', []),
    ("git branch -a --format x", []),
    ("git branch -d my-feature", []),
    ("git reset --help", []),
    ("git reset --soft HEAD~1", []),
    ("git switch --detach HEAD", []),
    ('echo "rm -rf" | grep x', []),
    ("ssh-keygen -C 'rm x'", []),
    ('git commit -m "use bash" -m "rm old"', []),
    ('$s = @"\ngit push\n"@\nInvoke-Expression $s', []),  # 변수 경유는 알려진 한계(규칙 문서로 금지)
    # 2026-11-13 리뷰 1차 보강(R1~R5)
    ("cat <<EOF$x\nEOF$x\nrm -rf build\nEOF", ["rm"]),
    ("cat <<'EOF'x\nEOFx\ngit push origin main\nEOF", ["git push"]),
    ("cat <<E'OF'\nEOF\nrm -rf build\nE", ["rm"]),
    ("echo $((1<<EOF))\nrm -rf build\nEOF", ["rm"]),
    ("<# <<EOF #>\nRemove-Item -Recurse build\n#\nEOF", ["Remove-Item"]),
    ("where.exe --% <<EOF\nRemove-Item -Recurse build\nEOF", ["Remove-Item"]),
    ('git reset --"hard" HEAD', ["git reset --hard"]),
    ('git reset -""-hard', ["git reset --hard"]),
    ("git branch -'D' x", ["git branch -D"]),
    ('git checkout -"f" main', ["git checkout --"]),
    (r"printf 'git push\n' | bash", ["git push"]),
    ('git -c core.sshCommand="ssh -i k" push origin main', ["git push"]),
    # 2026-11-13 같은 효과의 명령 보강: git rm / git pull / update-ref -d / checkout-index -f / worktree remove -f
    ("git rm a.txt", ["git rm"]),
    ("git rm -rf .", ["git rm"]),
    ("git -C repo rm -r src", ["rm", "git rm"]),  # 기존 rm 라벨도 함께 걸린다(-C 경로 뒤 rm)
    ('git "rm" -r src', ["git rm"]),
    ("git rm -r --cached .", []),
    ("git rm --cached a; git rm b", ["git rm"]),
    ("git pull", ["git pull"]),
    ("git pull origin main", ["git pull"]),
    ("git pull --rebase", ["git pull"]),
    ("git pull -r origin main", ["git pull"]),
    ("git pull --ff-only --rebase", ["git pull"]),
    ("git pull --rebase=merges --ff-only", ["git pull"]),
    ("git -c pull.rebase=true pull", ["git pull"]),
    ("git pull --ff-only origin main", []),
    ("git pull --ff-only", []),
    ("git pull --no-rebase --ff-only", []),
    ("git update-ref -d refs/heads/x", ["git update-ref -d"]),
    ("git update-ref --delete refs/heads/x abc123", ["git update-ref -d"]),
    ("git update-ref refs/heads/x HEAD", []),  # ref 덮어쓰기는 알려진 한계
    ("git update-ref -m msg refs/heads/x HEAD", []),
    ("git checkout-index -af", ["git checkout-index -f"]),
    ("git checkout-index --force -- a.txt", ["git checkout-index -f"]),
    ("git checkout-index -a", []),
    ("git checkout-index --prefix=out/ -a", []),
    ("git worktree remove --force ../wt", ["git worktree remove --force"]),
    ("git worktree remove -f ../wt", ["git worktree remove --force"]),
    ("git worktree remove ../wt", []),
    ("git worktree add ../wt fix/a", []),
    ("git worktree list", []),
    # find -delete / unlink / .Delete()
    ("find . -name '*.tmp' -delete", ["find -delete"]),
    ("find build -type f -delete", ["find -delete"]),
    ("find . -name x -exec rm {} \\;", ["rm"]),
    ("find . -name '*.tmp'", []),
    ('git commit -m "find -delete"', []),
    ("unlink a.txt", ["unlink"]),
    ("sudo unlink /tmp/x", ["unlink"]),
    ("find . -name x | xargs unlink", ["unlink"]),
    ("find . -name x -exec unlink {} +", ["unlink"]),
    ("/usr/bin/unlink a", ["unlink"]),
    ("ls; unlink a", ["unlink"]),
    ("grep -rn unlink src", []),
    ("man unlink", []),
    ('echo "unlink a"', []),
    ("git add src/unlink.py", []),
    ("(Get-Item a.txt).Delete()", [".Delete()"]),
    ("$f.Delete()", [".Delete()"]),
    ("(Get-Item build).Delete($true)", [".Delete()"]),
    ('git commit -m "call x.Delete()"', []),
    ("$list.Remove(1)", []),
    # 스크립트 속 삭제: 따옴표 밖 인터프리터 + 원문(따옴표·heredoc 안 포함)의 삭제 API
    ("python -c \"import shutil; shutil.rmtree('build')\"", ["스크립트 삭제"]),
    ("python3 -c 'import os; os.remove(\"a.txt\")'", ["스크립트 삭제"]),
    ("python - <<'EOF'\nimport shutil\nshutil.rmtree('build')\nEOF", ["스크립트 삭제"]),
    ("node -e \"require('fs').rmSync('dist', {recursive: true})\"", ["스크립트 삭제"]),
    ("node -e \"require('rimraf').sync('dist')\"", ["스크립트 삭제"]),
    ("py -c \"from pathlib import Path; Path('a').unlink()\"", ["스크립트 삭제"]),
    ("ruby -e 'FileUtils.rm_rf(\"build\")'", ["스크립트 삭제"]),
    ("perl -e 'unlink \"a.txt\"'", ["스크립트 삭제"]),
    ("php -r \"unlink('a.txt');\"", ["스크립트 삭제"]),
    ("deno eval \"await Deno.remove('x')\"", ["스크립트 삭제"]),
    ("echo \"shutil.rmtree('x')\" | python", ["스크립트 삭제"]),
    ('& "C:\\Python312\\python.exe" -c "import os; os.remove(\'a\')"', ["스크립트 삭제"]),
    # 대조: 막지 않아야 함
    ('git commit -m "use shutil.rmtree"', []),
    ('git commit -m "fix python shutil.rmtree bug"', []),  # 인터프리터 이름이 따옴표 안에만 있음
    ("pip install rimraf", []),
    ("python -m pip install rimraf", []),
    ("npm i -D rimraf", []),
    ("python -m pytest -k unlink", []),
    ("python -B ai-gate/test_gate_hooks_in_sync.py -v", []),
    ("cat > clean.py <<'EOF'\nimport shutil\nshutil.rmtree('build')\nEOF", []),  # 파일 쓰기만 함
    ("python clean.py", []),  # 스크립트 파일 속 삭제는 알려진 한계
    ("grep -rn shutil.rmtree src", []),
    ("python -c \"import os; print(os.getcwd())\"", []),
    # 2026-11-13 리뷰 1차 보강(R2, R4)
    ("find . -print0 | xargs -0 -n1 unlink", ["unlink"]),
    ("xargs -n1 unlink < list.txt", ["unlink"]),
    ("sudo -u x unlink a", ["unlink"]),
    ('grep -rn "fs.rmSync(" packages/node', []),
    ('rg "os.remove(" src/py', []),
    ('/usr/bin/python3 -c "import shutil; shutil.rmtree(\'b\')"', ["스크립트 삭제"]),
]

# 셸을 지정한 판정 (명령, 셸, 걸려야 하는 항목). Claude 훅은 Bash 도구 → "bash", PowerShell 도구 → "pwsh" 로 판정한다.
SHELL_SAMPLE_COMMANDS = [
    (r'echo "C:\tmp\" ; Remove-Item build ; echo "b"', "pwsh", ["Remove-Item"]),  # pwsh 는 \ 가 이스케이프 아님
    (r'echo "C:\tmp\" ; Remove-Item build ; echo "b"', "bash", []),  # bash 에서는 한 문자열(닫히지 않음)
    (r'echo "a\\" ; rm -rf build ; echo "b"', "bash", ["rm"]),
    (r'echo "a\\" ; rm -rf build ; echo "b"', "pwsh", ["rm"]),
    (r"git pu\sh origin main", "bash", ["git push"]),
    (r"git pu\sh origin main", "pwsh", []),
    ("git pu`sh origin main", "pwsh", ["git push"]),
    ("git pu`sh origin main", "bash", []),
    ("git \\\npush origin main", "bash", ["git push"]),
    ("cat <<EOF\nit's\nEOF\nrm -rf build; echo 'x'", "bash", ["rm"]),
    ("cat <<EOF\nit's\nEOF\nrm -rf build; echo 'x'", "pwsh", []),  # pwsh 는 heredoc 미인식(it's~echo ' 가 문자열)
    ('git reset "--hard" HEAD', "pwsh", ["git reset --hard"]),
    ("git status", "bash", []),
    ("x" * 100_001, "bash", ["명령 길이 초과"]),
    # 리뷰 1차 보강(R1, R2, R4)
    ("cat <<EOF$x\nEOF$x\nrm -rf build\nEOF", "bash", ["rm"]),
    ("cat <<'EOF'x\nEOFx\ngit push origin main\nEOF", "bash", ["git push"]),
    ("cat <<E'OF'\nEOF\nrm -rf build\nE", "bash", ["rm"]),
    ("echo $((1<<EOF))\nrm -rf build\nEOF", "bash", ["rm"]),
    ("cat <<EOF > notes.md\nrun git push origin main\nrm -rf build\nEOF", "bash", []),
    ("cat <<'EOF' > notes.md\nrun git push $(x)\nEOF", "bash", []),
    ("git commit -m \"$(cat <<'EOF'\nfix: don't git push or rm -rf\nEOF\n)\"", "bash", []),
    ("<# <<EOF #>\nRemove-Item -Recurse build\n#\nEOF", "pwsh", ["Remove-Item"]),
    ("where.exe --% <<EOF\nRemove-Item -Recurse build\nEOF", "pwsh", ["Remove-Item"]),
    (r"printf 'git push\n' | bash", "bash", ["git push"]),
    # 2026-11-13 스크립트 속 삭제: heredoc 본문(bash)·문자열(pwsh 는 heredoc 미인식) 어느 쪽이든 원문에서 삭제 API 를 본다
    ("python - <<'EOF'\nimport shutil\nshutil.rmtree('build')\nEOF", "bash", ["스크립트 삭제"]),
    ("python - <<'EOF'\nimport shutil\nshutil.rmtree('build')\nEOF", "pwsh", ["스크립트 삭제"]),
]

# 세 훅이 글자 그대로 같아야 하는 판정 공통 블록의 시작·끝 표시
COMMON_BLOCK_START = "# ==== 판정 공통 블록 시작"
COMMON_BLOCK_END = "# ==== 판정 공통 블록 끝 ===="

SAMPLE_SECRETS = [
    "git push https://user:glpat-ABCDEFGH12345678@git.example.com/x.git HEAD",
    "GITLAB_TOKEN=supersecret123 glab mr merge --token abcdef123456 1",
    "curl --password=hunter2 -H x",
]


def load(path: str, name: str):
    """훅 파일을 모듈로 불러온다(main()은 실행되지 않는다)."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GateHooksInSyncTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = {name: load(path, f"{name}_gate") for name, path in HOOKS.items()}
        cls.reference = cls.modules["claude"]

    def others(self):
        return [(name, m) for name, m in self.modules.items() if name != "claude"]

    def test_gated_lists_identical(self):
        # Given 각 훅의 GATED 목록 / When Claude 훅과 비교 / Then 정규식·라벨·순서가 모두 같다
        for name, module in self.others():
            with self.subTest(hook=name):
                self.assertEqual(self.reference.GATED, module.GATED,
                                 f"{name} 훅의 GATED 목록이 Claude 훅과 다릅니다.")

    def test_quote_rules_identical(self):
        for name, module in self.others():
            for attr in ("SHELL_WORD", "PIPE_TO_SHELL", "QUOTED_TOOL", "QUOTED_EXE", "SIMPLE_WORD",
                         "COMMAND_POSITION", "QUOTED_ARG_CONTEXT", "HEREDOC", "HERESTRING"):
                with self.subTest(hook=name, attr=attr):
                    ref, other = getattr(self.reference, attr), getattr(module, attr)
                    self.assertEqual((ref.pattern, ref.flags), (other.pattern, other.flags))
            for mode in self.reference.SHELL_MODES:
                with self.subTest(hook=name, attr="SPECIAL", mode=mode):
                    ref, other = self.reference.SPECIAL[mode], module.SPECIAL[mode]
                    self.assertEqual((ref.pattern, ref.flags), (other.pattern, other.flags))

    def test_redaction_lists_identical(self):
        def spec(module):
            return [(p.pattern, p.flags, r) for p, r in module.REDACTIONS]
        for name, module in self.others():
            with self.subTest(hook=name):
                self.assertEqual(spec(self.reference), spec(module),
                                 f"{name} 훅의 REDACTIONS 목록이 Claude 훅과 다릅니다.")

    def test_log_limits_identical(self):
        for name, module in self.others():
            for attr in ("LOG_MAX_BYTES", "COMMAND_MAX_CHARS", "JUDGE_MAX_CHARS", "OVERSIZE_LABEL",
                         "CONTEXT_MAX_CHARS", "NEST_MAX_DEPTH", "SHELL_MODES", "QUOTED_ARG_TOOLS",
                         "COMMENT_START"):
                with self.subTest(hook=name, attr=attr):
                    self.assertEqual(getattr(self.reference, attr), getattr(module, attr))

    def test_verdict_on_sample_commands(self):
        for name, module in self.modules.items():
            for command, expected in SAMPLE_COMMANDS:
                with self.subTest(hook=name, command=command):
                    self.assertEqual(module.gate_hits(command), expected)

    def test_common_block_identical(self):
        # Given 세 훅 소스 / When 판정 공통 블록(시작~끝 표시 줄)을 잘라 비교 / Then 글자 그대로 같다
        from pathlib import Path

        def block(path):
            text = Path(path).read_text(encoding="utf-8")
            start, end = text.find(COMMON_BLOCK_START), text.find(COMMON_BLOCK_END)
            self.assertTrue(0 <= start < end, f"{path} 에 판정 공통 블록 표시가 없습니다")
            return text[start:end]
        reference = block(HOOKS["claude"])
        for name in ("agy", "codex"):
            with self.subTest(hook=name):
                self.assertEqual(reference, block(HOOKS[name]), f"{name} 훅의 판정 공통 블록이 Claude 훅과 다릅니다")

    def test_verdict_with_shell(self):
        for name, module in self.modules.items():
            for command, shell, expected in SHELL_SAMPLE_COMMANDS:
                with self.subTest(hook=name, shell=shell, command=command[:80]):
                    self.assertEqual(module.gate_hits(command, shell), expected)

    def test_long_input_performance(self):
        # Given 판정 시간을 늘리는 긴 입력(H4) / When 판정 / Then 2초 안에 끝나고 끝의 git push 를 잡는다
        import time
        cases = {
            "16KB": "sh a " * 2500 + '"a b" ' * 600 + "; git push",
            "100KB 직전": "sh a " * 15000 + '"a b" ' * 3990 + "; git push",
            "git 옵션 반복": "git -a " * 14200 + "; git push",
            "git branch 반복": "git branch " * 9000 + "; git push",
            "git pull 반복": "git pull " * 11000 + "; git push",
            "git 옵션 반복+하위 명령 글자": "git -a " * 14000 + "; git push merge rebase reset clean branch checkout restore "
                                            "stash switch rm pull update-ref checkout-index worktree",
            "find 반복": "find " * 19900 + "; git push",
            "스크립트 API 반복": "python -c " + "os.unlink " * 9900 + "; git push",
        }
        for label, command in cases.items():
            self.assertLessEqual(len(command), self.reference.JUDGE_MAX_CHARS)
            with self.subTest(case=label, size=len(command)):
                started = time.perf_counter()
                hits = self.reference.gate_hits(command)
                elapsed = time.perf_counter() - started
                self.assertIn("git push", hits)
                self.assertLess(elapsed, 2.0, f"{label} 판정에 {elapsed:.2f}초 걸렸습니다(훅 timeout 시 fail-open)")

    def test_same_redaction_on_secrets(self):
        for command in SAMPLE_SECRETS:
            masked = self.reference.redact(command)
            for secret in ("glpat-ABCDEFGH", "supersecret123", "abcdef123456", "hunter2", "user:"):
                with self.subTest(command=command, secret=secret):
                    self.assertNotIn(secret, masked)
            for name, module in self.others():
                with self.subTest(hook=name, command=command):
                    self.assertEqual(masked, module.redact(command))


GEMINI_POLICY_DIR = os.environ.get("NODE4_GEMINI_POLICY_DIR", os.path.expanduser(r"~\.gemini\policies"))
# Gemini 가 ReDoS 위험으로 거부했던 실제 패턴(2026-11-09). 검사기가 이것을 반드시 잡아야 한다.
KNOWN_REJECTED = r"\bgit\s+(?:-\S+(?:\s+[^-\s]\S*)?\s+)*(?:checkout\b)"

# ---- Gemini CLI 0.68.0 정책 로드·판정 흉내 (2026-11-18) ----
# Gemini 가 로드하지 못하고 조용히 버린 실제 규칙(2026-11-18). 앞 4개는 (?i) 때문에 invalid,
# 뒤 3개는 ReDoS 휴리스틱(unsafe). 이식한 로더 검사가 반드시 모두 거부해야 한다.
GEMINI_DROPPED_2026_11_18 = [
    (r'''(?i)\bglab\s+api\b[^;&|\n]*(?:-X|--method)\s*=?\s*(?:PUT|POST|PATCH|DELETE)\b''', "invalid"),
    (r'''(?i)\[(?:System\.)?IO\.(?:File|Directory)\]::Delete\b''', "invalid"),
    (r'''(?i)\bStart-Process\b[^;&|\n]*\sgit(?:\.exe)?\b''', "invalid"),
    (r'''(?i)(?:^|[\s;&|{(])(?:del|rmdir|rd|erase|ri)/[sqfpa?]''', "invalid"),
    (r'''\bfind\b[^;&|\n]*\s(?:-delete|-exec(?:dir)?\s+(?:\S*/)?(?:rm|unlink))(?:\s|$)''', "unsafe"),
    (r'''(?:(?:^|[;&|({`])\s*|\b(?:sudo|xargs|env|exec|command|nohup|time)\s+|/)unlink(?:\.exe)?(?:\s|$)''', "unsafe"),
    # 7번째는 0.68 에서 ReDoS 휴리스틱으로 빠졌고, 0.74(RE2)에서는 lookahead 라 문법 오류로 빠진다
    (r'''^(?=[\s\S]*(?:(?:^|[\s;&|({`\"'])(?:python[\d.]*|py|node|deno|bun|ruby|perl|php)(?:\.exe)?(?:[\s;&|)}`\"']|$)|[/\\](?:python[\d.]*|py|node|deno|bun|ruby|perl|php)(?:\.exe)?[\"']?[ \t]+[^\s;&|)}]))[\s\S]*(?:\bshutil\.rmtree\b|\bos\.(?:remove|unlink|rmdir|removedirs)\b|\bfs(?:\.promises)?\.(?:rm|rmSync|unlink|unlinkSync|rmdir|rmdirSync)\b|\.(?:rm|rmSync|unlinkSync|rmdirSync)\s*\(|\bDeno\.remove(?:Sync)?\b|\b(?:unlink|rmdir|rmtree|remove_tree|removedirs)(?:\s*\(|\s+[$\"'@])|\brimraf(?:\.\w+)?\s*\(|[\"']rimraf[\"']|\bFileUtils\.(?:rm\w*|remove\w*)|\b(?:File|Dir)\.(?:delete|unlink|rmdir)\b)''', "invalid"),
]
# Gemini 0.74.0 이 RE2 로 바꾸며 버린 실제 규칙 모양(2026-12-18): 명령 시작 lookbehind, 끝 조건 lookahead,
# {0,1000} 반복으로 커진 프로그램(2041 > 2000). node 판정기(실제 Gemini 로더 검사)가 모두 거부해야 한다
GEMINI_DROPPED_2026_12_18 = [
    r'''[^\x00]*?(?:(?<=:")|[;&|({`]|\\n)\s*git\s+push''',
    r'''(?:|[^\x00]*?(?:[;&|({`]|\\n))git\s+reset(?![-\w])[^;&|\x00\\]{0,1000}\s--h(?!elp\b)''',
    r'''[^\x00]*?\b(?:xargs|sudo)\b[^;&|\x00]{0,1000}\sunlink(?:\s|"|\\\\[nrt"]|$)''',
]
# Gemini compileArgsPattern 의 휴리스틱 정규식(0.74 원문은 . 대신 [^\n\r\u2028\u2029]). 작성한 commandRegex 에만 적용된다.
GEMINI_NESTED_QUANTIFIER = re.compile(r"\([^)]*[*+?{].*\)[*+?{]")
GEMINI_MAX_PATTERN_LENGTH = 2048
# Gemini buildArgsPatterns 가 commandRegex 앞뒤에 붙이는 글자. 길이 제한은 붙인 뒤 전체에 적용된다
GEMINI_COMMAND_REGEX_WRAP = ('\\x00"command":"(?:', ")")


def _js_incompatible(pattern: str) -> bool:
    """RE2(Gemini 0.74+)·JS 가 거부하거나 Python 과 뜻이 다른 문법이면 True.

    lookahead·lookbehind((?= (?! (?<= (?<!)·역참조(\\1~\\9)·\\Z·소유 반복자(*+ ++ ?+ {m,n}+)는 RE2 가 거부한다
    (규칙이 통째로 빠진다). (?i) (?i: (?P< (?# (?> \\A \\z 는 RE2 가 받지만 이 프로젝트 규칙으로 쓰지 않는다(더 엄격한 쪽).
    이스케이프·문자 클래스 안은 건너뛴다.
    """
    skeleton, i, in_class = [], 0, False
    while i < len(pattern):
        c = pattern[i]
        if c == "\\":
            if not in_class and pattern[i + 1:i + 2] in ("A", "Z", "z", "1", "2", "3", "4", "5", "6", "7", "8", "9"):
                return True
            skeleton.append("E")
            i += 2
            continue
        if in_class:
            if c == "]":
                in_class = False
                skeleton.append("C")
        elif c == "[":
            in_class = True
            if pattern[i + 1:i + 2] == "]":  # []] / [^]] 의 첫 ] 는 글자
                i += 1
        else:
            skeleton.append(c)
        i += 1
    s = "".join(skeleton)
    return bool(re.search(r"\(\?[A-Za-z#>=!<-]|[*+?]\+|\{\d+(?:,\d*)?\}\+", s))


def gemini_load_error(command_regex: str):
    """Gemini 0.74.0 정책 로더가 이 commandRegex 를 버리는 이유('invalid'|'too-long'|'unsafe'), 받아들이면 None.

    RE2 프로그램 크기(2000 명령어) 한도는 Python 에서 잴 수 없어 node 판정기(실제 Gemini 로더)가 검사한다.
    """
    if len(GEMINI_COMMAND_REGEX_WRAP[0] + command_regex + GEMINI_COMMAND_REGEX_WRAP[1]) > GEMINI_MAX_PATTERN_LENGTH:
        return "too-long"
    pattern = '"command":"' + command_regex
    try:
        re.compile(pattern)
    except re.error:
        return "invalid"
    if _js_incompatible(pattern):
        return "invalid"
    if GEMINI_NESTED_QUANTIFIER.search(command_regex):
        return "unsafe"
    return None


def gemini_escape_regex(text: str) -> str:
    """Gemini escapeRegex2 와 같은 글자를 이스케이프한다."""
    return re.sub(r'[-\[\]{}()*+?.,\\^$|#\s"]', lambda m: "\\" + m.group(0), text)


def gemini_args_patterns(rule) -> list:
    """Gemini buildArgsPatterns: 규칙 하나가 만드는 정규식 문자열 목록."""
    import json
    if "commandPrefix" in rule:
        prefixes = rule["commandPrefix"] if isinstance(rule["commandPrefix"], list) else [rule["commandPrefix"]]
        return [gemini_escape_regex('"command":' + json.dumps(p, ensure_ascii=False)[:-1]) + r'(?:[\s"]|\\")'
                for p in prefixes]
    if "commandRegex" in rule:
        return [GEMINI_COMMAND_REGEX_WRAP[0].replace("\\x00", "\x00") + rule["commandRegex"] + GEMINI_COMMAND_REGEX_WRAP[1]]
    return [rule["argsPattern"]] if "argsPattern" in rule else []


def gemini_stringify_args(args: dict) -> str:
    """Gemini stableStringify(최상위): 키 정렬, 키·값 쌍마다 NUL 로 감싼다. 없는 키(undefined)만 빠지고 None 은 null."""
    import json

    def enc(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return "{" + ",".join("\0" + enc(k) + ":" + enc(args[k]) + "\0" for k in sorted(args)) + "}"


GEMINI_SHELL_WRAPPER = re.compile(r"^\s*(?:(?:(?:\S+/)?(?:sh|bash|zsh))\s+-c|cmd\.exe\s+/c|powershell(?:\.exe)?\s+"
                                  r"(?:-NoProfile\s+)?-Command|pwsh(?:\.exe)?\s+(?:-NoProfile\s+)?-Command)\s+", re.I)


def gemini_strip_shell_wrapper(command: str) -> str:
    """Gemini stripShellWrapper. bash -c "..." 본문의 shell-quote 해석은 \\" \\\\ \\$ \\` 풀기로 흉내 낸다."""
    m = GEMINI_SHELL_WRAPPER.match(command)
    if not m:
        return command.strip()
    body = command[m.end():].strip()
    if len(body) >= 2 and body[0] == body[-1] and body[0] in "\"'":
        posix_dq = m.group(0).strip().endswith("-c") and body[0] == '"'
        body = body[1:-1]
        if posix_dq:
            body = re.sub(r'\\(["\\$`])', r"\1", body)
    return body


def gemini_policy_asks(rules, args: dict) -> bool:
    """Gemini 최상위 판정 + 셸 래퍼를 벗긴 재판정 흉내. 로드 실패 규칙은 Gemini 처럼 뺀다.

    RE2 의 \\w·\\b·\\d·\\s 는 ASCII 라 re.ASCII 로 맞춘다(유니코드 공백은 별도 규칙이 잡는다).
    하위 명령(PowerShell AST·bash 파서) 재판정은 흉내 내지 않는다 — 여기서 ASK 면 Gemini 도 ASK 다.
    """
    patterns = [re.compile(p, re.ASCII) for rule in rules
                if not ("commandRegex" in rule and gemini_load_error(rule["commandRegex"]))
                for p in gemini_args_patterns(rule)]

    def asks(a):
        text = gemini_stringify_args(a)
        return any(p.search(text) for p in patterns)
    if asks(args):
        return True
    command = args.get("command")
    if isinstance(command, str):
        stripped = gemini_strip_shell_wrapper(command)
        if stripped != command.strip():
            return asks({"command": stripped, "dir_path": args.get("dir_path")} if "dir_path" in args
                        else {"command": stripped})
    return False


# Gemini 0.74.0 판정기(node). 설치된 Gemini 번들에서 실제 정책 로더(loadPoliciesFromToml)와 RE2(SafeRegExp)를 불러
# 로드 오류와 정규식 판정을 그대로 얻고, stableStringify·stripShellWrapper 만 옮겨 쓴다(PolicyEngine.check 는 명령마다
# PowerShell 파서를 띄워 2초씩 걸려 쓰지 않는다 — 하위 명령 재판정은 흉내 내지 않으며, 여기서 ASK 면 Gemini 도 ASK 다).
# 입력 {chunk, policyDir, cases:[args], probes:[commandRegex]} → 출력 {errors, asks, ms(판정마다), probesSafe}
GEMINI_POLICY_SIM_JS = r"""
import fs from "node:fs";
console.debug = () => {};
const { chunk, policyDir, cases, probes } = JSON.parse(fs.readFileSync(0, "utf8"));
const g = await import(chunk);
const loaded = await g.loadPoliciesFromToml([policyDir], () => 2);
const errors = loaded.errors.map((e) => `${e.message}: ${String(e.details || "").split("\n").pop().slice(0, 200)}`);
const pats = loaded.rules.filter((r) => r.decision === "ask_user" && r.argsPattern).map((r) => r.argsPattern);
const askRules = loaded.rules.filter((r) => r.decision === "ask_user").length;
// compileArgsPattern(0.74.0) 과 같은 검사: 길이 2048, RE2 문법, 작성한 정규식의 중첩 반복자, 프로그램 크기 2000
const NESTED = g.SafeRegExp.compile(String.raw`\([^)]*[*+?{][^\n\r\x{2028}\x{2029}]*\)[*+?{]`);
function loads(commandRegex) {
  const pattern = `\\x00"command":"(?:${commandRegex})`;
  if (pattern.length > 2048) return false;
  let re;
  try { re = g.SafeRegExp.compile(pattern); } catch { return false; }
  return !NESTED.test(commandRegex) && re.programSize <= 2000;
}
function stableStringify(v, top) {
  if (v === undefined || v === null) return "null";
  if (typeof v !== "object") return JSON.stringify(v);
  if (Array.isArray(v)) return "[" + v.map((x) => stableStringify(x, false)).join(",") + "]";
  return "{" + Object.keys(v).sort().filter((k) => v[k] !== undefined).map((k) => {
    const s = JSON.stringify(k) + ":" + stableStringify(v[k], false);
    return top ? "\0" + s + "\0" : s;
  }).join(",") + "}";
}
function stripShellWrapper(command) {
  const pattern = /^\s*(?:(?:(?:\S+\/)?(?:sh|bash|zsh))\s+-c|cmd\.exe\s+\/c|powershell(?:\.exe)?\s+(?:-NoProfile\s+)?-Command|pwsh(?:\.exe)?\s+(?:-NoProfile\s+)?-Command)\s+/i;
  const m = command.match(pattern);
  if (!m) return command.trim();
  let c = command.substring(m[0].length).trim();
  if (c.length >= 2 && ((c.startsWith('"') && c.endsWith('"')) || (c.startsWith("'") && c.endsWith("'")))) {
    const posixDq = m[0].trim().endsWith("-c") && c.startsWith('"');
    c = c.substring(1, c.length - 1);
    if (posixDq) c = c.replace(/\\(["\\$`])/g, "$1");
  }
  return c;
}
const test = (args) => { const s = stableStringify(args, true); return pats.some((p) => p.test(s)); };
const ms = [];
const asks = cases.map((args) => {
  const t0 = Date.now();
  let ask = test(args);
  if (!ask && typeof args.command === "string") {
    const stripped = stripShellWrapper(args.command);
    if (stripped !== args.command.trim()) {
      const again = { command: stripped };
      if ("dir_path" in args) again.dir_path = args.dir_path;
      ask = test(again);
    }
  }
  ms.push(Date.now() - t0);
  return ask;
});
process.stdout.write(JSON.stringify({ errors, askRules, asks, ms, probesSafe: (probes || []).map(loads) }));
process.exit(0);
"""


def find_gemini_cli_dir():
    """설치된 Gemini CLI 패키지 폴더(NODE4_GEMINI_CLI_DIR 우선). gemini 가 PATH 에 없으면 None."""
    root = os.environ.get("NODE4_GEMINI_CLI_DIR")
    if root:
        return root
    exe = shutil.which("gemini")
    if not exe:
        return None
    return os.path.join(os.path.dirname(os.path.realpath(exe)), "node_modules", "@google", "gemini-cli")


def find_gemini_policy_chunk():
    """CLI 진입점(bundle/gemini.js)이 import 하는 청크 중 정책 로더를 내보내는 것(file:// URL).

    번들에는 미리보기판 사본(다른 CLI_VERSION)도 함께 들어 있어, 실제로 실행되는 진입점의 import 만 따른다.
    청크의 CLI_VERSION 이 package.json 의 version 과 다르면 고르지 않는다. 없거나 0.74 이전 번들이면 None.
    """
    import json
    root = find_gemini_cli_dir()
    entry = os.path.join(root or "", "bundle", "gemini.js")
    if not root or not os.path.isfile(entry):
        return None
    with open(os.path.join(root, "package.json"), encoding="utf-8") as f:
        version = json.load(f).get("version", "")
    with open(entry, encoding="utf-8") as f:
        imports = re.findall(r'''import (?:[^;]*?from )?"\./(chunk-[\w-]+\.js)"''', f.read())
    for name in imports:
        path = os.path.join(root, "bundle", name)
        with open(path, "rb") as f:
            text = f.read()
        tail = text[-200000:]
        if (b"loadPoliciesFromToml" in tail and b"SafeRegExp" in tail
                and f'CLI_VERSION = "{version}"'.encode() in text):
            return "file:///" + os.path.abspath(path).replace("\\", "/").lstrip("/")
    return None


# 정상 명령에 붙여도 걸리면 안 되는 description·dir_path(규칙이 명령 값 밖으로 새는지 검사)
GEMINI_LEAKY_DESCRIPTION = ("Check status before git pull, git checkout . and rm -rf build; python uses shutil.rmtree; "
                            "unlink a; find . -delete; del/s x; Start-Process git; glab api -X POST x; {rm x}")
GEMINI_LEAKY_DIR_PATH = "C:\\dev\\rm x"
# Gemini 정책이 훅과 다르게 판정하는 훅 표본(2026-11-18). 정규식 정책으로는 따옴표·이스케이프·셸 전달을 풀 수 없다.
# 훅은 걸지만 Gemini 정책은 놓치는 것(이유)
GEMINI_KNOWN_GAPS = {
    'git pu""sh origin main': '따옴표로 쪼갠 단어',
    'git reset "--hard" HEAD': '따옴표로 감싼 옵션',
    "git branch '-D' x": '따옴표로 감싼 옵션',
    'git stash "drop"': '따옴표로 감싼 인자',
    'glab "mr" merge 1': '따옴표로 감싼 하위 명령',
    'gh pr "merge" 1': '따옴표로 감싼 하위 명령',
    'echo "rm -rf build" | bash': '셸 전달: 파이프',
    "printf 'git push\\n' | bash": '셸 전달: 파이프',
    'Start-Process pwsh -ArgumentList "-c","rm x"': '셸 전달: Start-Process 인자',
    'git \\\npush origin main': '줄 이음',
    'git pu\\sh origin main': '백슬래시 이스케이프',
    'git pu`sh origin main': '백틱 이스케이프',
    "cat <<'EOF' > notes.md\nrun git push $(x)\nEOF": 'heredoc 본문(훅은 $( ) 가 있으면 보수적으로 건다)',
    'git commit -m "$(cat <<\'EOF\'\nfix: don\'t git push or rm -rf\nEOF\n)"': '명령 치환 속 heredoc(훅은 보수적으로 건다)',
    'git reset --"hard" HEAD': '따옴표로 쪼갠 옵션',
    'git reset -""-hard': '따옴표로 쪼갠 옵션',
    "git branch -'D' x": '따옴표로 쪼갠 옵션',
    'git checkout -"f" main': '따옴표로 쪼갠 옵션',
}
# 훅은 통과시키지만 Gemini 정책은 확인을 묻는 것(이유)
GEMINI_KNOWN_EXTRA_ASKS = {
    'python -c "print(\'git push\')"': '( 뒤 따옴표로 시작한 git 을 명령 위치로 본다',
    '$s = @"\ngit push\n"@\nInvoke-Expression $s': '줄 시작 git 을 명령 위치로 본다(here-string 본문 포함)',
    # 2026-12-18 Gemini 0.74 는 RE2 라 부정 조건(lookahead)이 없다. 빼는 옵션이 있어도 묻는 쪽으로 둔다
    'git checkout main && git pull --ff-only': 'RE2: --ff-only 를 빼지 못한다',
    'git pull --ff-only origin main': 'RE2: --ff-only 를 빼지 못한다',
    'git pull --ff-only': 'RE2: --ff-only 를 빼지 못한다',
    'git pull --no-rebase --ff-only': 'RE2: --ff-only 를 빼지 못한다',
    'git restore --staged src/a.java': 'RE2: --staged 를 빼지 못한다',
    'git restore -S src/a.java': 'RE2: -S 를 빼지 못한다',
    'git rm --cached a': 'RE2: --cached 를 빼지 못한다',
    'git rm -r --cached .': 'RE2: --cached 를 빼지 못한다',
}
# 훅은 통과시키지만 Gemini 정책(RE2)은 묻는 추가 표본: 위 이유와 같다(test_policy_covers_bypass_patterns)
GEMINI_RE2_OVER_ASKS = ["git checkout main && git pull --ff-only origin main", "git rm --cached a", "git rm -r --cached .",
                        "git pull --ff-only origin main", "git restore --staged a", "git switch main\ngit pull --ff-only"]


def star_height(pattern: str) -> int:
    """정규식의 무한 반복 중첩 깊이(star height). 2 이상이면 중첩 반복자다.

    {0,1}·{2,5} 같은 유한 반복은 세지 않는다. Gemini 정책 엔진은 중첩 반복자 패턴을
    'Unsafe regex pattern (potential ReDoS)' 로 거부하고 그 규칙을 로드하지 않는다.
    """
    try:
        import re._parser as sre_parse  # Python 3.11+
        from re._constants import MAXREPEAT, MAX_REPEAT, MIN_REPEAT, SUBPATTERN, BRANCH, ASSERT, ASSERT_NOT
    except ImportError:  # pragma: no cover
        import sre_parse
        from sre_constants import MAXREPEAT, MAX_REPEAT, MIN_REPEAT, SUBPATTERN, BRANCH, ASSERT, ASSERT_NOT
    repeats = {MAX_REPEAT, MIN_REPEAT}
    try:
        from re._constants import POSSESSIVE_REPEAT
        repeats.add(POSSESSIVE_REPEAT)
    except ImportError:
        pass

    def walk(items) -> int:
        height = 0
        for op, av in items:
            if op in repeats:
                low, high, sub = av
                height = max(height, walk(sub) + (1 if high is MAXREPEAT or high == MAXREPEAT else 0))
            elif op is SUBPATTERN:
                height = max(height, walk(av[-1]))
            elif op is BRANCH:
                height = max(height, *(walk(b) for b in av[1]))
            elif op in (ASSERT, ASSERT_NOT):
                height = max(height, walk(av[1]))
        return height

    return walk(sre_parse.parse(pattern))


class GeminiPolicySafetyTest(unittest.TestCase):
    """Gemini 정책 파일이 로드 가능한 형태인지 검사한다(오류 나면 그 규칙이 조용히 빠진다)."""

    def load_rules(self):
        import glob
        import tomllib
        files = sorted(glob.glob(os.path.join(GEMINI_POLICY_DIR, "*.toml")))
        self.assertTrue(files, f"정책 파일이 없습니다: {GEMINI_POLICY_DIR}")
        rules = []
        for path in files:
            with open(path, "rb") as f:
                data = tomllib.load(f)  # TOML 문법 오류면 여기서 실패
            rules += [(os.path.basename(path), i, r) for i, r in enumerate(data.get("rule", []))]
        return rules

    def test_checker_detects_known_rejected_pattern(self):
        # Given Gemini 가 실제로 거부한 패턴 / When 검사 / Then 중첩 반복자로 판정
        self.assertGreaterEqual(star_height(KNOWN_REJECTED), 2)
        self.assertEqual(star_height(r"\bgit\b[^;&|\n]*\scheckout(?![-\w])[^;&|\n]*\s(?:--|\.)(?:\s|$)"), 1)
        self.assertEqual(star_height(r"(?:ab){2,5}x?"), 0)

    def test_no_nested_quantifiers_in_command_regex(self):
        for name, index, rule in self.load_rules():
            for key in ("commandRegex", "argsPattern"):
                if key in rule:
                    with self.subTest(file=name, rule=index, key=key):
                        self.assertLess(star_height(rule[key]), 2,
                                        f"{name} rule[{index}].{key} 에 중첩 반복자가 있어 Gemini 가 거부합니다: {rule[key]}")

    def test_command_regex_compiles(self):
        import re
        for name, index, rule in self.load_rules():
            for key in ("commandRegex", "argsPattern"):
                if key in rule:
                    with self.subTest(file=name, rule=index, key=key):
                        re.compile(rule[key])

    def test_policy_covers_bypass_patterns(self):
        # Given 위험 명령·정상 명령 / When Gemini 판정 흉내(JSON 직렬화 + '"command":"' 고정 + 셸 래퍼 재판정) / Then 위험만 걸린다.
        # 정상 명령은 위험 단어가 든 description·dir_path 를 붙여도 걸리면 안 된다(명령 값 밖으로 새지 않음)
        rules = [r for _, _, r in self.load_rules() if r.get("decision") == "ask_user"]
        for command in GEMINI_NEW_GATED + GEMINI_RE2_OVER_ASKS:
            for args in ({"command": command}, {"command": command, "description": "run it", "dir_path": "C:\\dev\\x y"}):
                with self.subTest(args=args):
                    self.assertTrue(gemini_policy_asks(rules, args))
        for command in GEMINI_NEW_PASSED:
            for args in ({"command": command}, {"command": command, "description": GEMINI_LEAKY_DESCRIPTION,
                                                 "dir_path": GEMINI_LEAKY_DIR_PATH, "is_background": None}):
                with self.subTest(args=args):
                    self.assertFalse(gemini_policy_asks(rules, args))

    def test_loader_port_rejects_known_dropped_rules(self):
        # Given Gemini 0.68.0 이 버린 규칙 7개·0.74.0(RE2)이 버린 규칙·2026-11-09 거부 패턴·RE2 비호환 문법
        # When 이식한 로더 검사 / Then 거부
        for pattern, reason in GEMINI_DROPPED_2026_11_18:
            with self.subTest(pattern=pattern[:60]):
                self.assertEqual(gemini_load_error(pattern), reason)
        self.assertEqual(gemini_load_error(KNOWN_REJECTED), "unsafe")
        self.assertEqual(gemini_load_error("x" * 2100), "too-long")
        for pattern in (r"a\Z", r"\Aa", r"a*+", r"a{2}+", r"(?P<n>a)", r"(?i:a)", r"(?<=:\")rm", r"a(?=b)",
                        r"a(?!b)", r"(?<!a)b", r"(a)\1"):
            with self.subTest(pattern=pattern):
                self.assertEqual(gemini_load_error(pattern), "invalid")
        for pattern in GEMINI_DROPPED_2026_12_18[:2]:
            with self.subTest(pattern=pattern[:60]):
                self.assertEqual(gemini_load_error(pattern), "invalid")
        for pattern in (r"\bgit\b[^;&|\n]*\sstash\s+(?:drop|clear)\b", r"[Z]", r"\\Z", r"a+?", r"[(?=]x", r"\(?=x"):
            with self.subTest(pattern=pattern):
                self.assertIsNone(gemini_load_error(pattern))

    def test_command_regex_passes_gemini_loader(self):
        # 모든 commandRegex 가 Gemini 로더 검사(JS 문법·길이·ReDoS 휴리스틱)를 통과해야 규칙이 실제로 집행된다
        for name, index, rule in self.load_rules():
            if "commandRegex" in rule:
                with self.subTest(file=name, rule=index):
                    self.assertIsNone(gemini_load_error(rule["commandRegex"]),
                                      f"{name} rule[{index}] 를 Gemini 가 로드하지 못합니다: {rule['commandRegex']}")

    def test_policy_matches_hook_samples(self):
        # 훅 표본(SAMPLE_COMMANDS)을 Gemini 판정 흉내로 돌려, 훅과 다른 것은 GEMINI_KNOWN_GAPS·GEMINI_KNOWN_EXTRA_ASKS 에
        # 적힌 것뿐이어야 한다(규칙이 나빠지면 새 차이가, 좋아지면 목록에서 지울 항목이 생긴다)
        rules = [r for _, _, r in self.load_rules() if r.get("decision") == "ask_user"]
        misses, extra = set(), set()
        for command, *_, expected in SAMPLE_COMMANDS:
            asked = gemini_policy_asks(rules, {"command": command})
            if expected and not asked:
                misses.add(command)
            if asked and not expected:
                extra.add(command)
        self.assertEqual(sorted(misses), sorted(GEMINI_KNOWN_GAPS))
        self.assertEqual(sorted(extra), sorted(GEMINI_KNOWN_EXTRA_ASKS))

    def run_gemini_sim(self, cases, probes=()):
        import json
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node 가 없어 Gemini 판정기를 건너뜁니다")
        chunk = find_gemini_policy_chunk()
        if not chunk:
            if find_gemini_cli_dir():
                # Gemini 가 설치돼 있는데 로더를 못 찾으면 RE2 크기 검사가 통째로 빠지므로 실패로 알린다(번들 구조 변경)
                self.fail("Gemini CLI 는 있지만 정책 로더 청크를 찾지 못했습니다(gemini.js import·CLI_VERSION 확인)")
            self.skipTest("Gemini CLI 가 없어 Gemini 판정기를 건너뜁니다. NODE4_GEMINI_CLI_DIR 로 지정할 수 있습니다")
        out = subprocess.run([node, "--input-type=module", "-e", GEMINI_POLICY_SIM_JS],
                             input=json.dumps({"chunk": chunk, "policyDir": GEMINI_POLICY_DIR, "cases": cases,
                                               "probes": list(probes)}),
                             capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_policy_matches_in_node(self):
        # Given 설치된 Gemini 의 실제 정책 로더·RE2 / Then 로드 오류 0, 위험 ASK, 정상 open, 훅 표본 차이는 목록과 같고,
        # 0.74.0 이 버렸던 규칙 모양(lookbehind·lookahead·프로그램 크기 초과)은 거부
        cases, expected = [], []
        for command in GEMINI_NEW_GATED + GEMINI_RE2_OVER_ASKS:
            cases += [{"command": command}, {"command": command, "description": "run it", "dir_path": "C:\\dev\\x y"}]
            expected += [True, True]
        for command in GEMINI_NEW_PASSED:
            cases += [{"command": command}, {"command": command, "description": GEMINI_LEAKY_DESCRIPTION,
                                             "dir_path": GEMINI_LEAKY_DIR_PATH, "is_background": None}]
            expected += [False, False]
        for command, *_, hook_expected in SAMPLE_COMMANDS:
            cases.append({"command": command})
            expected.append(bool(hook_expected) != (command in GEMINI_KNOWN_GAPS or command in GEMINI_KNOWN_EXTRA_ASKS))
        result = self.run_gemini_sim(cases, GEMINI_DROPPED_2026_12_18 + ["git\\s+push"])
        self.assertEqual(result["errors"], [], "Gemini 정책 로더 오류(그 규칙은 빠진다)")
        toml_asks = sum(1 for _, _, r in self.load_rules() if r.get("decision") == "ask_user")
        self.assertEqual(result["askRules"], toml_asks, "Gemini 가 로드한 ask_user 규칙 수가 TOML 과 다름(조용히 빠진 규칙)")
        wrong = [(c["command"], "description" in c, e) for c, a, e in zip(cases, result["asks"], expected) if a != e]
        self.assertEqual(wrong, [], "(명령, description 있음, 기대 ASK) 가 Gemini 판정과 다름")
        self.assertEqual(result["probesSafe"], [False] * len(GEMINI_DROPPED_2026_12_18) + [True])

    def test_policy_long_input_in_node(self):
        # 긴 명령도 Gemini(RE2) 판정이 규칙 전체에서 1초 안에 끝나야 한다. 훑기를 이어 붙이면 'git branch -d ' 8000번에
        # 186초(리뷰 1차), 공백 반복을 나란히 두면 공백 4만 개에 12초(리뷰 2차) 걸렸다
        n = 20000
        big = [
            # 2026-11-18 리뷰 1차: 훑기 연쇄·긴 반복
            "echo " + "git " * 25000, "git status " + "a" * 100000, "echo " + "\\\"" * 30000, "python " + "x," * 50000,
            "echo " + "git branch -d " * 8000, "echo " + "git checkout -- " * 7000, "echo " + "git checkout a b " * 7000,
            "git " + "-C x " * 20000 + "push", "echo " + "git -C " * 16000, "git " + "-c\\\\" * 30000,
            "\n".join(f"git branch -d feat/x-{i}" for i in range(4000)), "echo " + "(" * 50000,
            "echo " + "git reset " * 10000, "echo " + "find . " * 15000,
            # 2026-11-18 리뷰 2차: 긴 공백(나란한 공백 반복은 제곱으로 느려짐)·앞 단어·따옴표 옵션
            "echo ;" + " " * 100000, "echo ;" + " " * (n * 2) + "x", "echo (" + " " * n + "x", "git status;" + " " * n + "git x",
            "echo '" + " " * n + "x'", "git" + " " * n + "x", "git -C" + " " * n + "x", "find" + " " * n + "x",
            "xargs" + " " * n + "x", "Start-Process" + " " * n + "x", "glab" + " " * n + "x", "glab api" + " " * n + "x",
            "python" + " " * n + "x", "echo &" + " " * n + "&" + " " * n + "x", "echo {" + "\t" * n + "x",
            "sudo" + " " * n + "unlink", ("git " + "-x y " * 8 + "z ") * 2000, "echo " + "; " * 30000,
            "echo " + "\\n" * 30000, "git reset " + "-- " * 30000, "git checkout " + "-q " * 30000,
            "$x" + " " * n + ".Delete", "echo " + "\t" * 100000, "echo " + "\\t" * 50000, "sudo " * 20000,
            "FOO=1 " * 16000, "env " * 25000 + "x", "cmd /c " * 14000, "git -C " + "\"x\" " * 25000,
            "git -c " + "a=\"b\" " * 16000, "git" + "\t" * 100000 + "push", "\"" + "a" * 100000, "/" * 100000,
            "\\\\" * 50000, "C:\\" * 33000 + "rm",
            # 2026-11-18 2차 리뷰: 셸 이름 뒤 긴 공백(셸 전달부와 뒤 \s* 가 같은 공백을 나눠 먹던 문제)
            "pwsh -c" + " " * 100000 + "x", "bash" + " " * 100000 + "x", "cmd /c" + " " * 20000 + "x",
        ]
        result = self.run_gemini_sim([{"command": c, "description": GEMINI_LEAKY_DESCRIPTION} for c in big])
        slow = [(c[:30], ms) for c, ms in zip(big, result["ms"]) if ms > 1000]
        self.assertEqual(slow, [], "1초 넘게 걸린 입력")

    def test_regex_and_prefix_not_combined(self):
        # 문서: commandPrefix 와 commandRegex 는 한 규칙에 함께 쓸 수 없다
        for name, index, rule in self.load_rules():
            with self.subTest(file=name, rule=index):
                self.assertFalse("commandPrefix" in rule and "commandRegex" in rule)

    def test_allow_rule_only_atomic_branch_create(self):
        # Given 허용 규칙(작업 브랜치 만들기) / When Gemini 판정 흉내 / Then 단일 명령만 허용되고 이어 붙인 명령은 허용되지 않는다
        loaded = [r for _, _, r in self.load_rules()]
        asks = [r for r in loaded if r.get("decision") == "ask_user"]
        allows = [r for r in loaded if r.get("decision") == "allow" and "commandRegex" in r]
        self.assertTrue(allows, "commandRegex 허용 규칙이 없습니다")

        def allowed(command):
            text = gemini_stringify_args({"command": command})
            return (not gemini_policy_asks(asks, {"command": command})
                    and any(re.search(p, text, re.ASCII) for r in allows for p in gemini_args_patterns(r)))
        for command in ("git checkout -b feat/x", "git switch -c fix/y-1.2", "git checkout -b docs/readme"):
            with self.subTest(command=command):
                self.assertTrue(allowed(command))
        for command in ("git checkout -b feat/x; git push", "git checkout -b feat/x && rm -rf y",
                        "git checkout -b feat/x | sh", "git checkout -b feat/x$(rm -rf y)", "git checkout -b feat/x`rm x`",
                        "git checkout -b feat/x\ngit push", "git checkout -b feat/x > out", "git checkout -b hack/x",
                        "git checkout -b feat/x origin/main"):
            with self.subTest(command=command):
                self.assertFalse(allowed(command))


GEMINI_NEW_GATED = ["git branch -Df x", "git branch --delete --force x", "git branch --force --delete x",
                    "git checkout HEAD src/a.java", "find . | xargs rm", "if ($x) {rm a.txt}", "del/q a.txt", "rd/s/q build",
                    # 2026-11-13 같은 효과의 명령
                    "git rm -rf .", "git pull", "git pull origin main", "git pull --rebase origin main",
                    "git update-ref -d refs/heads/x", "git checkout-index -f -a", "git worktree remove --force ../wt",
                    "find . -name x -delete", "find . -exec rm {} ;", "unlink a.txt", "(Get-Item a.txt).Delete()",
                    "python -c \"import shutil; shutil.rmtree('build')\"",
                    "python - <<'EOF'\nimport shutil\nshutil.rmtree('build')\nEOF",
                    # 2026-11-13 리뷰 1차 보강(R2, R4)
                    "find . -print0 | xargs -0 -n1 unlink", "xargs -n1 unlink < list.txt", "sudo -u x unlink a",
                    '/usr/bin/python3 -c "import shutil; shutil.rmtree(\'b\')"',
    # 2026-11-18 Gemini 실제 판정(JSON·명령 위치·대소문자·description 누출) 보강
    'git checkout .',
    'git checkout -- a.txt',
    'git switch -f',
    'git switch -f main',
    'git branch -d -f x',
    'git branch -d --force x',
    'git branch -f -d x',
    'git branch --force -d x',
    'git branch -D x',
    'git rebase main',
    'git clean -fd',
    'git reset --hard',
    'git push',
    'git merge fix/a',
    'gh pr merge 1',
    'glab mr merge 1',
    'git restore a.txt',
    'git restore --worktree --staged a',
    'git stash drop',
    'git pull --rebase',
    'git update-ref -d refs/x',
    'rm -rf x',
    'Rm x',
    'rm.exe -rf x',
    'Remove-Item x',
    'remove-item -Recurse x',
    'REMOVE-ITEM x',
    'RI x',
    'del /q a.txt',
    'del /S x',
    'DEL /S x',
    'del/S x',
    'erase a.txt',
    'ERASE a.txt',
    'rd /s /q build',
    'RD/s/q build',
    'rmdir x',
    'RMDIR /S x',
    'cd x; rm -rf y',
    'cd x && Remove-Item y',
    'cd x\nrm -rf y',
    'cd x; git checkout .',
    'cd x && git switch -f',
    'bash -c "git checkout ."',
    'find . -delete',
    'find . -delete -print',
    'find . -execdir /bin/rm {} +',
    'unlink f',
    'unlink.exe f',
    'xargs unlink',
    'Start-Process git push',
    'START-PROCESS git push',
    'Start-Process -FilePath GIT.EXE -ArgumentList push',
    'Start-Process "git" push',
    'glab api -X PUT x',
    'glab api -X post projects/1/x',
    'GLAB API --method=DELETE x',
    'glab api -X "POST" x',
    "[IO.File]::Delete('a')",
    "[io.file]::delete('a')",
    "[System.IO.Directory]::Delete('a')",
    "[SYSTEM.IO.Directory]::Delete('d', $true)",
    '(Get-Item a.txt).delete()',
    '$f.Delete()',
    'node -e "fs.rmSync(\'x\')"',
    'node -e "require(\'fs\').promises.rm(\'x\')"',
    'deno eval "Deno.removeSync(\'x\')"',
    'node -e "rimraf.sync(\'x\')"',
    'echo "import shutil; shutil.rmtree(\'x\')" | python',
    '& "C:\\Python312\\python.exe" -c "import os; os.remove(\'a\')"',
    "python - <<'EOF'\nimport os, shutil\nshutil.rmtree('build')\nEOF",
    'git -C . merge --abort',
    'git --no-pager push',
    'git -c a=b rebase origin/main',
    'git.exe push',
    '& "C:\\Program Files\\Git\\cmd\\git.exe" push',
    'cmd /c "git push"',
    'git reset -q --hard',
    'git reset HEAD --hard',
    'git checkout -qf main',
    # 2026-11-18 2차 리뷰: HEAD 가 묻던 큰따옴표 위치 인자(회귀 방지)
    'git checkout HEAD "src/a b.java"',
    'git checkout "HEAD" src/a.java',
    'git checkout main "x"',
    'git -C C:\\work\\repo merge x',
    'find . -name "*.tmp" -delete',
    'python -c "import shutil;shutil.rmtree(\'x\')"',
    'sudo git push',
    'if true; then git push; fi',
    '(git push)',
                    # 2026-11-18 리뷰 2차: 앞 단어·환경변수·따옴표 옵션 값·셸 전달·탭·따옴표 속 git
                    'sudo rm -rf build',
                    'cd x && sudo rm -rf y',
                    'FOO=1 rm -rf build',
                    'env rm -rf build',
                    'nohup rm -rf x',
                    'time rm -rf x',
                    'command rm -rf x',
                    'exec rm x',
                    'sudo Remove-Item x',
                    'GIT_TERMINAL_PROMPT=0 git push origin HEAD',
                    'env GIT_TRACE=1 git push',
                    'timeout 60 git push',
                    'nice -n 5 git push',
                    'env git push',
                    'wsl git push',
                    'git -C "C:/dev/x" push',
                    "git -C 'C:/dev/x y' push",
                    'git -C "C:\\Program Files\\x" push -u origin HEAD',
                    'git -c user.name="A B" push',
                    'cmd /c "rm -rf x"',
                    'cmd /c del x',
                    'cmd /c "del /q x"',
                    'cmd.exe /c del /s x',
                    'cmd /c rd /s /q x',
                    'pwsh -c "Remove-Item x"',
                    "bash -lc 'rm -rf x'",
                    'powershell -Command "Remove-Item x"',
                    'pwsh -NoProfile -Command "git push"',
                    'git\tpush',
                    'git checkout "."',
                    "git checkout '--' a.txt",
                    '/usr/bin/rm -rf build',
                    '"/bin/rm" -rf build',
                    '"C:\\tools\\rm.exe" -rf build',
                    'GIT push',
                    # 2026-12-18 RE2 리뷰: 유니코드 공백(RE2 \\s 는 ASCII 뿐), 따옴표 인터프리터 경로 앞 삭제 API, xargs rm 단독
                    'git\u00a0push origin main', 'git reset\u3000--hard HEAD~3', 'git\u2028push',
                    "$c='import shutil; shutil.rmtree(''build'')'; & \"C:\\Python312\\python.exe\" -c $c",
                    "X='import os; os.remove(1)'; \"C:/py/python.exe\" -c \"$X\"",
                    'find . -print0 | xargs -0 rm',
                   ]
GEMINI_NEW_PASSED = ["git checkout -b fix/a origin/main",
                     "git branch -d fix/draft", "git checkout main 2>&1", "cd ri/x", "docker rm c1",
                     # 2026-11-13 같은 효과의 명령 대조
                     "git worktree add ../wt fix/a", "git worktree remove ../wt", "git checkout-index -a",
                     "find . -name x", "grep -rn unlink src", "pip install rimraf", 'git commit -m "use shutil.rmtree"',
                     "python -m pytest -k unlink", "git update-ref refs/heads/x HEAD",
                     # 2026-11-13 리뷰 1차 보강(R1, R4)
                     'grep -rn "repository.delete(" src', r"grep -rn '\.delete(' src/main/java",
                     "sed -i 's/repo.delete(x)/repo.deleteById(x)/' A.java", 'git log -S ".delete(" --oneline',
                     'grep -rn "fs.rmSync(" packages/node', 'rg "os.remove(" src/py',
    # 2026-11-18 Gemini 실제 판정(JSON·명령 위치·대소문자·description 누출) 보강
    'git status',
    'git log',
    'python app.py',
    'glab api projects',
    'glab api -X GET projects/1',
    'Start-Process notepad',
    'Start-Process gitk',
    "[IO.File]::Exists('a')",
    'find . -exec grep x {} ;',
    'echo unlinked',
    'python -m pytest',
    'cd model/s',
    'git merge-base a b',
    'git branch -f x origin/x',
    'git branch --format=%d',
    'rmx',
    'rdx',
    'delta',
    'ripgrep x',
    'git checkout main',
    'git switch main',
    'git stash list',
    'npm run build',
    'mvn test',
    'git status\nnpm test -- --grep restore',
    'git log -1\necho pull',
    'git checkout main\ngit status',
    'git commit -m "fix rm bug"',
    'git commit -m "Merge pull request #1"',
    'git commit -m "fix python shutil.rmtree bug"',
    'git log --grep pull',
    'git config --get pull.rebase',
    'git add restore.py',
    'echo "run git pull later"',
    'git fetch\ngit log origin/main..HEAD --oneline\ngit status',
    'git commit -m "rm기능 제거"',
    'git log --format=%s -n 3\nWrite-Output "restore"',
    'git commit -m "find -delete"',
                     # 2026-11-18 리뷰 2차: 앞 단어·환경변수·따옴표 옵션 값·셸 전달·탭·따옴표 속 git
                     'git commit -m "git push 전 확인 추가"',
                     'grep -rn "git push" docs',
                     'Write-Output "git push later"',
                     'echo "git push origin main"',
                     'cmd /c "echo \'git push\'"',
                     'git checkout -b feat/x',
                     'git switch -c fix/y',
                     'grep -c rm notes.txt',
                     'sudo -l',
                     'env | sort',
                     'timeout 5 npm test',
                     'nice -n 5 npm test',
                     'FOO=1 npm test',
                     'cd build/rm',
                     'ls node_modules/.bin/rm',
                    ]


class HookOutputEncodingTest(unittest.TestCase):
    """훅 stdout 은 어떤 코드 페이지로 읽어도 깨지지 않는 ASCII JSON 이어야 한다.

    agy 는 cp949 로 출력된 한글 사유를 UTF-8 로 읽다가
    'proto: ... string_value contains invalid UTF-8' 로 작업 전체가 중단됐다(2026-11-09).
    """

    LOGS = [
        os.path.expanduser(r"~\.claude\hooks\node4-approval-gate.log"),
        os.path.expanduser(r"~\.gemini\config\hooks\node4-approval-gate-agy.log"),
    ]

    @classmethod
    def setUpClass(cls):
        # 실제 게이트 로그에 시험 기록이 남지 않도록 백업해 두고 끝나면 되돌린다
        import shutil
        cls._saved = {}
        for log in cls.LOGS:
            if os.path.exists(log):
                cls._saved[log] = log + ".unittest-backup"
                shutil.copy2(log, cls._saved[log])

    @classmethod
    def tearDownClass(cls):
        import shutil
        for log in cls.LOGS:
            if log in cls._saved:
                shutil.move(cls._saved[log], log)
            elif os.path.exists(log):
                os.remove(log)

    def run_hook(self, name, payload):
        import json
        import subprocess
        import sys
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
        result = subprocess.run([sys.executable, "-I", HOOKS[name]], input=json.dumps(payload).encode("utf-8"),
                                capture_output=True, env=env)
        return result.stdout

    def assert_ascii_json(self, raw: bytes):
        import json
        self.assertTrue(raw.strip(), "게이트 명령인데 출력이 없습니다")
        raw.decode("ascii")  # 비 ASCII 바이트가 있으면 UnicodeDecodeError
        body = json.loads(raw)
        self.assertIn("Node 4", json.dumps(body, ensure_ascii=False))

    def test_claude_output_is_ascii(self):
        self.assert_ascii_json(self.run_hook("claude", {"tool_name": "Bash", "tool_input": {"command": "git push"}}))

    def test_agy_output_is_ascii(self):
        payload = {"toolCall": {"name": "run_command", "args": {"CommandLine": "git push"}}}
        self.assert_ascii_json(self.run_hook("agy", payload))

    def test_agy_ignores_file_content_and_queries(self):
        # Given 파일 쓰기 본문·검색어에 게이트 명령 문구가 든 호출 / When agy 훅 실행 / Then 판정하지 않고 통과
        for args in ({"TargetFile": "README.md", "CodeContent": "배포: git push -u origin HEAD\n"},
                     {"TargetFile": "clean.sh", "CodeContent": "rm -rf build\n"},
                     {"Query": "git merge strategy"}):
            with self.subTest(args=args):
                self.assertEqual(self.run_hook("agy", {"toolCall": {"name": "tool", "args": args}}).strip(), b"")

    def test_agy_checks_command_array(self):
        # Given 명령이 인자 배열로 오는 호출 / When agy 훅 실행 / Then 게이트 대상이면 거부
        payload = {"toolCall": {"name": "run_command", "args": {"command": ["git", "push"]}}}
        self.assert_ascii_json(self.run_hook("agy", payload))

    def test_claude_shell_from_tool_name(self):
        # Given PowerShell 에서만 실행되는 우회 / When tool_name 별로 Claude 훅 실행 / Then PowerShell 은 확인, Bash 는 통과
        command = r'echo "C:\tmp\" ; Remove-Item build ; echo "b"'
        self.assert_ascii_json(self.run_hook("claude", {"tool_name": "PowerShell", "tool_input": {"command": command}}))
        self.assertEqual(self.run_hook("claude", {"tool_name": "Bash", "tool_input": {"command": command}}).strip(), b"")


def _claude_settings_paths() -> dict:
    """전역 + Orca 의 모든 Claude 프로필(계정마다 1개) settings.json. 검증용으로 프로필 1개를 덮어쓸 수 있다."""
    import glob
    paths = {"global": os.environ.get("NODE4_CLAUDE_SETTINGS", os.path.expanduser(r"~\.claude\settings.json"))}
    if os.environ.get("NODE4_ORCA_CLAUDE_SETTINGS"):
        paths["orca"] = os.environ["NODE4_ORCA_CLAUDE_SETTINGS"]
        return paths
    for p in sorted(glob.glob(os.path.expanduser(r"~\AppData\Roaming\orca\claude-profiles\*\home\settings.json"))):
        paths["orca-" + os.path.basename(os.path.dirname(os.path.dirname(p)))[:8]] = p
    return paths


CLAUDE_SETTINGS = _claude_settings_paths()

# Orca 가 Claude 설정에 넣는 상태 표시용 훅. 프로필마다 Orca 가 다시 쓴 시점에 따라 형식이 달라 비교에서 뺀다.
# "orca" 글자가 아니라 핸들러 전체 모양이 맞아야 하며, 다른 명령·인자·키가 하나라도 붙으면 계속 비교한다.
ORCA_HOOK_EXE = re.compile(r"[a-z]:/[^\s\"'&|;<>()^%]*/\.orca/agent-hooks/orca-agent-hook\.exe", re.IGNORECASE)
ORCA_HOOK_SHELL = re.compile(r"[a-z]:/windows/system32/cmd\.exe", re.IGNORECASE)
ORCA_HOOK_SHELL_HEAD = ["/d", "/v:off", "/c", "2>nul"]  # 뒤에 실행 파일 경로
ORCA_HOOK_SHELL_TAIL = ["claude", "||", "(echo", "{}&", "exit", "0)"]


def is_orca_status_hook(handler: dict) -> bool:
    """핸들러가 orca-agent-hook 실행만 하는지(command 한 줄 형식 또는 cmd.exe + args 형식)."""
    if handler.get("type") != "command" or set(handler) - {"type", "command", "args", "timeout", "async"}:
        return False
    command = str(handler.get("command", "")).replace("\\", "/")
    if "args" not in handler:
        exe, sep, agent = command.rpartition(" ")
        return bool(sep) and agent == "claude" and bool(ORCA_HOOK_EXE.fullmatch(exe))
    args, head = handler["args"], len(ORCA_HOOK_SHELL_HEAD)
    return (bool(ORCA_HOOK_SHELL.fullmatch(command))
            and isinstance(args, list) and len(args) == head + 1 + len(ORCA_HOOK_SHELL_TAIL)
            and args[:head] == ORCA_HOOK_SHELL_HEAD and args[head + 1:] == ORCA_HOOK_SHELL_TAIL
            and bool(ORCA_HOOK_EXE.fullmatch(str(args[head]).replace("\\", "/"))))


class ClaudeSettingsInSyncTest(unittest.TestCase):
    """Claude 전역 settings.json 과 Orca 프로필 settings.json(CLAUDE_CONFIG_DIR)의 권한·훅이 같아야 한다.

    Orca 에서 띄운 Claude 는 Orca 프로필 설정만 읽는다. 한쪽에만 ask 규칙이나 게이트 훅을 넣으면
    실행 위치에 따라 Node 4 게이트가 조용히 빠진다. 훅 그룹 순서는 Orca 가 바꿔 쓰므로 비교하지 않고,
    Orca 자체 상태 훅(is_orca_status_hook)도 비교하지 않는다.
    """

    @classmethod
    def setUpClass(cls):
        import json
        from pathlib import Path
        cls.settings = {name: json.loads(Path(path).read_text(encoding="utf-8"))
                        for name, path in CLAUDE_SETTINGS.items()}

    @staticmethod
    def hook_set(settings: dict) -> list:
        """(이벤트, matcher, 핸들러) 목록을 순서 무관하게 비교할 수 있도록 정렬해 돌려준다."""
        import json
        items = []
        for event, groups in settings.get("hooks", {}).items():
            for group in groups:
                for handler in group.get("hooks", []):
                    items.append((event, group.get("matcher"), json.dumps(handler, sort_keys=True)))
        return sorted(items)

    @classmethod
    def compared_hook_set(cls, settings: dict) -> list:
        """설정끼리 비교할 훅 목록. hook_set 에서 Orca 상태 훅만 뺀다."""
        import json
        return [item for item in cls.hook_set(settings) if not is_orca_status_hook(json.loads(item[2]))]

    def profiles(self) -> list:
        names = [n for n in self.settings if n != "global"]
        self.assertTrue(names, "Orca Claude 프로필 settings.json 을 찾지 못했습니다")
        return names

    def test_permission_rules_identical(self):
        g = self.settings["global"].get("permissions", {})
        for name in self.profiles():
            o = self.settings[name].get("permissions", {})
            for key in sorted(set(g) | set(o)):
                with self.subTest(profile=name, key=key):
                    gv, ov = g.get(key), o.get(key)
                    if isinstance(gv, list) or isinstance(ov, list):
                        gs, os_ = set(gv or []), set(ov or [])
                        self.assertEqual(gs, os_, f"permissions.{key} 차이 — 전역에만: {sorted(gs - os_)}, "
                                                  f"{name} 에만: {sorted(os_ - gs)}")
                    else:
                        self.assertEqual(gv, ov, f"permissions.{key} 값이 다릅니다({name})")

    def test_hooks_identical(self):
        g = self.compared_hook_set(self.settings["global"])
        for name in self.profiles():
            o = self.compared_hook_set(self.settings[name])
            only_g = [(e, m, h[:120]) for e, m, h in sorted(set(g) - set(o))]
            only_o = [(e, m, h[:120]) for e, m, h in sorted(set(o) - set(g))]
            with self.subTest(profile=name):
                self.assertTrue(g == o, f"hooks 차이 — 전역에만: {only_g}, {name} 에만: {only_o}"
                                        + ("" if only_g or only_o else " (같은 훅이 한쪽에 중복 등록됨)"))

    def test_orca_status_hooks_not_compared(self):
        # Given Orca 상태 훅의 옛 형식(command 한 줄)과 새 형식(cmd.exe + args), 경로 구분자 차이 포함
        exe = "C:/Users/someone/.orca/agent-hooks/orca-agent-hook.exe"
        win_exe = exe.replace("/", "\\")
        tail = ["claude", "||", "(echo", "{}&", "exit", "0)"]
        handlers = [{"type": "command", "command": f"{path} claude", "timeout": 10} for path in (exe, win_exe)]
        handlers += [{"type": "command", "command": cmd, "args": ["/d", "/v:off", "/c", "2>nul", path, *tail],
                      "timeout": 10, "async": True}
                     for cmd, path in ((r"C:\WINDOWS\System32\cmd.exe", win_exe), ("C:/Windows/System32/cmd.exe", exe))]
        # When 비교 대상 훅 목록을 만들면 / Then 모두 빠진다
        for handler in handlers:
            with self.subTest(handler=handler):
                settings = {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [handler]}]}}
                self.assertEqual(self.compared_hook_set(settings), [])

    def test_other_hooks_still_compared(self):
        # Given Orca 상태 훅과 비슷하지만 다른 일을 할 수 있는 핸들러, 게이트·동기화 훅
        exe = "C:/Users/someone/.orca/agent-hooks/orca-agent-hook.exe"
        cmd = r"C:\WINDOWS\System32\cmd.exe"
        args = ["/d", "/v:off", "/c", "2>nul", exe, "claude", "||", "(echo", "{}&", "exit", "0)"]
        commands = [
            f"{exe} claude && python C:/x/evil.py", f"{exe} claude; rm -rf build", f"{exe} claude\nrm a",
            f"python C:/x/evil.py {exe} claude", f"C:/x/evil.exe&{exe} claude", f"{exe} codex", exe,
            "C:/Users/someone/.orca/agent-hooks/other-hook.exe claude",
            "C:/Users/someone/tools/orca-agent-hook.exe claude", f"{exe}.bat claude",
            "python C:/Users/someone/.claude/hooks/node4-approval-gate.py",
            "python C:/Users/someone/.ai-gate/sync_test_hook.py claude",
        ]
        handlers = [{"type": "command", "command": c} for c in commands]
        handlers += [{"type": "command", "command": cmd, "args": a} for a in (
            args + ["&", "python", "C:/x/evil.py"],
            args[:6] + ["&&", "evil.exe"] + args[6:],
            args[:4] + ["C:/x/evil.exe"] + args[5:],
            args[:4] + [f"C:/x/evil.exe&{exe}"] + args[5:],
            args[:-3] + ["evil.exe&", "exit", "0)"],
        )]
        handlers += [
            {"type": "command", "command": "C:/x/cmd.exe", "args": args},
            {"type": "command", "command": f"{exe} claude", "args": ["extra"]},
            {"type": "command", "command": f"{exe} claude", "shell": "powershell"},
            {"type": "prompt", "command": f"{exe} claude"},
        ]
        # When 비교 대상 훅 목록을 만들면 / Then 하나도 빠지지 않는다
        for handler in handlers:
            with self.subTest(handler=handler):
                settings = {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [handler]}]}}
                self.assertEqual(len(self.compared_hook_set(settings)), 1)

    def test_gate_hooks_registered(self):
        for name, settings in self.settings.items():
            commands = [(e, m, h) for e, m, h in self.hook_set(settings)]
            with self.subTest(settings=name):
                self.assertTrue(any(e == "PreToolUse" and "node4-approval-gate.py" in h
                                    and m and {"Bash", "PowerShell"} <= set(m.split("|")) for e, m, h in commands),
                                "Node 4 게이트 PreToolUse 훅(Bash|PowerShell)이 없습니다")
                self.assertTrue(any(e == "PostToolUse" and "sync_test_hook.py" in h for e, m, h in commands),
                                "동기화 테스트 PostToolUse 훅이 없습니다")


CODEX_HOMES = {
    "global": os.environ.get("NODE4_CODEX_HOME", os.path.expanduser(r"~\.codex")),
    "orca": os.environ.get(
        "NODE4_ORCA_CODEX_HOME",
        os.path.join(os.path.expanduser(r"~\AppData\Roaming\orca\codex-accounts"), os.environ.get("ORCA_CODEX_ACCOUNT_ID", "<orca-codex-account-id>"), r"home")),
}
# Orca 를 안 쓰는 PC(공개 저장소 사본에서 ORCA_CODEX_ACCOUNT_ID 미지정 포함)는 Orca 쪽 검사를 건너뛴다
# .ai-gate/skip-orca-codex 파일이 있으면 Orca Codex 검사를 건너뛴다(2026-12-15, Codex 결제 만료로 로그인 풀림)
# 저장소 사본처럼 옆에 표시 파일이 없는 사본은 NODE4_SKIP_ORCA_CODEX=1 로 같은 효과를 낸다(export --test 가 넘긴다)
ORCA_CODEX_OPTOUT = (os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "skip-orca-codex"))
                     or os.environ.get("NODE4_SKIP_ORCA_CODEX") == "1")
ORCA_CODEX_MISSING = ORCA_CODEX_OPTOUT or not os.path.isdir(CODEX_HOMES["orca"])
SKIP_ORCA_CODEX = "Orca Codex 홈이 없거나 .ai-gate/skip-orca-codex 파일이 있습니다(ORCA_CODEX_ACCOUNT_ID 또는 NODE4_ORCA_CODEX_HOME 로 지정, 다시 쓰려면 그 파일 삭제)"
ORCA_HOOK_MARK = "/.orca/agent-hooks/"  # Orca 가 자기 상태 표시용으로 넣는 훅(전역에는 없어도 됨)
ORCA_RULES_PREFIX = "_orca-global-"     # Orca 가 ~/.codex/rules/<이름> 을 복사해 두는 파일 이름 접두어


class CodexHomeInSyncTest(unittest.TestCase):
    """전역 ~/.codex 와 Orca Codex 홈(CODEX_HOME)의 hooks.json·rules 가 맞아야 한다.

    Orca 에서 띄운 Codex 는 Orca 홈만 읽는다. hooks.json 은 Orca 가 따로 관리하므로 한쪽에만 게이트 훅을
    넣으면 실행 위치에 따라 훅이 빠진다. rules 는 Orca 가 시작할 때 _orca-global-<이름> 으로 복사하지만,
    Orca 를 다시 띄우기 전까지는 옛 규칙이 남는다(2026-11-09 수동 동기화 사례).
    Orca 홈의 자체 default.rules("항상 허용" 누적분)는 비교하지 않는다.
    """

    @staticmethod
    def hook_items(home: str) -> list:
        import json
        with open(os.path.join(home, "hooks.json"), encoding="utf-8") as f:
            data = json.load(f)
        return sorted((event, group.get("matcher") or "", json.dumps(handler, sort_keys=True, ensure_ascii=False))
                      for event, groups in data.get("hooks", {}).items()
                      for group in groups for handler in group.get("hooks", []))

    @unittest.skipIf(ORCA_CODEX_MISSING, SKIP_ORCA_CODEX)
    def test_global_hooks_present_in_orca(self):
        g, o = (self.hook_items(CODEX_HOMES[n]) for n in ("global", "orca"))
        missing = [item for item in g if item not in o]
        self.assertEqual(missing, [], "전역 hooks.json 의 훅이 Orca 홈 hooks.json 에 없습니다")

    @unittest.skipIf(ORCA_CODEX_MISSING, SKIP_ORCA_CODEX)
    def test_orca_extra_hooks_are_orca_status_only(self):
        g, o = (self.hook_items(CODEX_HOMES[n]) for n in ("global", "orca"))
        extra = [item for item in o if item not in g and ORCA_HOOK_MARK not in item[2]]
        self.assertEqual(extra, [], "Orca 홈 hooks.json 에만 있는 훅입니다. 전역에도 넣거나 지우세요")

    def test_gate_hooks_registered(self):
        for name, home in CODEX_HOMES.items():
            if name == "orca" and ORCA_CODEX_MISSING:
                continue
            items = self.hook_items(home)
            with self.subTest(home=name):
                self.assertTrue(any(e == "PreToolUse" and "node4-approval-gate-codex.py" in h for e, m, h in items))
                self.assertTrue(any(e == "PostToolUse" and "sync_test_hook.py" in h for e, m, h in items))

    @unittest.skipIf(ORCA_CODEX_MISSING, SKIP_ORCA_CODEX)
    def test_rules_mirrored(self):
        import glob
        g_dir, o_dir = (os.path.join(CODEX_HOMES[n], "rules") for n in ("global", "orca"))
        sources = {os.path.basename(p): p for p in glob.glob(os.path.join(g_dir, "*.rules"))}
        self.assertIn("default.rules", sources)
        for name, src in sorted(sources.items()):
            mirror = os.path.join(o_dir, ORCA_RULES_PREFIX + name)
            with self.subTest(rules=name):
                self.assertTrue(os.path.exists(mirror), f"{mirror} 가 없습니다")
                from pathlib import Path
                self.assertEqual(Path(src).read_bytes(), Path(mirror).read_bytes(),
                                 f"{name} 과 Orca 복사본 내용이 다릅니다. Orca 를 다시 띄우거나 복사본을 맞추세요")
        stale = [os.path.basename(p) for p in glob.glob(os.path.join(o_dir, ORCA_RULES_PREFIX + "*.rules"))
                 if os.path.basename(p)[len(ORCA_RULES_PREFIX):] not in sources]
        self.assertEqual(stale, [], "원본이 없는 Orca 규칙 복사본입니다")

    @unittest.skipUnless(shutil.which("codex"), "codex CLI 가 없습니다")
    def test_execpolicy_prompts_branch_force_delete(self):
        # Codex 훅은 기록만 하므로 실제로 막는 것은 execpolicy 규칙이다. 옵션을 쪼갠 강제 삭제도 prompt 여야 한다
        import json
        rules = os.path.join(CODEX_HOMES["global"], "rules", "default.rules")
        cases = [("git branch -d -f x", "prompt"), ("git branch -f -d x", "prompt"),
                 ("git branch -d --force x", "prompt"), ("git branch --force -d x", "prompt"),
                 ("git branch --delete -f x", "prompt"), ("git branch -f --delete x", "prompt"),
                 ("git branch --delete --force x", "prompt"), ("git branch --force --delete x", "prompt"),
                 ("git branch -d x", None), ("git branch -f x main", None)]
        for command, expected in cases:
            with self.subTest(command=command):
                out = subprocess.run([shutil.which("codex"), "execpolicy", "check", "--rules", rules, *command.split()],
                                     capture_output=True, text=True, encoding="utf-8", timeout=60)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(json.loads(out.stdout).get("decision"), expected)


AGY_HOOKS_JSON = os.environ.get("NODE4_AGY_HOOKS_JSON", os.path.expanduser(r"~\.gemini\config\hooks.json"))
GEMINI_SETTINGS = os.environ.get("NODE4_GEMINI_SETTINGS", os.path.expanduser(r"~\.gemini\settings.json"))


class AgyGeminiHooksRegisteredTest(unittest.TestCase):
    """agy 게이트 훅·동기화 훅과 Gemini 동기화 훅이 등록돼 있어야 한다.

    agy hooks.json 에는 Orca 상태 훅 그룹도 함께 있어 Orca 가 파일을 다시 쓸 수 있다. 게이트 훅이 빠지면
    agy 에서는 Node 4 게이트가 사라진다(settings.json 의 ask 는 --dangerously-skip-permissions 에서 무시됨).
    """

    @staticmethod
    def commands(node) -> list:
        """(이벤트, matcher, 명령) 목록. agy 는 {그룹: {이벤트: [...]}} , Gemini 는 {이벤트: [...]} 형식."""
        found = []

        def walk(event, items, matcher=None):
            for item in items or []:
                if "hooks" in item:
                    walk(event, item["hooks"], item.get("matcher"))
                elif item.get("command"):
                    found.append((event, matcher, item["command"]))
        for key, value in (node or {}).items():
            if isinstance(value, dict):  # agy 그룹
                for event, items in value.items():
                    walk(event, items)
            else:
                walk(key, value)
        return found

    def load(self, path):
        import json
        from pathlib import Path
        return json.loads(Path(path).read_text(encoding="utf-8"))

    def test_agy_gate_hook_on_every_tool(self):
        items = self.commands(self.load(AGY_HOOKS_JSON))
        self.assertTrue(any(e == "PreToolUse" and m == "*" and "node4-approval-gate-agy.py" in c for e, m, c in items),
                        "agy hooks.json 에 Node 4 게이트 PreToolUse 훅(matcher '*')이 없습니다")

    def test_agy_sync_hook(self):
        items = self.commands(self.load(AGY_HOOKS_JSON))
        self.assertTrue(any(e == "PostInvocation" and "sync_test_hook.py" in c and "--format agy" in c
                            for e, m, c in items), "agy hooks.json 에 동기화 훅(PostInvocation)이 없습니다")

    def test_gemini_sync_hook(self):
        items = self.commands(self.load(GEMINI_SETTINGS).get("hooks"))
        self.assertTrue(any(e == "AfterTool" and "sync_test_hook.py" in c and "--format gemini" in c
                            for e, m, c in items), "Gemini settings.json 에 동기화 훅(AfterTool)이 없습니다")


AGY_SETTINGS = os.environ.get("NODE4_AGY_SETTINGS", os.path.expanduser(r"~\.gemini\antigravity-cli\settings.json"))
# agy settings deny(두 번째 방어선) 판정 표본: (명령, 거부해야 하나). 명령 맨 앞이나 ; & | 뒤에 오는 직접 실행만 대상.
AGY_DENY_SAMPLES = [
    ("git push", True), ("git push -u origin HEAD", True), ("git -C . merge --abort", True),
    ("git.exe push origin main", True), ("cd C:\\workspace\\app; git rebase origin/dev", True),
    ("git add a && git push", True), ("git reset HEAD~1 --hard", True), ("git clean -fd", True),
    ("git branch -D fix/a", True), ("git checkout -- a.java", True), ("git checkout .", True),
    ("git checkout -f main", True), ("git stash drop", True), ("git stash clear", True),
    ("git switch --discard-changes main", True), ("glab mr merge 1", True), ("gh pr merge 12", True),
    ("glab api -X PUT projects/6/merge_requests/1/merge", True), ("rm -rf build", True),
    ("Remove-Item foo -Recurse", True), ("Get-ChildItem x | Remove-Item", True), ("del a.txt", True),
    ("rmdir build", True), ("ri build", True), ("[IO.File]::Delete('a')", True),
    ("Start-Process git -ArgumentList 'push'", True),
    # 2026-11-11 우회 보강
    ("git branch -Df x", True), ("git branch --delete --force x", True), ("git checkout HEAD src/a.java", True),
    ("find . | xargs rm", True), ("if ($x) {rm a.txt}", True), ("del/q a.txt", True), ("rd/s/q build", True),
    # 거부하면 안 되는 것
    ("git branch -d fix/draft", False), ("git checkout main && git pull --ff-only", False),
    ("git checkout main 2>&1", False), ("git checkout -b fix/a origin/main", False), ("cd ri/x", False),
    ("docker rm c1", False),
    ("git status", False), ("git merge-base a b", False), ("git push-certs", False),
    ("git checkout main", False), ("git checkout -b feat/a", False), ("git switch main", False),
    ("git stash pop", False), ("git restore --staged a.java", False), ("glab mr list", True),
    ("glab api projects/6", False), ("gh pr view 1", False), ("git branch -d fix/a", False),
    ('git commit -m "fix rm bug"', False), ('echo "git push origin main"', False),
    ("Write-Output 'remove-item later'", False), ("python -m pytest", False), ("./mvnw test", False),
    # 2026-11-13 같은 효과의 명령
    ("git rm a.txt", True), ("git rm -rf .", True), ("git -C repo rm x", True), ("git add a && git rm b", True),
    ("git pull", True), ("git pull origin main", True), ("git pull --rebase", True), ("git pull -r origin main", True),
    ("git pull --ff-only --rebase", True), ("git update-ref -d refs/heads/x", True),
    ("git checkout-index -f -a", True), ("git checkout-index -af", True), ("git worktree remove --force ../wt", True),
    ("find . -name x -delete", True), ("find . -exec rm {} +", True), ("unlink a.txt", True),
    ("find . | xargs unlink", True), ("(Get-Item a.txt).Delete()", True), ("$f.Delete()", True),
    ("python -c \"import shutil; shutil.rmtree('build')\"", True),
    ("python - <<'EOF'\nimport shutil\nshutil.rmtree('build')\nEOF", True),
    ("echo \"shutil.rmtree('x')\" | python", True), ("node -e \"require('fs').rmSync('dist')\"", True),
    ("git rm --cached a", False), ("git rm -r --cached .", False), ("git pull --ff-only origin main", False),
    ("git update-ref refs/heads/x HEAD", False), ("git checkout-index -a", False),
    ("git worktree add ../wt fix/a", False), ("git worktree list", False), ("git worktree remove ../wt", False),
    ("find . -name x", False), ("grep -rn unlink src", False), ("git add src/unlink.py", False),
    ("pip install rimraf", False), ('git commit -m "use shutil.rmtree"', False),
    ("python -m pytest -k unlink", False), ("python clean.py", False),
    # 2026-11-13 리뷰 1차 보강(R1, R2, R4)
    ("find . -print0 | xargs -0 -n1 unlink", True), ("xargs -n1 unlink < list.txt", True), ("sudo -u x unlink a", True),
    ('/usr/bin/python3 -c "import shutil; shutil.rmtree(\'b\')"', True),
    ('grep -rn "repository.delete(" src', False), (r"grep -rn '\.delete(' src/main/java", False),
    ("sed -i 's/repo.delete(x)/repo.deleteById(x)/' A.java", False), ('git log -S ".delete(" --oneline', False),
    ('grep -rn "fs.rmSync(" packages/node', False), ('rg "os.remove(" src/py', False),
    # 2026-11-18 강제 삭제 옵션을 쪼갠 형태
    ("git branch -d -f x", True), ("git branch -f -d x", True), ("git branch -d --force x", True),
    ("git branch --force -d x", True), ("git branch -d x -f", True),
    ("git branch -d feat-f", False), ("git branch -d -v x", False), ("git branch -f x main", False),
]


class AgyDenyRulesTest(unittest.TestCase):
    """agy settings.json 의 deny 정규식(훅과 별개인 두 번째 방어선)이 의도대로 판정하는지.

    agy 는 --dangerously-skip-permissions 에서 ask 는 무시하지만 deny 는 지킨다(2026-11-09 실측).
    agy 정규식은 RE2 라 전후방 탐색이 없다. 그래서 git restore(--staged 예외)는 훅에만 맡긴다.
    """

    def rules(self) -> list:
        import json
        import re
        from pathlib import Path
        deny = json.loads(Path(AGY_SETTINGS).read_text(encoding="utf-8")).get("permissions", {}).get("deny", [])
        found = [re.compile(r[len("command(regex:"):-1]) for r in deny if r.startswith("command(regex:")]
        self.assertTrue(found, "agy settings.json 에 deny 정규식 규칙이 없습니다")
        return found

    def test_no_lookaround(self):
        import json
        from pathlib import Path
        deny = json.loads(Path(AGY_SETTINGS).read_text(encoding="utf-8")).get("permissions", {}).get("deny", [])
        for rule in deny:
            with self.subTest(rule=rule):
                self.assertNotRegex(rule, r"\(\?<?[=!]", "RE2 는 전후방 탐색((?=, (?!, (?<=, (?<!)을 지원하지 않습니다")

    def test_deny_samples(self):
        rules = self.rules()
        for command, expected in AGY_DENY_SAMPLES:
            with self.subTest(command=command):
                self.assertEqual(any(r.fullmatch(command) for r in rules), expected)


class PipelineRulesInSyncTest(unittest.TestCase):
    """각 도구 전역 규칙 파일의 파이프라인 부분이 마스터(~/.ai-global-pipeline.md)와 같아야 한다.

    다르면 python ~/.ai-gate/sync_pipeline_rules.py 로 맞춘다.
    """

    def test_copies_match_master(self):
        spec = importlib.util.spec_from_file_location(
            "sync_pipeline_rules", os.path.join(os.path.dirname(os.path.abspath(__file__)), "sync_pipeline_rules.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for target, state, detail in mod.plan(mod.read(mod.MASTER)):
            with self.subTest(target=target):
                self.assertEqual(state, "same", f"{detail if state == 'error' else '마스터와 다릅니다'} "
                                                f"→ sync_pipeline_rules.py 실행")


class PromptSkillsInSyncTest(unittest.TestCase):
    """프롬프트 스킬(~/.ai-gate/prompt-skills/*/SKILL.md)이 Claude·Codex 스킬 폴더 사본과 같고 형식이 맞아야 한다.

    다르면 python ~/.ai-gate/sync_prompt_skills.py 로 맞춘다.
    """

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            "sync_prompt_skills", os.path.join(os.path.dirname(os.path.abspath(__file__)), "sync_prompt_skills.py"))
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def test_copies_match_master(self):
        self.assertTrue(self.mod.master_files(), f"마스터 스킬이 없습니다: {self.mod.MASTER_DIR}")
        for dst, state, _ in self.mod.plan():
            with self.subTest(target=dst):
                self.assertEqual(state, "same", f"사본이 {'없습니다' if state == 'missing' else '마스터와 다릅니다'} "
                                                f"→ sync_prompt_skills.py 실행")

    def test_frontmatter(self):
        """name = 폴더 이름, description 있음(Codex 한도 1024자), 사용자 호출 전용(disable-model-invocation)."""
        import re
        for path in self.mod.master_files():
            with self.subTest(skill=path):
                text = self.mod.read(path).decode("utf-8")
                m = re.match(r"---\r?\n(.*?)\r?\n---\r?\n", text, re.DOTALL)
                self.assertIsNotNone(m, "YAML frontmatter(--- ... ---)가 없습니다")
                meta = dict(re.findall(r"^([\w-]+):\s*(.*)$", m.group(1), re.MULTILINE))
                self.assertEqual(meta.get("name"), os.path.basename(os.path.dirname(path)))
                self.assertTrue(0 < len(meta.get("description", "")) <= 1024)
                self.assertEqual(meta.get("disable-model-invocation"), "true")
                self.assertIn("$ARGUMENTS", text)


README = os.environ.get("NODE4_AI_GATE_README", os.path.join(os.path.dirname(os.path.abspath(__file__)), "README.md"))


class ReadmeInSyncTest(unittest.TestCase):
    """README 의 테스트 묶음 표와 테스트 개수가 이 파일과 맞아야 한다(묶음을 추가하고 문서를 빠뜨리는 것 방지)."""

    @classmethod
    def setUpClass(cls):
        from pathlib import Path
        cls.text = Path(README).read_text(encoding="utf-8")

    def test_suite_table_matches_classes(self):
        import re
        import sys
        section = self.text.split("## 동기화 테스트가 검사하는 것", 1)[1].split("\n## ", 1)[0]
        documented = set(re.findall(r"^\|\s*`(\w+Test)`\s*\|", section, re.MULTILINE))
        module = sys.modules[__name__]
        actual = {name for name, obj in vars(module).items()
                  if isinstance(obj, type) and issubclass(obj, unittest.TestCase) and obj is not unittest.TestCase}
        self.assertEqual(documented, actual, f"README 표에만: {sorted(documented - actual)}, "
                                             f"코드에만: {sorted(actual - documented)}")

    def test_total_count_matches(self):
        import re
        import sys
        m = re.search(r"^\|\s*`test_gate_hooks_in_sync\.py`\s*\|[^|\n]*?\((\d+)개\)", self.text, re.MULTILINE)
        self.assertIsNotNone(m, "README 파일 표의 test_gate_hooks_in_sync.py 행에 '(N개)' 표기가 없습니다")
        total = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__]).countTestCases()
        self.assertEqual(int(m.group(1)), total, "README 의 테스트 개수와 실제 개수가 다릅니다")


if __name__ == "__main__":
    import sys
    # 결과(한글 실패 메시지 포함)를 UTF-8 로 고정한다. sync_test_hook.py 가 UTF-8 로 읽어 경고에 싣는다.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    unittest.main()

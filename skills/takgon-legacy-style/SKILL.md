---
name: takgon-legacy-style
description: 고객사·레거시 프로젝트(전자정부프레임워크, JSP/MyBatis 등)의 암묵적 코딩 관례를 스캔해 git에 들어가지 않는 규칙 파일(.claude/takgon/ai-style-rules.md)로 정리하고, 충돌은 사용자에게 하나씩 묻는다. 프로젝트 CLAUDE.md에 이미 적힌 규칙과 보안·접근성 규칙이 항상 우선. Use when onboarding onto a hand-written legacy codebase, when AI-written code drifts from project style, or to extract unwritten conventions. 대화형이므로 작업자 모드(무인 실행)에서는 쓰지 않는다.
metadata:
  origin: "ECC skills/inherit-legacy-style @4adeee6 (MIT, Copyright (c) 2026 Affaan Mustafa) 기반 takgon 수정판 2026-12-03"
---

# takgon Legacy Style

레거시 프로젝트의 실제 관례를 찾아 정리해, 새 코드가 기존 스타일에서 벗어나지 않게 한다. 기술 스택의 좋고 나쁨은 판단하지 않고 **구조와 관례만** 맞춘다.

## 우선순위 (충돌 시 위가 이긴다)

1. 보안 규칙: 행안부 SW 개발보안 가이드(SQL 삽입·XSS·CSRF·경로 조작 등), `#{}` 바인딩, 출력 이스케이프, 서버측 입력 검증
2. 접근성: KWCAG 2.2
3. 프로젝트 `CLAUDE.md`·`AGENTS.md`에 **이미 적힌** 규칙
4. 이 스킬이 찾아낸 관례(`ai-style-rules.md`)
5. 글로벌 코딩 규칙(Google Java Style 등)

**레거시 코드에 있는 보안약점·접근성 결함은 관례가 아니다.** 예: `${}`로 사용자 입력 삽입, JSP `${param.x}` 그대로 출력, `e.printStackTrace()`, alt 없는 이미지. 이런 패턴이 다수여도 규칙으로 올리지 않고 [DONTs]에 "기존 코드에 N곳 있음, 새 코드에서 금지"로 적는다.

## 사용 조건

- 사용자와 대화하며 진행한다(질문이 있다). `작업자 모드:`로 시작하는 무인 실행에서는 쓰지 않는다.
- 쓰는 파일은 `{프로젝트}/.claude/takgon/ai-style-rules.md` 하나다. 폴더를 처음 만들 때 `*` 한 줄짜리 `.gitignore`를 같이 만들어 커밋·납품물에 섞이지 않게 한다.
- `settings.json` 훅 설치, 프로젝트 `CLAUDE.md` 수정은 하지 않는다. 연결이 필요하면 0단계 안내대로 사용자가 정한다.

## 0. 모드 판단

1. 프로젝트 `CLAUDE.md`·`AGENTS.md`를 읽고 스타일 관련 절(들여쓰기·명명·패키지 구조·예외 처리)이 있는지 본다.
2. `.claude/takgon/ai-style-rules.md`가 있는지 본다.

| 상태 | 모드 |
|---|---|
| 규칙 파일 없음, CLAUDE.md에 스타일 절 없음 | A. 처음 전체 스캔 |
| 규칙 파일 없음, CLAUDE.md에 스타일 절 있음 | A'. CLAUDE.md에 **없는** 차원만 스캔하고, CLAUDE.md 규칙과 실제 코드가 어긋난 곳을 보고 |
| 규칙 파일 있음 | B. 변경분 확인 |

모드와 규모를 한 줄로 알리고 진행한다. 모드를 사용자에게 고르게 하지 않는다.

## A. 처음 스캔

**1. 규모 측정**

```bash
git ls-files | grep -cE '\.(java|jsp|jspf|tag|xml|sql|properties|yml|yaml|html|js|css|kt|ts|py)$'
```

| 규모 | 파일 수 | 방법 |
|---|---|---|
| 소 | ~50 | 전부 읽는다 |
| 중 | 50~500 | 공통 계층(설정·필터·인터셉터·공통 유틸) 전부 + 업무 계층 차원별 2~3개 표본 |
| 대 | 500~ | 엄격한 표본 + 예산 상한. `git log --stat` 요약 먼저, 그다음 대상 파일만 |

`target/`, `node_modules/`, 벤더 라이브러리(`vendor/`, 에디터 등)는 제외한다.

**2. 스캔 차원**

1. **파일 구조**: 클래스 안 선언 순서, 패키지 배치(controller/service/impl/dao·mapper/vo), 사내 클래스 접두사(업무·공통 모듈 구분용 등), 들여쓰기(탭/공백 칸 수), 줄 길이 관행, Javadoc 언어
2. **계층과 흐름**: 서비스 인터페이스+Impl, 상속 기반 클래스(`EgovAbstractServiceImpl`, 사내 `*AbstractMapper`), URL 확장자(`.do`/`.json`/`.layer`), 모델 전달 방식(`ModelMap`·VO), 페이징 VO
3. **공통 기반**: 인가(`@Auth` 등)·감사 로그·트랜잭션이 어디서 걸리는지(AOP·인터셉터·어노테이션), 공통 유틸 위치, 메시지·코드 관리
4. **오류 처리**: 예외 변환 위치, 화면 오류 반환 방식(alert 후 back, 오류 페이지, JSON 코드), 로그 방식, null 처리 습관
5. **화면·SQL**: JSP 태그 라이브러리·Tiles 사용, Thymeleaf fragment 관례, 매퍼 XML id 명명, 테이블·컬럼 명명(`TB_*` 등), 공통 SQL 조각

**3. 신호 세기**

- 약한 신호(소수 쪽이 5% 미만이고 10곳 미만): 다수 쪽을 규칙으로, 소수는 [DONTs]로. 묻지 않는다.
- 강한 신호(비슷하게 갈림, 핵심 차원에서 의미가 다름): 묻는다.
- 소규모 예외: 파일 50개 이하에서 "3 대 2"는 다수가 아니다. 묻는다.

**4. 충돌 질문 (한 번에 하나)**

질문 하나에 선택지 4개로 묻고, 답을 받은 뒤 다음으로 간다. 질문을 쌓지 않는다.

> 근거: `pathA`는 X 방식, `pathB`는 Y 방식 (각 N곳)
> 위험: 섞이면 스타일이 갈라진다
> 선택: `1` X를 따른다 `2` Y를 따른다 `3` 진화 중이니 새 방식으로 규칙 갱신 `4` 다른 규칙이 있다

**5. 규칙 파일 작성** (`.claude/takgon/ai-style-rules.md`)

머리말에 기준 커밋(`git rev-parse --short HEAD`)과 규모 등급을 적고, 세 절을 둔다.
- **[Golden Files]**: 따라 할 실제 파일 경로와 무엇을 보여 주는지(보안약점이 없는 파일만 고른다)
- **[Naming & Structure Rules]**: 확인 가능한 구체적 규칙
- **[DONTs]**: 새 코드에서 금지할 패턴(위 보안·접근성 결함 포함)

**6. 연결 방법 안내** (사용자가 고른다, 실행은 승인 뒤)

| 선택 | 방법 |
|---|---|
| 1 (권장) | 작업할 때마다 "규칙 파일을 참고하라"고 요청하거나 이 스킬을 다시 부른다 |
| 2 | 프로젝트 `CLAUDE.md`에 `@.claude/takgon/ai-style-rules.md` 한 줄 추가. 먼저 `git check-ignore -v CLAUDE.md`로 추적 여부를 확인하고, 추적되는 파일이면 커밋 영향을 알린다 |
| 3 | 연결하지 않음 |

## B. 변경분 확인

1. 규칙 파일의 기준 커밋에서 `git diff <기준> HEAD --stat`으로 변경 범위를 본다.
2. 변경이 수백 파일이면 `--stat` 요약과 큰 변경 몇 개만 본다.
3. 새 코드가 규칙과 다르면 4번 방식으로 하나씩 묻는다.
4. 결과는 파일 끝에 `### [YYYY-MM-DD] 스타일 변경 기록`으로 덧붙인다. 옛 규칙을 지우지 않는다.

## 규칙 적용

규칙 파일이 맥락에 있을 때 코드를 쓰기 전 브리핑에 **따를 Golden File 한 개와 피할 DON'T 한두 개**를 한 줄로 적는다. 매 턴 긴 준수 선언은 하지 않는다.

## 피할 것

- 규모 측정을 건너뛰기
- 질문 여러 개를 한 번에 하기
- 변경분 모드에서 옛 규칙을 덮어쓰기
- 레거시의 보안약점·접근성 결함을 Golden File이나 규칙으로 올리기
- 결과 파일을 저장소 루트처럼 git에 들어가는 위치에 만들기

## 관련 스킬

`grilling`(질문 방식), `code-review`, `architecture-review`, `takgon-change-impact`.

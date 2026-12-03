---
name: takgon-java-verification
description: 공공 Java 웹 프로젝트(전자정부프레임워크 4.x/5.x, Spring MVC WAR 또는 Spring Boot, Java 8~21, Maven) 변경 후 검증 루프. 프로젝트 문서의 빌드·테스트 명령을 따르고, pom에 이미 있는 정적 분석·커버리지 플러그인만 돌리며, 폐쇄망에서도 되는 보안 grep(출력 이스케이프·${}·디버그 출력·하드코딩 비밀값)과 Java 버전·javax/jakarta 문법 점검, diff 검토로 READY/NOT READY 보고를 만든다. Use after code changes, before the Node 4 approval report, or before deployment.
metadata:
  origin: "ECC skills/springboot-verification @4adeee6 (MIT, Copyright (c) 2026 Affaan Mustafa) 기반 takgon 수정판 2026-12-03"
---

# takgon Java Verification Loop

변경 뒤, Node 4 승인 보고 전, 배포 전에 돌린다. **소스를 자동으로 고치는 단계(포매터 apply 등)는 없다.** 실행하지 못한 단계는 "미실행(사유)"로 보고하고 통과로 세지 않는다.

## 0. 명령과 환경 확인

1. 프로젝트 `CLAUDE.md`·`AGENTS.md`·`README`의 빌드·테스트 명령과 주의사항을 그대로 따른다. 문서 명령이 이 스킬의 예시보다 우선한다.
2. `pom.xml`에서 확인한다:
   - Java 버전(`java.version`, `maven.compiler.source/release`), 패키징(war/jar), 부모 POM(eGov boot parent 여부)
   - 선언된 플러그인: `jacoco`, `spotbugs`, `pmd`, `checkstyle`, `dependency-check`, `spotless`
   - 테스트 의존성: JUnit 4/5, Mockito, spring-test
3. 테스트가 외부 자원에 기대는지 문서에서 확인한다(로컬 DB, 실행 중인 WAS, 루프백 소켓).

| 흔한 함정 | 대응 |
|---|---|
| `mvn` 출력을 `head`로 자르면 Maven이 중간에 죽어 `target/test-classes`가 반쯤 남는다 | `head` 대신 `grep`만으로 거른다 |
| 로컬 Tomcat이 돌고 있으면 `mvn clean`이 `target/`을 못 지운다 | `clean` 없이 `mvn test` |
| 저장소 테스트가 로컬 DB에 붙는다 | DB 연결이 안 되면 그 테스트 실패는 "환경"으로 따로 적는다 |
| 빌드 스크립트(`build.bat` 등)가 테스트를 건너뛴다 | 테스트 게이트는 `mvn test`로 따로 돌린다 |

## 1. 빌드

프로젝트 문서의 빌드 명령(예: `mvn -q -DskipTests package -P<profile>`). 실패하면 멈추고 고친다(글로벌 규칙의 최대 3회 루프).

## 2. 정적 분석 (pom에 있는 것만)

- pom에 선언된 플러그인만 실행한다(예: `mvn -q checkstyle:check`).
- 선언되지 않은 플러그인을 접두사로 부르지 않는다. 폐쇄망에서는 Central 해석에 실패하고, 새 도구 도입은 승인 사항이다. → "미실행(플러그인 없음)"
- pom에 플러그인을 추가하지 않는다.

## 3. 테스트

- 전체: 프로젝트 명령(예: `mvn test -Plocal`). 하나만: `mvn test -Dtest=클래스명 -P<profile>`.
- 회귀 판단은 절대 개수가 아니라 **같은 작업 트리에서 변경 전·후 결과 비교**로 한다.
- 커버리지: `jacoco`가 pom에 있을 때만 리포트를 읽는다. 기준은 프로젝트 문서를 따르고, 문서에 "커버리지 기준 없음"이면 강제하지 않는다. 기준이 없는 프로젝트에서 새로 쓴 순수 로직에는 글로벌 기준(logic ≥90%)을 참고 목표로만 적는다.
- 새 테스트에 Testcontainers·H2 등 새 의존성을 들이지 않는다(승인 필요).

## 4. 보안 점검 (폐쇄망 가능, 변경 파일 우선)

**이번 변경으로 추가된 줄만** 검사하는 것이 기본이다. 레거시 전체를 grep하면 후보가 수천 건 나와 판정이 불가능하다(실측 2026-12-03: eGov 4.x JSP 프로젝트에서 이스케이프 없는 EL 후보 2,478건). 전체 검사는 사용자가 요청할 때만, 결과를 건수 요약으로 보고한다. 비밀값 자체는 출력하지 않고 파일:줄만 적는다.

```bash
BASE=origin/main   # 작업 브랜치의 기준. 커밋 전이면 BASE 없이 git diff -U0 (작업 트리)
added() { git diff -U0 $BASE -- "$@" | grep -E '^\+[^+]'; }

# SQL 삽입: 매퍼의 ${} — 출처가 허용목록인지 하나씩 추적
added '*.xml' | grep -F '${'
# XSS: JSP에서 <c:out>/fn:escapeXml 밖의 EL 출력
added '*.jsp' '*.jspf' '*.tag' | grep -E '\$\{' | grep -v 'c:out\|escapeXml'
# XSS: Thymeleaf 비이스케이프 출력
added '*.html' | grep -E 'th:utext'
# 오류 정보 노출·디버그 출력
added '*.java' | grep -E 'printStackTrace\(\)|System\.(out|err)\.print|getMessage\(\)'
# 하드코딩된 비밀값 후보(값은 출력하지 말 것: 개수와 파일 위치만)
added '*.java' '*.properties' '*.yml' '*.xml' | grep -ciE '(password|passwd|secret|api[_-]?key)\s*[=:]'
# 넓은 CORS
added '*.java' '*.yml' | grep -E 'allowedOrigins?.*\*'
```

- grep은 후보만 찾는다. 각 건을 열어 실제 문제인지 판정해 "확인됨/오탐"으로 나눈다. JSP의 `${}`는 속성값(`href="${url}"`)·JS 문맥에서도 위험하므로 출력 문맥을 보고 판정한다.
- 비밀값 후보가 1건 이상이면 `git diff`에서 해당 파일을 열어 위치만 보고한다.
- 의존성 취약점 검사(OWASP dependency-check 등)는 NVD 다운로드가 필요하다. 사내 미러가 있고 사용자가 승인할 때만 돌리고, 아니면 "미실행(네트워크)"으로 적고 `maven-dependency-audit` 또는 `kesekit:kesekit-advisory-ko`를 안내한다.

## 5. Java 버전·플랫폼 점검

- Java 8 프로젝트: `var`, `record`, text block(`"""`), `switch` 화살표, `List.of`/`Stream.toList()`, `String.isBlank()` 등 9+ API를 새 코드에서 쓰지 않았는지 `git diff`로 확인한다.
- 네임스페이스: Spring 5/eGov 4.x는 `javax.*`, Boot 3/eGov 5.x는 `jakarta.*`. 섞이지 않았는지 확인한다.
- 의존성 추가가 diff에 있으면 이유와 승인 여부를 보고한다.

## 6. diff 검토

```bash
git status --short
git diff --stat
git diff
```

- 디버그 코드·임시 주석·로컬 경로가 남지 않았다.
- 입력 검증은 서버에 있다. 인가는 프로젝트의 기존 경로(`@Auth`·`@RequirePermission` 등)를 탔다.
- 트랜잭션은 프로젝트의 실제 방식(AOP pointcut 또는 어노테이션)으로 걸린다.
- 설정 파일·DB 스크립트 변경이 있으면 배포 브리핑 항목으로 따로 표시한다.
- 들여쓰기·명명은 프로젝트 문서 규칙(탭/4칸 등)을 따랐다.

## 보고 형식

```
검증 보고
=========
빌드:      PASS / FAIL                     (명령)
정적 분석: PASS / FAIL / 미실행(플러그인 없음)
테스트:    PASS / FAIL                     (변경 전 X건 → 변경 후 Y건, 실패 Z건, 환경 실패 W건)
커버리지:  N% / 미실행(jacoco 없음) / 기준 없음
보안 점검: 확인됨 N건, 오탐 M건            (항목별 파일:줄)
Java·플랫폼: 이상 없음 / 위반 N건
diff:      파일 N개 변경, 설정·DB 변경 유무

종합: READY / NOT READY
고칠 것: 1. ...
미실행·미확인: ... (사용자가 직접 확인할 방법)
```

READY는 빌드·테스트가 통과하고 확인된 보안 문제가 없을 때만 쓴다. 미실행 단계가 있으면 READY 뒤에 그 목록을 꼭 붙인다.

## 관련 스킬

`takgon-change-impact`(구현 후 대조), `takgon-mybatis-patterns`, `test-quality`, `maven-dependency-audit`, `security-audit`, `takgon-browser-qa`(화면 확인).

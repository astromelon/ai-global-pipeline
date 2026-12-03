---
name: takgon-kwcag-accessibility
description: 공공 웹 화면을 KWCAG 2.2(한국형 웹 콘텐츠 접근성 지침, 33개 검사항목) 기준으로 설계·구현·점검한다. JSP/JSTL·Tiles·Thymeleaf·jQuery 예시, 항목별 확인 방법, WCAG 2.2와 다른 점(대각선 6mm 조작 크기, 마크업 오류 방지, 새 창 알림 등). Use when building or auditing public-sector web UI for 웹접근성, 접근성 인증마크, keyboard/screen-reader support, contrast, forms, tables, or modals.
metadata:
  origin: "ECC skills/accessibility @4adeee6 (MIT, Copyright (c) 2026 Affaan Mustafa) 기반 takgon 수정판 2026-12-03 (모바일 예제 제거, KWCAG 대조표 추가)"
---

# takgon KWCAG 2.2 Accessibility

공공 웹은 KWCAG 2.2(33개 검사항목)를 기준으로 한다. WCAG 2.2를 바탕으로 하지만 항목 구성과 기준값이 다른 곳이 있다. **자동 검사 도구 결과만으로 "접근성 준수"라고 보고하지 않는다.** 인증마크 심사는 전문기관이 수동 검사를 포함해 한다.

> 항목 번호·명칭은 2026-12-03 기준 기억으로 정리했다. 인증 대응 문서에 인용할 때는 공식 지침 원문과 대조한다(미확인).

## 시작 전

1. 프로젝트 `CLAUDE.md`·`AGENTS.md`에 접근성 규칙, 점검 스크립트(예: 로컬 전용 `scripts/` a11y 스크립트), 과거 점검 결과가 있는지 확인한다.
2. 화면 기술을 확인한다: JSP/JSTL + Tiles, Thymeleaf, jQuery 플러그인, 웹 에디터(TinyMCE 등).
3. 변경한 화면이 공통 레이아웃(헤더·GNB·푸터)인지 개별 화면인지 구분한다. 공통이면 영향 범위가 사이트 전체다.

## KWCAG 2.2 검사항목 33개

### 1. 인식의 용이성
| 번호 | 항목 | 확인 방법 · 구현 |
|---|---|---|
| 1.1.1 | 적절한 대체 텍스트 | 의미 있는 `<img>`는 내용이 같은 `alt`, 장식은 `alt=""`. "이미지", "사진" 같은 말 금지. 배너·차트·지도는 내용을 글로도 제공 |
| 1.2.1 | 자막 제공 | 동영상에 자막·원고·수어 중 하나. 유튜브 임베드도 자막 확인 |
| 1.3.1 | 표의 구성 | 데이터 표에 `<caption>`, `<th scope="col/row">`. 레이아웃용 표 금지 |
| 1.3.2 | 콘텐츠의 선형구조 | CSS를 끄거나 DOM 순서대로 읽어도 의미 순서가 맞는지 |
| 1.3.3 | 명확한 지시사항 | "빨간 버튼", "오른쪽 메뉴"처럼 모양·위치로만 안내하지 않기 |
| 1.4.1 | 색에 무관한 인식 | 필수 입력·오류·현재 메뉴를 색만으로 표시하지 않기(글자·아이콘 함께) |
| 1.4.2 | 자동 재생 금지 | 소리 자동 재생 금지. 3초 넘는 소리는 정지 수단 |
| 1.4.3 | 텍스트 명도 대비 | 본문 4.5:1 이상, 18pt(굵게 14pt) 이상 큰 글자 3:1 이상. 이미지 속 글자 포함 |
| 1.4.4 | 콘텐츠 간 구분 | 이웃한 콘텐츠를 테두리·간격·배경으로 구분 |

### 2. 운용의 용이성
| 번호 | 항목 | 확인 방법 · 구현 |
|---|---|---|
| 2.1.1 | 키보드 사용 보장 | 마우스 기능 전부 키보드로. `<div onclick>` 대신 `<button>`/`<a href>` |
| 2.1.2 | 초점 이동과 표시 | 순서가 논리적이고 초점이 보인다. `outline:none` 단독 사용 금지, `:focus-visible` 스타일 제공. 모달은 초점 가둠+닫으면 원래 버튼으로 |
| 2.1.3 | 조작 가능 | 컨트롤 크기 **대각선 6.0mm 이상**(WCAG의 24×24 CSS px와 기준이 다름), 컨트롤 사이 간격 확보 |
| 2.1.4 | 문자 단축키 | 한 글자 단축키는 끄거나 바꿀 수 있게 |
| 2.2.1 | 응답시간 조절 | 세션 만료·자동 이동 전 알리고 연장 수단 제공(로그인 세션 타이머 등) |
| 2.2.2 | 정지 기능 제공 | 자동 슬라이드(메인 비주얼·배너)에 정지/이전/다음 버튼 |
| 2.3.1 | 깜빡임과 번쩍임 제한 | 초당 3~50회 깜빡임 금지 |
| 2.4.1 | 반복 영역 건너뛰기 | 본문 바로가기(skip navigation) 링크가 첫 초점에서 보이고 동작 |
| 2.4.2 | 제목 제공 | 페이지 `<title>`이 화면마다 다르고 내용을 나타냄(예: "공지사항 목록 \| 사이트명"), `<iframe title>`, 제목 요소 `h1~h6` 구조 |
| 2.4.3 | 적절한 링크 텍스트 | "더보기", "바로가기"만 반복 금지 → 숨김 텍스트로 대상 보충(`<span class="sr-only">공지사항</span> 더보기`) |
| 2.4.4 | 고정된 참조 위치 정보 | 전자문서(PDF 등)는 쪽 번호 등 위치 정보 |
| 2.5.1 | 단일 포인터 입력 지원 | 여러 손가락·경로 기반 제스처는 단일 탭 대안 |
| 2.5.2 | 포인터 입력 취소 | 누르는 순간(mousedown)이 아니라 뗄 때 실행 |
| 2.5.3 | 레이블과 네임 | 보이는 버튼 글자가 접근 가능한 이름에 포함(`aria-label`이 보이는 글자와 달라지지 않게) |
| 2.5.4 | 동작기반 작동 | 흔들기·기울이기 기능은 버튼 대안 + 끌 수 있게 |

### 3. 이해의 용이성
| 번호 | 항목 | 확인 방법 · 구현 |
|---|---|---|
| 3.1.1 | 기본 언어 표시 | `<html lang="ko">`, 영문 사이트는 `lang="en"`. Tiles 공통 레이아웃에서 사이트별로 맞는지 |
| 3.2.1 | 사용자 요구에 따른 실행 | 새 창은 미리 알림(`title="새 창 열림"` 또는 아이콘+숨김 텍스트). select 변경만으로 페이지 이동 금지 → 이동 버튼 |
| 3.2.2 | 찾기 쉬운 도움 정보 | 도움말·문의처가 화면마다 같은 위치 |
| 3.3.1 | 오류 정정 | 입력 오류를 글로 알리고 해당 필드로 초점 이동, 고칠 방법 안내. 서버 검증 오류도 같은 방식 |
| 3.3.2 | 레이블 제공 | 모든 입력에 `<label for>` 또는 `title`. placeholder만으로 대신하지 않기 |
| 3.3.3 | 접근 가능한 인증 | 보안문자(CAPTCHA)만 쓰지 않기(음성 등 대안), 인증서·간편인증 대안 경로 |
| 3.3.4 | 반복 입력 정보 | 같은 절차에서 이미 입력한 정보를 다시 요구하지 않기(자동 채움·선택) |

### 4. 견고성
| 번호 | 항목 | 확인 방법 · 구현 |
|---|---|---|
| 4.1.1 | 마크업 오류 방지 | 요소 열고 닫기, 중복 `id`, 중복 속성 없음(WCAG 2.2는 이 항목을 뺐지만 **KWCAG에는 남아 있다**). JSP 반복문 안 고정 `id` 주의 |
| 4.2.1 | 웹 애플리케이션 접근성 준수 | 탭·아코디언·모달·자동완성 같은 위젯에 역할·상태(`aria-expanded`, `aria-selected`, `role="dialog"`, `aria-modal`) 제공, 동적 결과는 `aria-live` |

## 화면 기술별 예시

```jsp
<%-- Tiles 공통 레이아웃: 언어·제목·건너뛰기 --%>
<html lang="${siteLang eq 'en' ? 'en' : 'ko'}">
<head><title><c:out value="${pageTitle}"/> | <c:out value="${siteName}"/></title></head>
<body>
<a href="#contents" class="skip">본문 바로가기</a>
...
<main id="contents" tabindex="-1">

<%-- 데이터 표 --%>
<table class="tbl-list">
  <caption>공지사항 목록 - 번호, 제목, 작성일, 조회수</caption>
  <thead><tr><th scope="col">번호</th><th scope="col">제목</th>...</tr></thead>

<%-- 새 창 링크 --%>
<a href="${url}" target="_blank" title="새 창 열림"><c:out value="${name}"/></a>

<%-- 반복문 안 id 중복 방지 --%>
<c:forEach var="item" items="${list}" varStatus="st">
  <label for="chk_${st.index}"><c:out value="${item.title}"/> 선택</label>
  <input type="checkbox" id="chk_${st.index}" name="seq" value="${item.seq}">
</c:forEach>
```

```html
<!-- Thymeleaf -->
<html lang="ko" th:lang="${siteLang}">
<a th:href="@{${url}}" target="_blank" title="새 창 열림" th:text="${name}">링크</a>
```

```css
/* 초점 표시: 지우지 말고 바꾼다 */
a:focus-visible, button:focus-visible, input:focus-visible { outline: 2px solid #0050b3; outline-offset: 2px; }
.sr-only { position:absolute; width:1px; height:1px; margin:-1px; overflow:hidden; clip:rect(0,0,0,0); white-space:nowrap; border:0; }
```

출력 문자열은 XSS 방지 규칙대로 이스케이프한다(`<c:out>`, `th:text`). 접근성용 숨김 텍스트도 같다.

## 점검 방법과 보고

1. 변경한 화면에 해당하는 항목만 골라 표로 점검한다(공통 레이아웃이면 전 항목).
2. 자동 도구(axe, 브라우저 Lighthouse, 사내 스크립트)는 보조로만 쓴다. 대비·마크업은 자동으로, 대체 텍스트 적절성·링크 텍스트·초점 순서·선형 구조는 직접 본다.
3. 키보드만으로 화면을 끝까지 쓰고, 화면 낭독기(NVDA·센스리더) 확인은 사용자가 할 수동 항목으로 남긴다.
4. 보고: 항목 번호 / 결과(적합·부적합·해당 없음·미확인) / 근거(파일:줄 또는 화면 위치) / 고칠 방법.

## 피할 것

- `<div>`·`<span>`에 클릭 이벤트만 붙이기
- 색만으로 상태 표시
- 모달이 초점을 가두지 않거나 Esc로 닫히지 않음
- "이미지", "사진"으로 시작하는 alt, 파일명 alt
- `outline: none`만 쓰고 대체 초점 스타일 없음
- 자동 검사 결과만으로 "적합" 판정

## 관련 스킬

`takgon-browser-qa`(화면 동작·키보드 빠른 확인), `kesekit:kesekit-check-ko`(보안 체크리스트).

참고: 한국형 웹 콘텐츠 접근성 지침 2.2 원문(국가표준), [WCAG 2.2](https://www.w3.org/TR/WCAG22/), [WAI-ARIA Authoring Practices](https://www.w3.org/WAI/ARIA/apg/).

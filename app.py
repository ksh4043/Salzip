"""Streamlit 화면 (담당 A).

- 왼쪽: 조건 입력
- 오른쪽 위: 진단 요약 (위험 등급, 전세가율 막대와 기준선, 시세·보증금)
- 오른쪽 아래: 에이전트 진행 로그(실시간), 계약 전 체크리스트, 신청 가능한 정책

개인정보 원칙(AGENTS.md 4장): 동·호수·이름·연락처는 받지 않고, 나이·소득은 구간으로 받는다.
입력과 결과는 st.session_state(메모리)에만 두고 파일·DB에 저장하지 않는다.
"""

from __future__ import annotations

import html
from typing import Any

import streamlit as st
from dotenv import load_dotenv

from agent import core, llm
from agent.core import UserInput
from tools.policy import AGE_BANDS, INCOME_BANDS
from tools.price import JEONSE_RATIO_CAUTION_PCT, JEONSE_RATIO_THRESHOLD_PCT, LAWD_CODES

WON_PER_MANWON = 10_000
WON_PER_EOK = 100_000_000
DEPOSIT_DEFAULT_MANWON = 20_000  # 입력칸 기본값 2억 원 (가상 예시)
DEPOSIT_MAX_MANWON = 300_000  # 30억 원. 이보다 크면 단위 실수로 본다.
BAR_MIN_SCALE_PCT = 120.0  # 전세가율 막대의 최소 눈금 끝. 기준선 80%가 가운데쯤 오게 한다.
BAR_SCALE_MARGIN_PCT = 10.0  # 전세가율이 눈금 끝을 넘을 때 더 늘리는 여유

HOUSING_TYPES = ("연립다세대", "아파트")  # 오피스텔은 범위에서 뺐다 (AGENTS.md 2장)
CONTRACT_TYPES = ("전세", "월세")

RISK_COLORS = {"위험": "#d93025", "주의": "#f29900", "안전": "#188038"}
POLICY_ICONS = {"해당": "✅", "확인 필요": "🔎"}

STATE_RESULT = "agent_result"


# --------------------------------------------------------------------------- #
# 화면 표시용 변환 (금액은 코드 안에서 원 단위 정수, 화면에서만 바꾼다. AGENTS.md 6장)
# --------------------------------------------------------------------------- #
def format_won(won: int | None) -> str:
    """원 단위 정수를 "2억 1,000만 원" 형식으로 바꾼다. None이면 "-"."""
    if won is None:
        return "-"
    eok, rest = divmod(won, WON_PER_EOK)
    manwon, small = divmod(rest, WON_PER_MANWON)
    parts = []
    if eok:
        parts.append(f"{eok:,}억")
    if manwon:
        parts.append(f"{manwon:,}만")
    if small or not parts:
        parts.append(f"{small:,}")
    return " ".join(parts) + " 원"


def build_region(sido: str, sigungu: str, dong: str) -> str:
    """도구가 받는 지역 문자열("서울 강서구 화곡동")을 만든다. 법정동은 비어 있으면 뺀다."""
    return " ".join(part.strip() for part in (sido, sigungu, dong) if part and part.strip())


def ratio_color(ratio_pct: float, threshold_pct: float, caution_pct: float) -> str:
    """막대 색. 등급 경계는 tools/price.py의 _classify_risk와 같다 (기준선 초과 위험, 주의선 이상 주의)."""
    if ratio_pct > threshold_pct:
        return RISK_COLORS["위험"]
    if ratio_pct >= caution_pct:
        return RISK_COLORS["주의"]
    return RISK_COLORS["안전"]


def ratio_bar_html(ratio_pct: float, threshold_pct: float, caution_pct: float) -> str:
    """전세가율 막대와 주의·위험 기준선을 그리는 HTML."""
    scale = max(BAR_MIN_SCALE_PCT, ratio_pct + BAR_SCALE_MARGIN_PCT)

    def pos(value: float) -> float:
        return min(value, scale) / scale * 100

    color = ratio_color(ratio_pct, threshold_pct, caution_pct)
    return f"""
<div style="position:relative;height:26px;background:#eceff1;border-radius:6px;margin:30px 0 8px">
  <div style="width:{pos(ratio_pct):.1f}%;height:100%;background:{color};border-radius:6px"></div>
  <div style="position:absolute;left:{pos(caution_pct):.1f}%;top:-6px;bottom:-6px;border-left:2px dashed #f29900"></div>
  <div style="position:absolute;left:{pos(caution_pct):.1f}%;top:-24px;transform:translateX(-50%);font-size:12px;color:#b06f00">주의 {caution_pct:g}%</div>
  <div style="position:absolute;left:{pos(threshold_pct):.1f}%;top:-6px;bottom:-6px;border-left:2px solid #d93025"></div>
  <div style="position:absolute;left:{pos(threshold_pct):.1f}%;top:-24px;transform:translateX(-50%);font-size:12px;color:#d93025">위험 {threshold_pct:g}%</div>
</div>
<div style="font-size:13px;color:#555">전세가율 <b>{ratio_pct:.1f}%</b> (보증금 ÷ 매매 시세)</div>
"""


def risk_badge_html(risk_level: str, risk_note: str) -> str:
    color = RISK_COLORS.get(risk_level, "#5f6368")
    return (
        f'<span style="background:{color};color:white;padding:4px 14px;border-radius:14px;'
        f'font-size:20px;font-weight:700">{html.escape(risk_level)}</span>'
        f'<span style="margin-left:12px;font-size:17px">{html.escape(risk_note)}</span>'
    )


# --------------------------------------------------------------------------- #
# 화면 조각
# --------------------------------------------------------------------------- #
def render_step(entry: dict[str, Any]) -> None:
    """진행 로그 한 줄 (AGENTS.md 3장 로그 형식)."""
    icon = "⚠️" if entry.get("warn") else "✅"
    tools = ", ".join(entry.get("tools") or []) or "에이전트"
    st.markdown(f"{icon} **`{tools}`** {entry.get('text', '')}")
    if entry.get("reason"):
        st.caption(f"이유: {entry['reason']}")


def render_summary(report: dict[str, Any]) -> None:
    st.markdown(risk_badge_html(report["risk_level"], report["risk_note"]), unsafe_allow_html=True)
    ratio = report.get("jeonse_ratio")
    if ratio is not None:
        threshold = report.get("threshold") or JEONSE_RATIO_THRESHOLD_PCT
        st.markdown(ratio_bar_html(ratio, threshold, JEONSE_RATIO_CAUTION_PCT), unsafe_allow_html=True)
    else:
        st.info("매매 시세를 구하지 못해 전세가율을 계산하지 못했습니다.")
    price_col, deposit_col = st.columns(2)
    price_col.metric("매매 시세", format_won(report.get("market_price")))
    deposit_col.metric("보증금", format_won(report.get("deposit")))


def render_checklist(report: dict[str, Any]) -> None:
    st.subheader("계약 전 체크리스트")
    for i, item in enumerate(report["checklist"]):
        st.checkbox(item, key=f"check_{i}")


def render_policies(report: dict[str, Any]) -> None:
    st.subheader("신청 가능한 정책")
    if not report["policies"]:
        st.write("자격을 확인한 정책이 없습니다.")
        return
    for policy in report["policies"]:
        st.markdown(f"{POLICY_ICONS.get(policy['status'], '•')} **{policy['name']}** — {policy['status']}")
    st.caption("'확인 필요'는 소득 기준 등을 자동으로 판정하지 못한 정책입니다. 공고문에서 직접 확인하세요.")


def input_panel() -> tuple[UserInput | None, bool]:
    """왼쪽 조건 입력. (입력값, 실행 버튼 눌림)을 돌려준다."""
    st.header("조건 입력")
    st.caption("동·호수, 이름, 연락처는 받지 않습니다. 입력은 저장되지 않습니다.")

    sido = st.selectbox("시/도", list(LAWD_CODES))
    sigungu = st.selectbox("시/군/구", list(LAWD_CODES[sido]))
    dong = st.text_input("법정동", placeholder="예: 화곡동 (번지·호수는 넣지 않음)")
    building_name = st.text_input("단지·건물명 (선택)", placeholder="예: 가상빌라")
    housing_type = st.radio("주택 유형", HOUSING_TYPES, horizontal=True,
                            help="빌라·다세대·연립은 연립다세대입니다. 오피스텔은 지원하지 않습니다.")
    contract_type = st.radio("계약 형태", CONTRACT_TYPES, horizontal=True)
    deposit_manwon = st.number_input("보증금 (만원)", min_value=1, max_value=DEPOSIT_MAX_MANWON,
                                     value=DEPOSIT_DEFAULT_MANWON, step=500)
    st.caption(f"= {format_won(int(deposit_manwon) * WON_PER_MANWON)}")
    area = st.number_input("전용면적 ㎡ (선택)", min_value=0.0, value=None, step=1.0,
                           help="공급면적이 아니라 전용면적입니다.")
    age_band = st.selectbox("나이 구간 (만 나이)", list(AGE_BANDS), index=2)
    income_band = st.selectbox("본인 연소득 구간", list(INCOME_BANDS), index=2)

    clicked = st.button("점검 시작", type="primary", use_container_width=True)
    user_input = UserInput(
        region=build_region(sido, sigungu, dong),
        housing_type=housing_type,
        contract_type=contract_type,
        deposit_won=int(deposit_manwon) * WON_PER_MANWON,
        age_band=age_band,
        income_band=income_band,
        building_name=building_name.strip() or None,
        exclusive_area_m2=area or None,
    )
    return user_input, clicked


def main() -> None:
    load_dotenv()
    st.set_page_config(page_title="청년 주거 에이전트", page_icon="🏠", layout="wide")
    st.title("🏠 청년 주거 에이전트")
    st.caption("전월세 계약 전 위험 진단 · 법적 근거 · 청년 주거 지원 정책 (수업 과제용, 실제 서비스 아님)")

    left, right = st.columns([1, 2], gap="large")
    with left:
        user_input, clicked = input_panel()

    with right:
        summary_slot = st.container()
        st.subheader("에이전트 진행 로그")
        log_slot = st.container()
        detail_slot = st.container()

    if clicked:
        try:
            key_missing = not llm.api_key()
        except ValueError as exc:  # LLM_PROVIDER 값이 잘못됨
            log_slot.error(str(exc))
            return
        if key_missing:
            log_slot.error(f"{llm.api_key_env()}가 설정되지 않았습니다. .env를 확인하세요.")
            return
        for key in [k for k in st.session_state if str(k).startswith("check_")]:
            del st.session_state[key]  # 이전 점검의 체크 상태를 지운다
        st.session_state.pop(STATE_RESULT, None)
        with log_slot, st.status("에이전트가 점검 중입니다…", expanded=True) as status:
            result = core.run_agent(user_input, on_step=render_step)
            status.update(label=f"완료 ({len(result.steps)}단계)" if result.ok else "중단됨",
                          state="complete" if result.ok else "error", expanded=True)
        st.session_state[STATE_RESULT] = result
    else:
        result = st.session_state.get(STATE_RESULT)
        if result is None:
            log_slot.info("왼쪽에 조건을 넣고 '점검 시작'을 누르세요.")
            return
        with log_slot, st.expander(f"진행 로그 ({len(result.steps)}단계)", expanded=False):
            for entry in result.steps:
                render_step(entry)

    with summary_slot:
        st.subheader("진단 요약")
        if result.ok and result.report:
            render_summary(result.report)
        else:
            st.error(result.error or "보고서를 만들지 못했습니다.")
    if result.ok and result.report:
        with detail_slot:
            render_checklist(result.report)
            render_policies(result.report)


if __name__ == "__main__":  # streamlit run은 스크립트를 __main__으로 실행한다. 테스트에서 import할 때는 그리지 않는다.
    main()

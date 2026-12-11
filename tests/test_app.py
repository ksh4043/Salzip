"""Streamlit 화면을 가짜 에이전트로 검증한다. LLM과 외부 API는 부르지 않는다.

매물·금액·건물명은 모두 가상이다.
"""

from pathlib import Path
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

import app
from agent import core
from agent.core import AgentResult, UserInput

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")
TIMEOUT_SEC = 30

FAKE_REPORT = {
    "risk_level": "위험",
    "risk_note": "재검토 권고",
    "jeonse_ratio": 87.5,
    "threshold": 80.0,
    "market_price": 240_000_000,
    "deposit": 210_000_000,
    "checklist": ["전세보증금반환보증 가입 가능 여부 확인", "등기부등본 선순위 채권 확인"],
    "policies": [{"name": "가상 청년 월세 지원", "status": "확인 필요"}],
}
FAKE_STEPS = [
    {"tools": ["search_price"], "text": "매매 3건, 전세 6건 조회", "reason": "시세 확인", "warn": False},
    {"tools": ["calc_jeonse_ratio"], "text": "전세가율 87.5% 위험", "reason": "위험도 계산", "warn": True},
    {"tools": ["submit_report"], "text": "보고서 제출", "reason": "결론", "warn": False},
]


@pytest.mark.parametrize(
    ("won", "expected"),
    [
        (210_000_000, "2억 1,000만 원"),
        (200_000_000, "2억 원"),
        (5_000_000, "500만 원"),
        (1_250_000_000, "12억 5,000만 원"),
        (0, "0 원"),
        (None, "-"),
    ],
)
def test_format_won(won: int | None, expected: str) -> None:
    assert app.format_won(won) == expected


def test_build_region_skips_empty_dong() -> None:
    assert app.build_region("서울", "강서구", " 화곡동 ") == "서울 강서구 화곡동"
    assert app.build_region("경기", "수원시 장안구", "") == "경기 수원시 장안구"


@pytest.mark.parametrize(
    ("ratio_pct", "grade"),
    [(87.5, "위험"), (80.0, "주의"), (70.0, "주의"), (69.9, "안전")],
)
def test_ratio_color_follows_grade(ratio_pct: float, grade: str) -> None:
    assert app.ratio_color(ratio_pct, 80.0, 70.0) == app.RISK_COLORS[grade]


def test_ratio_bar_extends_scale_over_100() -> None:
    # 시세보다 보증금이 큰 경우에도 막대가 넘치지 않는다.
    assert "width:100.0%" not in app.ratio_bar_html(150.0, 80.0, 70.0)


@pytest.fixture
def fake_agent(monkeypatch: pytest.MonkeyPatch) -> list[UserInput]:
    calls: list[UserInput] = []

    def fake_run_agent(user_input: UserInput, on_step: Any = None, **_: Any) -> AgentResult:
        calls.append(user_input)
        for entry in FAKE_STEPS:
            if on_step:
                on_step(entry)
        return AgentResult(ok=True, report=FAKE_REPORT, steps=list(FAKE_STEPS),
                           tool_trace=[s["tools"][0] for s in FAKE_STEPS])

    monkeypatch.setattr(core, "run_agent", fake_run_agent)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    return calls


def test_app_renders_report(fake_agent: list[UserInput]) -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=TIMEOUT_SEC).run()
    assert not at.exception
    at.text_input[0].input("화곡동")
    at.button[0].click().run()
    assert not at.exception

    # 세션 값으로 넘어간 입력: 보증금은 원 단위 정수, 나이·소득은 구간 키
    sent = fake_agent[0]
    assert sent.region.endswith("화곡동")
    assert sent.deposit_won == app.DEPOSIT_DEFAULT_MANWON * app.WON_PER_MANWON
    assert sent.age_band in app.AGE_BANDS and sent.income_band in app.INCOME_BANDS

    page = " ".join(m.value for m in at.markdown)
    assert "재검토 권고" in page and "87.5%" in page
    assert "가상 청년 월세 지원" in page
    assert [c.label for c in at.checkbox] == FAKE_REPORT["checklist"]
    assert {m.value for m in at.metric} == {"2억 4,000만 원", "2억 1,000만 원"}


def test_app_stops_without_api_key(fake_agent: list[UserInput], monkeypatch: pytest.MonkeyPatch) -> None:
    # 빈 값으로 두면 load_dotenv가 .env의 실제 키로 덮어쓰지 않는다 (override=False).
    monkeypatch.setenv("GEMINI_API_KEY", "")
    at = AppTest.from_file(APP_PATH, default_timeout=TIMEOUT_SEC).run()
    at.button[0].click().run()
    assert not fake_agent
    assert any("GEMINI_API_KEY" in e.value for e in at.error)

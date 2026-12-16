# -*- coding: utf-8 -*-
"""
스탁론 RMS 종목 리스크 실시간 심사 대시보드 v3.3 (모바일·외부접속 최적화 + 조회종목 직접대상 기사 정밀필터)
- 반영 기준:
  1) [2025.01 관계기관 합동] 상장폐지 제도 개선방안 (2026~2029 시총/매출 단계별 상향, 2회 연속 감사의견 미달 즉시상폐,
     해소 시 실질심사, 분할재상장 존속법인 심사, 형식·실질 병행심사 및 개선기간/심의단계 축소)
  2) [2026.12] 스탁론 리스크관리 방안 (100% 상품 시총 1,000억↑, 3단계 심사체계: 절대불가 8개 / 허용요건(담보·인출) /
     담당자판단 8개 중 3개↑ 불가 / 개인별 한도 0·3·6억)
  3) [KRX 한국거래소 상장규정] 코스피(제47·48·49조) / 코스닥(제53·54·56조) 관리종목 편입 및 상장폐지 실질심사 분류기준
     + 2026.02/05 개혁방안(동전주 1,000원↓, 반기 완전자본잠식, 1년 누적벌점 10점↑, 하반기 시총 상향 및 2026.12 이익면제 참고)
- 실시간 파싱 출처:
  * 네이버증권: 시세, 업종, 전일 시가총액(전일종가×상장주식수), 전일종가, 5일평균거래량·거래대금, 10일이평선·변동성, PER, 12M FWD PER, 연간/분기 재무
  * Open DART: 5개년 사업보고서 정밀 재무(매출·영업이익·법인세차감전손익·순이익·자본금·자본총계·자본잠식률),
               최근 2개년 감사의견 연속 미달 여부, 관리/환기/상폐/분할 공시, 최대주주 담보·변경, 전환사채(CB), 최근 2년 벌점·소송
  * 중요이슈 뉴스: 네이버증권 종목뉴스 + 구글뉴스 RSS(intitle) 실시간 파싱 (본문 단순언급·시황묶음·타사비교 제외, 조회종목 직접대상 기사만 엄선)

실행 방법:
  python -m pip install streamlit requests beautifulsoup4 pandas openpyxl lxml plotly gspread google-auth
  python -m streamlit run rms_dashboard_2026-v9.py --server.address 0.0.0.0 --server.port 8501
"""

import io
import os
import re
import json
import time
import zipfile
import datetime
import html
import warnings
import urllib.parse
import email.utils
import xml.etree.ElementTree as ET

import requests
import pandas as pd
import numpy as np
from bs4 import BeautifulSoup
import streamlit as st
import plotly.graph_objects as go

try:
    import gspread
    from google.oauth2.service_account import Credentials
    HAS_GSPREAD = True
except ImportError:
    HAS_GSPREAD = False

warnings.filterwarnings("ignore")

# ==============================================================================
# 페이지 설정 및 커스텀 CSS
# ==============================================================================
st.set_page_config(
    page_title="스탁론 RMS · 상장폐지제도 통합 실시간 심사 대시보드 (2026.12)",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="auto",
)

st.markdown("""
<style>
    /* 상단 메인 배너 (라이트·다크모드 공통 고대비) */
    .main-banner {
        background: linear-gradient(135deg, #0F2544 0%, #1E3A5F 55%, #2B5B6C 100%);
        padding: 20px 26px;
        border-radius: 12px;
        border: 1px solid rgba(148, 163, 184, 0.25);
        color: #FFFFFF;
        margin-bottom: 16px;
        box-shadow: 0 4px 12px rgba(15, 37, 68, 0.18);
    }
    .main-banner h1 {
        margin: 0;
        font-size: 1.55rem;
        font-weight: 800;
        color: #FFFFFF !important;
        letter-spacing: -0.02em;
    }
    .main-banner p {
        margin: 6px 0 0 0;
        font-size: 0.88rem;
        color: #E2ECF7 !important;
    }

    /* 최종 판정 배너 (반투명 틴트 + 테마 자동 텍스트 색상 -> 라이트/다크 모두 선명) */
    .verdict-reject {
        background-color: rgba(220, 38, 38, 0.13);
        border: 1px solid rgba(239, 68, 68, 0.42);
        border-left: 6px solid #EF4444;
        padding: 16px 20px;
        border-radius: 10px;
        margin-bottom: 14px;
        color: var(--text-color);
    }
    .verdict-caution {
        background-color: rgba(217, 119, 6, 0.14);
        border: 1px solid rgba(245, 158, 11, 0.44);
        border-left: 6px solid #F59E0B;
        padding: 16px 20px;
        border-radius: 10px;
        margin-bottom: 14px;
        color: var(--text-color);
    }
    .verdict-pass {
        background-color: rgba(22, 163, 74, 0.13);
        border: 1px solid rgba(34, 197, 94, 0.42);
        border-left: 6px solid #22C55E;
        padding: 16px 20px;
        border-radius: 10px;
        margin-bottom: 14px;
        color: var(--text-color);
    }
    .verdict-title {
        font-size: 1.38rem;
        font-weight: 800;
        color: var(--text-color);
    }
    .verdict-meta {
        font-size: 1.0rem;
        font-weight: 600;
        color: var(--text-color);
        opacity: 0.82;
        margin-left: 6px;
    }
    .verdict-sub {
        margin-top: 8px;
        font-size: 0.90rem;
        color: var(--text-color);
        opacity: 0.92;
        line-height: 1.55;
    }

    /* 섹션 제목 (다크모드 시 밝은 텍스트로 자동 전환) */
    .sec-hdr {
        font-size: 1.12rem;
        font-weight: 800;
        color: var(--text-color);
        border-bottom: 2px solid rgba(59, 130, 246, 0.55);
        padding-bottom: 6px;
        margin-top: 22px;
        margin-bottom: 12px;
    }

    /* 상태 배지 (배경·글자·테두리 명시적 고대비) */
    .pill-red {
        background-color: #FEE2E2; color: #991B1B !important; border: 1px solid #FCA5A5;
        padding: 4px 11px; border-radius: 14px; font-weight: 700; font-size: 0.83rem; display: inline-block;
    }
    .pill-amber {
        background-color: #FEF3C7; color: #92400E !important; border: 1px solid #FCD34D;
        padding: 4px 11px; border-radius: 14px; font-weight: 700; font-size: 0.83rem; display: inline-block;
    }
    .pill-green {
        background-color: #DCFCE7; color: #166534 !important; border: 1px solid #86EFAC;
        padding: 4px 11px; border-radius: 14px; font-weight: 700; font-size: 0.83rem; display: inline-block;
    }
    .pill-navy {
        background-color: #E0E7FF; color: #1E3A8A !important; border: 1px solid #A5B4FC;
        padding: 4px 11px; border-radius: 14px; font-weight: 700; font-size: 0.83rem; display: inline-block;
    }
    .pill-purple {
        background-color: #F3E8FF; color: #6B21A8 !important; border: 1px solid #D8B4FE;
        padding: 4px 11px; border-radius: 14px; font-weight: 700; font-size: 0.83rem; display: inline-block;
    }

    /* KPI 지표 카드 (다크모드 흰 글씨 가시성 문제 해결: Streamlit 테마 변수 적용) */
    div[data-testid="stMetric"] {
        background-color: var(--secondary-background-color);
        border: 1px solid rgba(148, 163, 184, 0.32);
        padding: 10px 14px;
        border-radius: 8px;
    }
    div[data-testid="stMetric"] [data-testid="stMetricLabel"],
    div[data-testid="stMetric"] [data-testid="stMetricLabel"] p,
    div[data-testid="stMetric"] [data-testid="stMetricValue"] {
        color: var(--text-color) !important;
    }

    /* 상단 빠른 검색 카드 (모바일·PC 공통) */
    .quick-search-hint {
        font-size: 0.82rem;
        color: var(--text-color);
        opacity: 0.78;
        margin-top: -6px;
        margin-bottom: 10px;
    }

    /* 모바일 반응형 최적화 (스마트폰·태블릿 외부 접속 시 가독성/터치 최적화) */
    @media (max-width: 768px) {
        .block-container {
            padding-top: 1.2rem !important;
            padding-left: 0.75rem !important;
            padding-right: 0.75rem !important;
            padding-bottom: 2.5rem !important;
        }
        .main-banner {
            padding: 14px 16px !important;
            border-radius: 10px !important;
        }
        .main-banner h1 {
            font-size: 1.15rem !important;
            line-height: 1.35 !important;
        }
        .main-banner p {
            font-size: 0.78rem !important;
            line-height: 1.4 !important;
        }
        .verdict-reject, .verdict-caution, .verdict-pass {
            padding: 12px 14px !important;
        }
        .verdict-title {
            font-size: 1.15rem !important;
        }
        .verdict-meta {
            font-size: 0.85rem !important;
            display: block !important;
            margin-left: 0 !important;
            margin-top: 2px !important;
        }
        .verdict-sub {
            font-size: 0.82rem !important;
            line-height: 1.6 !important;
        }
        .sec-hdr {
            font-size: 1.0rem !important;
            margin-top: 16px !important;
        }
        .pill-red, .pill-amber, .pill-green, .pill-navy, .pill-purple {
            font-size: 0.75rem !important;
            padding: 3px 8px !important;
            margin-top: 4px !important;
        }
        div[data-testid="stMetric"] {
            padding: 8px 10px !important;
        }
        div[data-testid="stMetric"] [data-testid="stMetricValue"] {
            font-size: 1.15rem !important;
        }
        button[kind="primary"], button[kind="secondary"] {
            min-height: 42px !important;
        }
    }
</style>
""", unsafe_allow_html=True)

# ==============================================================================
# 상수 및 제도 기준표
# ==============================================================================
def get_secret_or_env(key, default=""):
    """Streamlit Cloud Secrets 또는 환경변수에서 안전하게 설정값 로드"""
    try:
        if key in st.secrets:
            return st.secrets[key]
    except Exception:
        pass
    return os.environ.get(key, default)


DEFAULT_DART_KEY = str(get_secret_or_env("DART_API_KEY", "7425bf30e1b98876dd10756d330f90b183973553"))
DEFAULT_GSHEET_URL = str(get_secret_or_env("DEFAULT_GSHEET_URL", ""))
APP_ACCESS_PASSWORD = str(get_secret_or_env("APP_PASSWORD", "")).strip()

# [2025.01 상장폐지 제도 개선방안] 2026~2029 연도별 시가총액·매출액 강화 기준 (단위: 억원)
DELISTING_SCHEDULE = {
    "코스피": [
        {"연도": "2026년 (현행시행)", "year": 2026, "mcap": 200, "rev": 50,  "rev_exempt_mcap": None},
        {"연도": "2027년 (2단계)",    "year": 2027, "mcap": 300, "rev": 100, "rev_exempt_mcap": 1000},
        {"연도": "2028년 (3단계)",    "year": 2028, "mcap": 500, "rev": 200, "rev_exempt_mcap": 1000},
        {"연도": "2029년 (최종완성)", "year": 2029, "mcap": 500, "rev": 300, "rev_exempt_mcap": 1000},
    ],
    "코스닥": [
        {"연도": "2026년 (현행시행)", "year": 2026, "mcap": 150, "rev": 30,  "rev_exempt_mcap": None},
        {"연도": "2027년 (2단계)",    "year": 2027, "mcap": 200, "rev": 50,  "rev_exempt_mcap": 600},
        {"연도": "2028년 (3단계)",    "year": 2028, "mcap": 300, "rev": 75,  "rev_exempt_mcap": 600},
        {"연도": "2029년 (최종완성)", "year": 2029, "mcap": 300, "rev": 100, "rev_exempt_mcap": 600},
    ],
}

# 절차 효율화 기준표 ('25.3월/'25.7월 시행)
PROCEDURE_RULES = {
    "코스피": {
        "형식_심의": "1심 (상장공시위)", "형식_개선": "최대 1년 (기존 2년→축소)",
        "실질_심의": "2심 (기심위→상공위)", "실질_개선": "최대 2년 (1+1년, 기존 4년→축소)",
    },
    "코스닥": {
        "형식_심의": "1심 (기업심사위)", "형식_개선": "최대 1년 (현행 유지)",
        "실질_심의": "2심 (기존 3심→축소)", "실질_개선": "최대 1.5년 (기존 2년→축소)",
    },
}

# 주가변동 중요이슈 기사 자동 분류 사전 (우선순위순)
ISSUE_NEWS_RULES = [
    {
        "category": "횡령·배임·압수수색·수사",
        "severity": "🔴 고위험",
        "rank": 1,
        "keywords": [
            "횡령", "배임", "압수수색", "압색", "검찰", "구속", "구속영장", "기소", "불구속기소",
            "형사고발", "고발", "수사", "분식회계", "회계부정", "주가조작", "시세조종",
            "미공개정보", "불공정거래", "작전세력", "금감원 조사", "세무조사", "추징금",
        ],
    },
    {
        "category": "상폐·관리·감사의견·회생",
        "severity": "🔴 고위험",
        "rank": 2,
        "keywords": [
            "상장폐지", "상폐", "거래정지", "매매거래정지", "관리종목", "투자주의환기", "환기종목",
            "감사의견", "의견거절", "감사의견 한정", "감사의견 부적정", "비적정", "자본잠식",
            "완전자본잠식", "부도", "회생절차", "법정관리", "워크아웃", "파산", "기한이익상실",
            "실질심사", "상장적격성", "정리매매",
        ],
    },
    {
        "category": "소송·분쟁·제재·벌점",
        "severity": "🟠 주의",
        "rank": 3,
        "keywords": [
            "소송", "피소", "손해배상", "가압류", "가처분", "경영권 분쟁", "경영권분쟁",
            "특허소송", "특허분쟁", "집단소송", "과징금", "과태료", "행정처분",
            "영업정지", "업무정지", "제재", "불성실공시", "벌점", "리콜", "공정위",
        ],
    },
    {
        "category": "임상시험·바이오·인허가",
        "severity": "🟣 변동성",
        "rank": 4,
        "keywords": [
            "임상시험", "임상", "임상1상", "임상2상", "임상3상", "임상중단", "임상실패", "임상지연",
            "FDA", "식약처", "품목허가", "허가취소", "승인거절", "보완요구", "CRL",
            "기술수출", "기술반환", "권리반환", "라이선스", "계약해지", "신약",
        ],
    },
    {
        "category": "자금조달·오버행·실적충격",
        "severity": "🟡 참고",
        "rank": 5,
        "keywords": [
            "전환사채", "유상증자", "무상감자", "감자", "최대주주 변경", "최대주주변경",
            "반대매매", "담보권 실행", "주식담보", "오버행", "어닝쇼크",
            "적자전환", "적자지속", "공장화재", "가동중단", "생산중단",
        ],
    },
]

API_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://m.stock.naver.com/",
}

PC_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://finance.naver.com/",
}


# ==============================================================================
# 유틸리티 함수
# ==============================================================================
def parse_number(val):
    if val is None:
        return np.nan
    if isinstance(val, (int, float)):
        return float(val) if not np.isnan(val) else np.nan
    s = str(val).strip()
    if s in ("", "-", "N/A", "nan", "None", "null", "완전잠식", "적자지속"):
        return np.nan
    s = re.sub(r"[^0-9.\-]", "", s)
    if s in ("", "-", "."):
        return np.nan
    try:
        return float(s)
    except ValueError:
        return np.nan


def parse_korean_amount_eok(val_text):
    """다양한 시가총액/금액 표기('337조 2,927억원', '337조 2,927', '4,520억', '4,520')를 억원 단위로 정확 변환"""
    if val_text is None:
        return np.nan
    if isinstance(val_text, (int, float)):
        if np.isnan(val_text):
            return np.nan
        return round(val_text / 1e8, 1) if val_text >= 1e9 else round(float(val_text), 1)

    s = re.sub(r"\s+", " ", str(val_text)).replace(",", "").strip()
    if not s or s in ("-", "N/A", "nan", "None"):
        return np.nan

    jo_m = re.search(r"([0-9.]+)\s*조", s)
    if jo_m:
        jo = float(jo_m.group(1)) * 10000.0
        after_jo = s[jo_m.end():]
        eok_m = re.search(r"([0-9.]+)\s*억?", after_jo)
        eok = float(eok_m.group(1)) if eok_m else 0.0
        return round(jo + eok, 1)

    eok_m = re.search(r"([0-9.]+)\s*억", s)
    if eok_m:
        return round(float(eok_m.group(1)), 1)

    baekman_m = re.search(r"([0-9.]+)\s*백만", s)
    if baekman_m:
        return round(float(baekman_m.group(1)) / 100.0, 1)

    num = parse_number(s)
    if pd.isna(num):
        return np.nan
    if "원" in s and num >= 1e7:
        return round(num / 1e8, 1)
    return round(num, 1)


def decode_naver_html(resp):
    """네이버증권 PC 페이지(CP949/EUC-KR) 한글 깨짐 방지 디코더"""
    raw = resp.content
    for enc in ("cp949", "euc-kr", "utf-8"):
        try:
            txt = raw.decode(enc)
            if any(k in txt for k in ("시가총액", "상장주식수", "전일", "종목")):
                return txt
        except Exception:
            continue
    return raw.decode("cp949", errors="ignore")


def compute_prev_market_cap(info):
    """전일 시가총액(억원) 3단계 산출: 1) 전일종가×상장주식수  2) 현재시총×(전일종가/현재가)  3) 네이버시총"""
    prev_close = info.get("전일종가", np.nan)
    cur_price = info.get("현재가", np.nan)
    shares = info.get("상장주식수", np.nan)
    cur_mcap = info.get("현재시가총액_억원", np.nan)

    if pd.notna(prev_close) and prev_close > 0 and pd.notna(shares) and shares > 0:
        info["전일시가총액_억원"] = round((prev_close * shares) / 1e8, 1)
        info["전일시가총액_산출기준"] = "전일종가×상장주식수"
    elif (
        pd.notna(cur_mcap) and cur_mcap > 0
        and pd.notna(prev_close) and prev_close > 0
        and pd.notna(cur_price) and cur_price > 0
    ):
        info["전일시가총액_억원"] = round(cur_mcap * (prev_close / cur_price), 1)
        info["전일시가총액_산출기준"] = "현재시총×(전일종가/현재가)"
    elif pd.notna(cur_mcap) and cur_mcap > 0:
        info["전일시가총액_억원"] = round(cur_mcap, 1)
        info["전일시가총액_산출기준"] = "네이버 시가총액(보조)"

    info["시가총액_억원"] = info["전일시가총액_억원"]
    return info


def format_ymd(ymd):
    d = re.sub(r"[^0-9]", "", str(ymd or ""))
    if len(d) >= 8:
        return f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    return str(ymd or "")


def fmt_num(val, suffix="", dec=0):
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return "-"
    if dec == 0:
        return f"{val:,.0f}{suffix}"
    return f"{val:,.{dec}f}{suffix}"


def style_status_rows(df, status_col):
    """
    판정/상태 컬럼이 '통과'·'정상'이 아닌 행을 라이트/다크모드 모두 잘 보이는
    연한 강조색(반투명 RGBA)으로 하이라이트
    """
    if df is None or df.empty or status_col not in df.columns:
        return df

    df_clean = df.reset_index(drop=True)

    def _row_style(row):
        val = str(row[status_col]).strip()
        # '통과', '정상', '안전', '허용 가능', '허용요건 충족', '해당없음', '일반'은 기본 배경 유지
        normal_tokens = ("통과", "정상", "안전", "허용 가능", "허용요건 충족", "해당없음", "일반")
        if any(tok in val for tok in normal_tokens) and not any(
            bad in val for bad in ("불가", "미충족", "미달", "위험", "저촉", "해당 (")
        ):
            return [""] * len(row)

        # '급등(충족) / 급락(충족)'처럼 모두 충족이고 미충족이 없는 경우 기본 배경 유지
        if "충족" in val and "미충족" not in val:
            return [""] * len(row)

        # 단순 제도 안내/절차 행(예: 1심/2심, K-OTC)은 기본 배경 유지
        if any(info_tok in val for info_tok in ("1심", "2심", "K-OTC")):
            return [""] * len(row)

        # 0) 확인불가(데이터 미확인) -> 연한 슬레이트 강조 ('불가' 오매칭 방지)
        if "확인불가" in val:
            css = "background-color: rgba(148, 163, 184, 0.16);"
        # 1) 고위험 · 불가 · 저촉 · 미충족 -> 연한 레드 강조
        elif any(k in val for k in ("🔴", "❌", "⛔", "🚨", "불가", "미충족", "저촉", "즉시상폐", "완전자본잠식", "편입위험", "편입·", "지정/편입", "실질심사", "고위험")):
            css = "background-color: rgba(239, 68, 68, 0.18); font-weight: 600;"
        # 2) 임상·바이오 변동성 -> 연한 퍼플 강조
        elif any(k in val for k in ("🟣", "변동성")):
            css = "background-color: rgba(168, 85, 247, 0.17); font-weight: 600;"
        # 3) 주의 · 경계 · 해당 · 미달 · 참고 -> 연한 앰버 강조
        elif any(k in val for k in ("🟠", "⚠️", "🟡", "🔵", "주의", "경계", "해당", "미달", "이력", "점검", "참고", "지정키워드")):
            css = "background-color: rgba(245, 158, 11, 0.18); font-weight: 600;"
        # 4) 기타 비정상 판정 -> 연한 슬레이트 강조
        else:
            css = "background-color: rgba(148, 163, 184, 0.16);"

        return [css] * len(row)

    return df_clean.style.apply(_row_style, axis=1)


# ==============================================================================
# 1. DART 고유번호 매핑 및 종목 검색
# ==============================================================================
@st.cache_data(ttl=86400, show_spinner=False)
def load_dart_corp_maps(api_key):
    if not api_key or len(api_key.strip()) < 20:
        return {}, {}, {}
    url = "https://opendart.fss.or.kr/api/corpCode.xml"
    try:
        r = requests.get(url, params={"crtfc_key": api_key.strip()}, timeout=25)
        if r.status_code != 200 or not r.content.startswith(b"PK"):
            return {}, {}, {}
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            xml_bytes = zf.read(zf.namelist()[0])
        root = ET.fromstring(xml_bytes)
        code_to_corp, name_to_code, code_to_name = {}, {}, {}
        for item in root.findall("list"):
            sc = (item.findtext("stock_code") or "").strip()
            cc = (item.findtext("corp_code") or "").strip()
            nm = (item.findtext("corp_name") or "").strip()
            if len(sc) == 6 and cc:
                code_to_corp[sc] = cc.zfill(8)
                code_to_name[sc] = nm
                name_to_code[nm.upper()] = sc
        return code_to_corp, name_to_code, code_to_name
    except Exception:
        return {}, {}, {}


def search_stock_candidates(query, dart_name_to_code, dart_code_to_name):
    q = str(query).strip()
    if not q:
        return []
    if re.fullmatch(r"[0-9A-Za-z]{6}", q) and q[0].isdigit():
        name = dart_code_to_name.get(q.upper(), q.upper())
        return [{"code": q.upper(), "name": name, "market": ""}]

    results, seen = [], set()
    try:
        r = requests.get(
            "https://ac.stock.naver.com/ac",
            params={"q": q, "target": "stock"},
            headers=API_HEADERS,
            timeout=6,
        )
        if r.status_code == 200:
            for it in r.json().get("items", []):
                if it.get("nationCode") == "KOR":
                    code = str(it.get("code", "")).strip()
                    name = str(it.get("name", "")).strip()
                    mkt = str(it.get("typeName", "")).strip()
                    if code and code not in seen:
                        seen.add(code)
                        results.append({"code": code, "name": name, "market": mkt})
    except Exception:
        pass

    if not results and dart_name_to_code:
        q_up = q.upper()
        for nm, sc in dart_name_to_code.items():
            if q_up in nm and sc not in seen:
                seen.add(sc)
                results.append({"code": sc, "name": dart_code_to_name.get(sc, nm), "market": ""})
                if len(results) >= 15:
                    break
    return results


# ==============================================================================
# 2. 네이버증권 실시간 파싱
# ==============================================================================
@st.cache_data(ttl=300, show_spinner=False)
def fetch_naver_all(code):
    session = requests.Session()
    info = {
        "종목코드": code,
        "종목명": "",
        "시장구분": "",
        "업종": "-",
        "현재가": np.nan,
        "전일종가": np.nan,
        "액면가": np.nan,
        "상장주식수": np.nan,
        "현재시가총액_억원": np.nan,
        "전일시가총액_억원": np.nan,
        "시가총액_억원": np.nan,
        "전일시가총액_산출기준": "",
        "5일평균거래량": np.nan,
        "전일거래대금_억원": np.nan,
        "5일평균거래대금_억원": np.nan,
        "PER": np.nan,
        "FWD_PER_12M": np.nan,
        "PBR": np.nan,
        "10일이평선": np.nan,
        "최근10일최대등락률": np.nan,
        "최근15일_1000원미만일수": 0,
        "월환산거래회전율_pct": np.nan,
        "네이버상태배지": [],
        "annual_df": pd.DataFrame(),
        "quarter_df": pd.DataFrame(),
        "price_history": pd.DataFrame(),
    }

    try:
        rb = session.get(f"https://m.stock.naver.com/api/stock/{code}/basic", headers=API_HEADERS, timeout=8)
        if rb.status_code == 200:
            bd = rb.json()
            info["종목명"] = str(bd.get("stockName") or "").strip()
            ex = bd.get("stockExchangeType") or {}
            mkt_name = str(ex.get("nameKor") or bd.get("marketName") or "").strip()
            if "코스닥" in mkt_name or "KOSDAQ" in str(ex.get("nameEng", "")).upper():
                info["시장구분"] = "코스닥"
            elif "코스피" in mkt_name or "KOSPI" in str(ex.get("nameEng", "")).upper():
                info["시장구분"] = "코스피"
            else:
                info["시장구분"] = mkt_name or "코스피"

            cur_p = parse_number(bd.get("closePrice"))
            diff_p = parse_number(bd.get("compareToPreviousClosePrice"))
            comp_code = str((bd.get("compareToPreviousPrice") or {}).get("code", ""))
            info["현재가"] = cur_p
            if pd.notna(cur_p) and pd.notna(diff_p):
                if comp_code in ("1", "2"):
                    info["전일종가"] = cur_p - abs(diff_p)
                elif comp_code in ("4", "5"):
                    info["전일종가"] = cur_p + abs(diff_p)
                elif comp_code == "3":
                    info["전일종가"] = cur_p

            for k_flag, label in [
                ("tradeStopType", "거래정지"),
                ("managementFlag", "관리종목"),
                ("investmentAttentionFlag", "투자주의환기"),
            ]:
                val = bd.get(k_flag)
                if isinstance(val, dict) and val.get("code") not in (None, "", "0", "NONE", "NORMAL"):
                    info["네이버상태배지"].append(val.get("text") or label)
                elif val in (True, "Y", "1"):
                    info["네이버상태배지"].append(label)
    except Exception:
        pass

    try:
        ri = session.get(f"https://m.stock.naver.com/api/stock/{code}/integration", headers=API_HEADERS, timeout=8)
        if ri.status_code == 200:
            idata = ri.json()
            if not info["종목명"]:
                info["종목명"] = str(idata.get("stockName") or "").strip()
            ind = idata.get("industryCompareInfo") or []
            if isinstance(ind, list) and ind:
                sec = ind[0].get("industryName") or ind[0].get("sectorName")
                if sec:
                    info["업종"] = str(sec).strip()
            if info["업종"] == "-" and idata.get("sectorName"):
                info["업종"] = str(idata.get("sectorName")).strip()

            for item in idata.get("totalInfos", []):
                ck = str(item.get("code", "")).strip()
                k = str(item.get("key", "")).strip()
                v = str(item.get("value", "")).strip()
                if ck == "lastClosePrice" or k in ("전일", "전일종가"):
                    prev_v = parse_number(v)
                    if pd.notna(prev_v) and prev_v > 0:
                        info["전일종가"] = prev_v
                elif ck in ("marketValue", "marketValueHangeul") or (
                    ("시총" in k or "시가총액" in k) and "순위" not in k
                ):
                    mval = parse_korean_amount_eok(v)
                    if pd.notna(mval) and mval > 0:
                        info["현재시가총액_억원"] = mval
                elif ck in ("listedStockCount", "stockTotalCount") or "상장주식" in k or "발행주식" in k:
                    scnt = parse_number(v)
                    if pd.notna(scnt) and scnt > 0:
                        info["상장주식수"] = scnt
                elif ck == "parValue" or "액면가" in k:
                    m = re.search(r"([0-9,]+)", v)
                    if m:
                        info["액면가"] = parse_number(m.group(1))
                elif ck == "per" or k == "PER":
                    info["PER"] = parse_number(v)
                elif ck in ("cnsPer", "fwdPer") or k in ("추정PER", "12M PER", "FWD PER"):
                    info["FWD_PER_12M"] = parse_number(v)
                elif ck == "pbr" or k == "PBR":
                    info["PBR"] = parse_number(v)
                elif ck == "accumulatedTradingValue" or k == "거래대금":
                    info["전일거래대금_억원"] = round(parse_number(v) / 100.0, 1) if "백만" in v else parse_korean_amount_eok(v)
    except Exception:
        pass

    # 일봉 fchart XML -> 5일평균거래량, 거래대금, 10일이평선, 10일최대등락률
    try:
        rf = session.get(
            f"https://fchart.stock.naver.com/sise.nhn?symbol={code}&timeframe=day&count=15&requestType=0",
            headers=PC_HEADERS,
            timeout=8,
        )
        if rf.status_code == 200 and "<item" in rf.text:
            root = ET.fromstring(rf.text)
            rows = []
            for it in root.findall(".//item"):
                parts = it.attrib.get("data", "").split("|")
                if len(parts) >= 6:
                    rows.append({
                        "일자": format_ymd(parts[0]),
                        "시가": parse_number(parts[1]),
                        "고가": parse_number(parts[2]),
                        "저가": parse_number(parts[3]),
                        "종가": parse_number(parts[4]),
                        "거래량": parse_number(parts[5]),
                    })
            if rows:
                ph = pd.DataFrame(rows)
                ph["거래대금_억원"] = (ph["종가"] * ph["거래량"]) / 1e8
                ph["등락률_pct"] = ph["종가"].pct_change() * 100.0
                info["price_history"] = ph

                today_fmt = datetime.datetime.now().strftime("%Y-%m-%d")
                closed_ph = ph[ph["일자"] < today_fmt] if len(ph) > 1 and ph.iloc[-1]["일자"] == today_fmt else ph

                if pd.isna(info["전일종가"]) and not closed_ph.empty:
                    info["전일종가"] = closed_ph.iloc[-1]["종가"]
                if pd.isna(info["현재가"]) and not ph.empty:
                    info["현재가"] = ph.iloc[-1]["종가"]

                last5 = closed_ph.tail(5)
                if not last5.empty:
                    info["5일평균거래량"] = round(last5["거래량"].mean(), 0)
                    info["5일평균거래대금_억원"] = round(last5["거래대금_억원"].mean(), 1)
                    info["전일거래대금_억원"] = round(last5.iloc[-1]["거래대금_억원"], 1)

                last10 = ph.tail(10)
                if not last10.empty:
                    info["10일이평선"] = round(last10["종가"].mean(), 0)
                    max_chg = last10["등락률_pct"].abs().max()
                    if pd.notna(max_chg):
                        info["최근10일최대등락률"] = round(max_chg, 2)
                info["최근15일_1000원미만일수"] = int((ph["종가"] < 1000.0).sum())
    except Exception:
        pass

    # PC 네이버증권 메인 HTML 보완 (CP949 명시 디코딩 + em#_market_sum 직접 추출)
    try:
        rp = session.get(f"https://finance.naver.com/item/main.naver?code={code}", headers=PC_HEADERS, timeout=8)
        html_txt = decode_naver_html(rp)
        soup = BeautifulSoup(html_txt, "html.parser")

        if info["업종"] == "-":
            sec_a = soup.select_one("h4.h_sub.sub_tit7 a")
            if sec_a:
                info["업종"] = sec_a.get_text(strip=True)
        if pd.isna(info["PER"]):
            per_em = soup.select_one("em#_per")
            if per_em:
                info["PER"] = parse_number(per_em.get_text())
        if pd.isna(info["FWD_PER_12M"]):
            cns_per = soup.select_one("em#_cns_per")
            if cns_per:
                info["FWD_PER_12M"] = parse_number(cns_per.get_text())
        if not info["시장구분"]:
            if soup.select_one("img.kosdaq"):
                info["시장구분"] = "코스닥"
            elif soup.select_one("img.kospi"):
                info["시장구분"] = "코스피"

        if pd.isna(info["전일종가"]):
            exday = soup.select_one("table.no_info td.first span.blind")
            if exday:
                info["전일종가"] = parse_number(exday.get_text())

        # 시가총액 ID 직접 추출 (em#_market_sum -> 억원 단위)
        if pd.isna(info["현재시가총액_억원"]):
            msum_em = soup.select_one("em#_market_sum")
            if msum_em:
                mval = parse_korean_amount_eok(msum_em.get_text(" ", strip=True))
                if pd.notna(mval) and mval > 0:
                    info["현재시가총액_억원"] = mval

        aside = soup.select_one("div#tab_con1")
        if aside:
            for tr in aside.select("tr"):
                th, td = tr.select_one("th"), tr.select_one("td")
                if not th or not td:
                    continue
                lbl = re.sub(r"\s+", "", th.get_text(strip=True))
                txt = td.get_text(" ", strip=True)
                if "시가총액" in lbl and "순위" not in lbl and pd.isna(info["현재시가총액_억원"]):
                    mval = parse_korean_amount_eok(txt)
                    if pd.notna(mval) and mval > 0:
                        info["현재시가총액_억원"] = mval
                elif "상장주식수" in lbl and pd.isna(info["상장주식수"]):
                    scnt = parse_number(txt)
                    if pd.notna(scnt) and scnt > 0:
                        info["상장주식수"] = scnt
                elif "액면가" in lbl and pd.isna(info["액면가"]):
                    m_par = re.search(r"([0-9,]+)\s*원", txt)
                    if m_par:
                        info["액면가"] = parse_number(m_par.group(1))

        wc = soup.select_one("div.wrap_company")
        if wc:
            wc_txt = wc.get_text(" ", strip=True)
            for kw in ("관리종목", "투자주의환기", "거래정지", "정리매매", "투자경고", "투자위험"):
                if kw in wc_txt and kw not in info["네이버상태배지"]:
                    info["네이버상태배지"].append(kw)
    except Exception:
        pass

    # 보조 수집 1: 네이버 시세 상세(sise.naver)에서 상장주식수·시가총액·전일종가 보완
    if pd.isna(info["상장주식수"]) or pd.isna(info["현재시가총액_억원"]) or pd.isna(info["전일종가"]):
        try:
            rs = session.get(f"https://finance.naver.com/item/sise.naver?code={code}", headers=PC_HEADERS, timeout=8)
            s_soup = BeautifulSoup(decode_naver_html(rs), "html.parser")
            if pd.isna(info["현재시가총액_억원"]):
                ms = s_soup.select_one("#_sise_market_sum")
                if ms:
                    mval = parse_korean_amount_eok(ms.get_text(" ", strip=True))
                    if pd.notna(mval) and mval > 0:
                        info["현재시가총액_억원"] = mval
            for tr in s_soup.select("table.type2 tr"):
                cells = tr.find_all(["th", "td"])
                for idx_c in range(0, len(cells) - 1, 2):
                    lbl = re.sub(r"\s+", "", cells[idx_c].get_text(strip=True))
                    val_txt = cells[idx_c + 1].get_text(" ", strip=True)
                    if "상장주식수" in lbl and pd.isna(info["상장주식수"]):
                        scnt = parse_number(val_txt)
                        if pd.notna(scnt) and scnt > 0:
                            info["상장주식수"] = scnt
                    elif "전일가" in lbl and pd.isna(info["전일종가"]):
                        pv = parse_number(val_txt)
                        if pd.notna(pv) and pv > 0:
                            info["전일종가"] = pv
                    elif "시가총액" in lbl and "순위" not in lbl and pd.isna(info["현재시가총액_억원"]):
                        mval = parse_korean_amount_eok(val_txt)
                        if pd.notna(mval) and mval > 0:
                            info["현재시가총액_억원"] = mval
        except Exception:
            pass

    # 보조 수집 2: 네이버 실시간 polling API에서 전일종가(pcv)·현재가(nv) 보완
    if pd.isna(info["전일종가"]) or pd.isna(info["현재가"]):
        try:
            rpol = session.get(
                f"https://polling.finance.naver.com/api/realtime?query=SERVICE_ITEM:{code}",
                headers=PC_HEADERS,
                timeout=6,
            )
            if rpol.status_code == 200:
                areas = (rpol.json().get("result") or {}).get("areas") or []
                for area in areas:
                    for d_it in area.get("datas") or []:
                        if pd.isna(info["전일종가"]) and d_it.get("pcv"):
                            info["전일종가"] = parse_number(d_it.get("pcv"))
                        if pd.isna(info["현재가"]) and d_it.get("nv"):
                            info["현재가"] = parse_number(d_it.get("nv"))
        except Exception:
            pass

    compute_prev_market_cap(info)
    if pd.notna(info["5일평균거래량"]) and pd.notna(info["상장주식수"]) and info["상장주식수"] > 0:
        info["월환산거래회전율_pct"] = round(((info["5일평균거래량"] * 20.0) / info["상장주식수"]) * 100.0, 2)

    def parse_naver_fin(endpoint):
        try:
            r = session.get(f"https://m.stock.naver.com/api/stock/{code}/finance/{endpoint}", headers=API_HEADERS, timeout=8)
            if r.status_code != 200:
                return pd.DataFrame()
            fi = r.json().get("financeInfo") or {}
            tr_list = fi.get("trTitleList") or []
            row_list = fi.get("rowList") or []
            if not tr_list or not row_list:
                return pd.DataFrame()
            col_keys = [c.get("key") for c in tr_list]
            col_titles = [str(c.get("title", "")).strip() for c in tr_list]
            records = {}
            for row in row_list:
                metric = str(row.get("title", "")).strip()
                cmap = row.get("columns") or {}
                records[metric] = [parse_number((cmap.get(k) or {}).get("value")) for k in col_keys]
            return pd.DataFrame(records, index=col_titles).T
        except Exception:
            return pd.DataFrame()

    info["annual_df"] = parse_naver_fin("annual")
    info["quarter_df"] = parse_naver_fin("quarter")
    return info


# ==============================================================================
# 3. Open DART 실시간 파싱 (5년 정밀재무 + 2개년 감사의견 연속성 + 분할/관리/환기/상폐 + CB + 벌점/소송)
# ==============================================================================
def dart_get_json(session, url, params):
    for attempt in range(2):
        try:
            r = session.get(url, params=params, timeout=10)
            if r.status_code != 200:
                return None
            data = r.json()
            if str(data.get("status", "")) == "020" and attempt == 0:
                time.sleep(2.0)
                continue
            return data
        except Exception:
            return None
    return None


@st.cache_data(ttl=600, show_spinner=False)
def fetch_dart_all(code, corp_code, api_key):
    session = requests.Session()
    out = {
        "dart_ok": False,
        "fin_5y_df": pd.DataFrame(),
        "감사의견_이력": [],            # [(연도, 의견, 비적정여부), ...]
        "감사의견": "확인불가",
        "감사의견_비적정": False,
        "감사의견_2연속미달": False,     # 2025.07 제도개선: 2회 연속 미달 즉시상폐
        "감사의견_해소후실질심사주의": False,  # 전년도 미달 -> 올해 적정 해소 시 실질심사 사유
        "관리종목여부": "정상",
        "관리종목해제일": "",
        "투자환기여부": "정상",
        "상장폐지위험": "정상",
        "분할재상장이력": [],           # 2025.07 제도개선: 분할재상장 존속법인 심사
        "반기_자본총계_억원": np.nan,
        "반기_자본금_억원": np.nan,
        "반기_자본잠식률": np.nan,
        "반기_완전자본잠식": False,      # 2026.06 시행: 반기 기준 완전자본잠식 요건
        "반기_기준시점": "",
        "정기보고서미제출_공시": [],
        "회계위반_공시": [],
        "영업정지_공시": [],
        "지배구조분산_공시": [],
        "회생파산부도_공시": [],
        "최대주주변경횟수_1년": 0,
        "최대주주담보현황": [],
        "dart_상장주식수": np.nan,
        "cb_df": pd.DataFrame(),
        "cb_total_eok": 0.0,
        "벌점공시목록_2년": [],
        "추정벌점합계": 0.0,
        "소송횡령배임목록_2년": [],
        "횡령배임최근발생일": "",
        "위험공시전체": [],
    }

    if not api_key or not corp_code:
        return out

    out["dart_ok"] = True
    today = datetime.datetime.now()
    end_de = today.strftime("%Y%m%d")
    bgn_1y = (today - datetime.timedelta(days=365)).strftime("%Y%m%d")
    bgn_2y = (today - datetime.timedelta(days=730)).strftime("%Y%m%d")
    bgn_3y = (today - datetime.timedelta(days=1095)).strftime("%Y%m%d")

    # 1) 최근 5개년 사업보고서 전체 재무제표 (fnlttSinglAcntAll.json)
    cur_yr = today.year
    years_to_try = [cur_yr - 1, cur_yr - 2, cur_yr - 3, cur_yr - 4, cur_yr - 5]
    yearly_fin = {}

    for yr in years_to_try:
        found_yr = None
        for fs_div in ("CFS", "OFS"):
            data = dart_get_json(
                session,
                "https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json",
                {
                    "crtfc_key": api_key.strip(),
                    "corp_code": corp_code,
                    "bsns_year": str(yr),
                    "reprt_code": "11011",
                    "fs_div": fs_div,
                },
            )
            if data and str(data.get("status", "")) == "000" and data.get("list"):
                found_yr = (fs_div, data["list"])
                break

        if not found_yr:
            continue

        fs_div, rows = found_yr
        rec = {
            "매출액": np.nan, "영업이익": np.nan, "법인세차감전손익": np.nan, "당기순이익": np.nan,
            "자산총계": np.nan, "부채총계": np.nan, "자본총계": np.nan, "자본금": np.nan,
        }

        for it in rows:
            sj = str(it.get("sj_div", "")).upper()
            aid = str(it.get("account_id", "")).strip()
            anm = re.sub(r"\s+", "", str(it.get("account_nm", "")))
            amt = parse_number(it.get("thstrm_amount"))
            if pd.isna(amt):
                continue
            amt_eok = round(amt / 1e8, 1)

            if sj in ("IS", "CIS"):
                if pd.isna(rec["매출액"]) and (
                    aid in ("ifrs-full_Revenue", "ifrs_Revenue") or anm in ("매출액", "수익(매출액)", "영업수익")
                ):
                    rec["매출액"] = amt_eok
                elif pd.isna(rec["영업이익"]) and (
                    aid in ("dart_OperatingIncomeLoss",) or anm in ("영업이익", "영업이익(손실)", "영업손익")
                ):
                    rec["영업이익"] = amt_eok
                elif pd.isna(rec["법인세차감전손익"]) and (
                    aid in ("ifrs-full_ProfitLossBeforeTax", "ifrs_ProfitLossBeforeTax")
                    or "법인세비용차감전" in anm or "법인세차감전" in anm
                ):
                    rec["법인세차감전손익"] = amt_eok
                elif pd.isna(rec["당기순이익"]) and (
                    aid in ("ifrs-full_ProfitLoss", "ifrs_ProfitLoss")
                    or anm in ("당기순이익", "당기순이익(손실)", "연결당기순이익")
                ):
                    rec["당기순이익"] = amt_eok
            elif sj == "BS":
                if pd.isna(rec["자산총계"]) and (aid in ("ifrs-full_Assets", "ifrs_Assets") or anm == "자산총계"):
                    rec["자산총계"] = amt_eok
                elif pd.isna(rec["부채총계"]) and (aid in ("ifrs-full_Liabilities", "ifrs_Liabilities") or anm == "부채총계"):
                    rec["부채총계"] = amt_eok
                elif pd.isna(rec["자본총계"]) and (aid in ("ifrs-full_Equity", "ifrs_Equity") or anm == "자본총계"):
                    rec["자본총계"] = amt_eok
                elif pd.isna(rec["자본금"]) and (
                    aid in ("ifrs-full_IssuedCapital", "ifrs_IssuedCapital") or anm in ("자본금", "납입자본금")
                ):
                    rec["자본금"] = amt_eok

        rec["부채비율(%)"] = (
            round((rec["부채총계"] / rec["자본총계"]) * 100.0, 1)
            if pd.notna(rec["부채총계"]) and pd.notna(rec["자본총계"]) and rec["자본총계"] > 0
            else np.nan
        )

        if pd.notna(rec["자본금"]) and rec["자본금"] > 0 and pd.notna(rec["자본총계"]):
            if rec["자본총계"] <= 0:
                rec["자본잠식률(%)"] = 100.0
            elif rec["자본총계"] < rec["자본금"]:
                rec["자본잠식률(%)"] = round(((rec["자본금"] - rec["자본총계"]) / rec["자본금"]) * 100.0, 1)
            else:
                rec["자본잠식률(%)"] = 0.0
        else:
            rec["자본잠식률(%)"] = np.nan

        yearly_fin[f"{yr}.12({fs_div})"] = rec

    if yearly_fin:
        cols_sorted = sorted(yearly_fin.keys())
        out["fin_5y_df"] = pd.DataFrame({c: yearly_fin[c] for c in cols_sorted})

    # 1-2) 반기보고서(11012) 자본총계·자본금 조회 -> 2026.06 시행 '반기 기준 완전자본잠식' 점검
    for hy_yr in (cur_yr, cur_yr - 1):
        hy_found = False
        for fs_div in ("CFS", "OFS"):
            hy_data = dart_get_json(
                session,
                "https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json",
                {
                    "crtfc_key": api_key.strip(),
                    "corp_code": corp_code,
                    "bsns_year": str(hy_yr),
                    "reprt_code": "11012",
                    "fs_div": fs_div,
                },
            )
            if hy_data and str(hy_data.get("status", "")) == "000" and hy_data.get("list"):
                hy_eq, hy_cap = np.nan, np.nan
                for it in hy_data["list"]:
                    if str(it.get("sj_div", "")).upper() != "BS":
                        continue
                    aid = str(it.get("account_id", "")).strip()
                    anm = re.sub(r"\s+", "", str(it.get("account_nm", "")))
                    amt = parse_number(it.get("thstrm_amount"))
                    if pd.isna(amt):
                        continue
                    if pd.isna(hy_eq) and (aid in ("ifrs-full_Equity", "ifrs_Equity") or anm == "자본총계"):
                        hy_eq = round(amt / 1e8, 1)
                    elif pd.isna(hy_cap) and (aid in ("ifrs-full_IssuedCapital", "ifrs_IssuedCapital") or anm in ("자본금", "납입자본금")):
                        hy_cap = round(amt / 1e8, 1)
                if pd.notna(hy_eq):
                    out["반기_자본총계_억원"] = hy_eq
                    out["반기_자본금_억원"] = hy_cap
                    out["반기_기준시점"] = f"{hy_yr}.06({fs_div})"
                    if pd.notna(hy_cap) and hy_cap > 0:
                        if hy_eq <= 0:
                            out["반기_자본잠식률"] = 100.0
                            out["반기_완전자본잠식"] = True
                        elif hy_eq < hy_cap:
                            out["반기_자본잠식률"] = round(((hy_cap - hy_eq) / hy_cap) * 100.0, 1)
                        else:
                            out["반기_자본잠식률"] = 0.0
                    elif hy_eq <= 0:
                        out["반기_자본잠식률"] = 100.0
                        out["반기_완전자본잠식"] = True
                    hy_found = True
                    break
        if hy_found:
            break

    # 2) 최근 2개 사업연도 감사의견 연속성 점검 (2025.07 강화 요건: 2회 연속 미달 즉시 상폐 / 해소 시 실질심사)
    for yr in (cur_yr - 1, cur_yr - 2, cur_yr - 3):
        op_data = dart_get_json(
            session,
            "https://opendart.fss.or.kr/api/accnutAdtorNmNdAdtOpinion.json",
            {
                "crtfc_key": api_key.strip(),
                "corp_code": corp_code,
                "bsns_year": str(yr),
                "reprt_code": "11011",
            },
        )
        if op_data and str(op_data.get("status", "")) == "000" and op_data.get("list"):
            raw_op = str(op_data["list"][0].get("adt_opinion", "")).strip()
            if raw_op:
                is_bad = any(k in raw_op for k in ("한정", "부적정", "거절", "비적정"))
                out["감사의견_이력"].append((yr, raw_op, is_bad))
                if len(out["감사의견_이력"]) >= 2:
                    break

    if out["감사의견_이력"]:
        yr0, op0, bad0 = out["감사의견_이력"][0]
        out["감사의견"] = f"{op0} ({yr0}결산)"
        out["감사의견_비적정"] = bad0
        if len(out["감사의견_이력"]) >= 2:
            yr1, op1, bad1 = out["감사의견_이력"][1]
            if bad0 and bad1:
                out["감사의견_2연속미달"] = True
                out["감사의견"] = f"{op0}({yr0}) / {op1}({yr1}) [2연속 미달!]"
            elif (not bad0) and bad1:
                out["감사의견_해소후실질심사주의"] = True
                out["감사의견"] = f"{op0}({yr0}) ← {op1}({yr1}) [해소·실질심사주의]"

    # 3) 최근 2년 전체 공시 검색 (list.json)
    all_discs = []
    page_no, total_page = 1, 1
    while page_no <= total_page and page_no <= 4:
        ldata = dart_get_json(
            session,
            "https://opendart.fss.or.kr/api/list.json",
            {
                "crtfc_key": api_key.strip(),
                "corp_code": corp_code,
                "bgn_de": bgn_2y,
                "end_de": end_de,
                "page_no": page_no,
                "page_count": 100,
            },
        )
        if not ldata or str(ldata.get("status", "")) != "000":
            break
        total_page = int(ldata.get("total_page", 1))
        all_discs.extend(ldata.get("list", []))
        page_no += 1

    mgmt_desig_dt, mgmt_release_dt = "", ""
    hwan_desig_dt, hwan_release_dt = "", ""
    delist_hits = []
    owner_change_dates = set()
    embezzle_latest_dt = ""

    for item in all_discs:
        rnm = str(item.get("report_nm", "")).strip()
        rdt_raw = str(item.get("rcept_dt", "")).strip()
        rdt = format_ymd(rdt_raw)
        rno = str(item.get("rcept_no", "")).strip()
        link = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rno}" if rno else ""
        clean_rnm = re.sub(r"\s+", "", rnm)

        if ("감사" in clean_rnm or "의견" in clean_rnm) and any(
            k in clean_rnm for k in ("비적정", "의견거절", "부적정", "한정", "범위제한")
        ):
            out["감사의견_비적정"] = True
            if out["감사의견"] == "확인불가":
                out["감사의견"] = f"비적정 공시포착 ({rdt})"
            out["위험공시전체"].append({"구분": "감사의견비적정", "접수일": rdt, "보고서명": rnm, "링크": link})

        if "관리종목" in clean_rnm:
            if "해제" in clean_rnm:
                if rdt_raw > mgmt_release_dt:
                    mgmt_release_dt = rdt_raw
            elif any(k in clean_rnm for k in ("지정", "사유발생")):
                if rdt_raw > mgmt_desig_dt:
                    mgmt_desig_dt = rdt_raw
                out["위험공시전체"].append({"구분": "관리종목지정", "접수일": rdt, "보고서명": rnm, "링크": link})

        if "투자주의환기" in clean_rnm or "환기종목" in clean_rnm:
            if "해제" in clean_rnm:
                if rdt_raw > hwan_release_dt:
                    hwan_release_dt = rdt_raw
            else:
                if rdt_raw > hwan_desig_dt:
                    hwan_desig_dt = rdt_raw
                out["위험공시전체"].append({"구분": "투자환기종목", "접수일": rdt, "보고서명": rnm, "링크": link})

        if any(k in clean_rnm for k in ("상장적격성실질심사", "상장폐지사유발생", "상장폐지결정", "개선기간부여", "개선계획")):
            delist_hits.append(f"[{rdt}] {rnm}")
            out["위험공시전체"].append({"구분": "상장폐지/실질심사", "접수일": rdt, "보고서명": rnm, "링크": link})

        # 분할재상장(인적분할) 이력 체크
        if any(k in clean_rnm for k in ("회사분할결정", "분할재상장", "인적분할")):
            out["분할재상장이력"].append({"접수일": rdt, "보고서명": rnm, "링크": link})

        if "최대주주변경" in clean_rnm and "수반" not in clean_rnm and rdt_raw >= bgn_1y:
            if "[기재정정]" not in rnm:
                owner_change_dates.add(rdt_raw)
            out["최대주주담보현황"].append({"유형": "최대주주변경", "접수일": rdt, "보고서명": rnm, "링크": link})
        elif any(k in clean_rnm for k in ("최대주주변경을수반하는주식담보", "주식담보제공", "담보권실행")):
            out["최대주주담보현황"].append({"유형": "주식담보제공", "접수일": rdt, "보고서명": rnm, "링크": link})

        if any(k in clean_rnm for k in ("불성실공시법인", "공시위반", "벌점")):
            if "미지정" not in clean_rnm and "예고" not in clean_rnm:
                pt_m = re.search(r"([0-9.]+)\s*점", rnm)
                pts = float(pt_m.group(1)) if pt_m else np.nan
                if pd.notna(pts):
                    out["추정벌점합계"] += pts
                out["벌점공시목록_2년"].append({"접수일": rdt, "보고서명": rnm, "추출벌점": pts, "링크": link})
                out["위험공시전체"].append({"구분": "불성실공시/벌점", "접수일": rdt, "보고서명": rnm, "링크": link})
            else:
                out["벌점공시목록_2년"].append({"접수일": rdt, "보고서명": rnm, "추출벌점": np.nan, "링크": link})

        if any(k in clean_rnm for k in ("소송등의제기", "소송등의판결", "횡령", "배임", "회생절차", "파산신청")):
            out["소송횡령배임목록_2년"].append({"접수일": rdt, "보고서명": rnm, "링크": link})
            if any(k in clean_rnm for k in ("횡령", "배임")):
                if rdt_raw > embezzle_latest_dt:
                    embezzle_latest_dt = rdt_raw
                out["위험공시전체"].append({"구분": "횡령/배임", "접수일": rdt, "보고서명": rnm, "링크": link})
            elif any(k in clean_rnm for k in ("회생", "파산")):
                out["회생파산부도_공시"].append({"접수일": rdt, "보고서명": rnm, "링크": link})
                out["위험공시전체"].append({"구분": "회생/파산", "접수일": rdt, "보고서명": rnm, "링크": link})

        # KRX 관리종목·실질심사 추가 공시 탐지 (정기보고서 미제출/지연, 회계위반, 영업정지, 부도, 지배구조·주식분산)
        if any(k in clean_rnm for k in ("보고서미제출", "감사보고서제출지연", "제출기한연장", "정기보고서제출지연")):
            out["정기보고서미제출_공시"].append({"접수일": rdt, "보고서명": rnm, "링크": link})
            out["위험공시전체"].append({"구분": "보고서미제출/지연", "접수일": rdt, "보고서명": rnm, "링크": link})

        if any(k in clean_rnm for k in ("회계처리기준위반", "증권선물위원회", "회계감리", "분식회계")):
            out["회계위반_공시"].append({"접수일": rdt, "보고서명": rnm, "링크": link})
            out["위험공시전체"].append({"구분": "회계처리기준위반", "접수일": rdt, "보고서명": rnm, "링크": link})

        if any(k in clean_rnm for k in ("영업정지", "주된영업의정지", "생산중단")):
            out["영업정지_공시"].append({"접수일": rdt, "보고서명": rnm, "링크": link})
            out["위험공시전체"].append({"구분": "영업정지/생산중단", "접수일": rdt, "보고서명": rnm, "링크": link})

        if any(k in clean_rnm for k in ("부도발생", "당좌거래정지", "기한이익상실")):
            out["회생파산부도_공시"].append({"접수일": rdt, "보고서명": rnm, "링크": link})
            out["위험공시전체"].append({"구분": "부도/기한이익상실", "접수일": rdt, "보고서명": rnm, "링크": link})

        if any(k in clean_rnm for k in ("사외이사수미달", "감사위원회미구성", "주식분산미달", "소액주주미달")):
            out["지배구조분산_공시"].append({"접수일": rdt, "보고서명": rnm, "링크": link})
            out["위험공시전체"].append({"구분": "지배구조/주식분산", "접수일": rdt, "보고서명": rnm, "링크": link})

    out["최대주주변경횟수_1년"] = len(owner_change_dates)
    out["횡령배임최근발생일"] = format_ymd(embezzle_latest_dt) if embezzle_latest_dt else ""
    out["관리종목해제일"] = format_ymd(mgmt_release_dt) if mgmt_release_dt else ""

    if mgmt_desig_dt and mgmt_desig_dt >= mgmt_release_dt:
        out["관리종목여부"] = f"관리종목 지정 ({format_ymd(mgmt_desig_dt)})"
    elif mgmt_release_dt:
        out["관리종목여부"] = f"지정 해제 ({format_ymd(mgmt_release_dt)})"

    if hwan_desig_dt and hwan_desig_dt >= hwan_release_dt:
        out["투자환기여부"] = f"투자주의환기 지정 ({format_ymd(hwan_desig_dt)})"
    elif hwan_release_dt:
        out["투자환기여부"] = f"환기 해제 ({format_ymd(hwan_release_dt)})"

    if delist_hits:
        out["상장폐지위험"] = f"위험 ({len(delist_hits)}건 포착)"

    # 4) 전환사채(CB) 발행결정 (최근 3년)
    cb_data = dart_get_json(
        session,
        "https://opendart.fss.or.kr/api/cvbdIsDecsn.json",
        {
            "crtfc_key": api_key.strip(),
            "corp_code": corp_code,
            "bgn_de": bgn_3y,
            "end_de": end_de,
        },
    )
    if cb_data and str(cb_data.get("status", "")) == "000":
        raw_list = cb_data.get("list", [])
        dedup = {}
        for item in raw_list:
            key = (item.get("bd_tm") or "").strip() or (item.get("bddd") or "").strip() or item.get("rcept_no", "")
            rno = str(item.get("rcept_no", ""))
            if key not in dedup or rno > str(dedup[key].get("rcept_no", "")):
                dedup[key] = item

        cb_rows, total_won = [], 0.0
        for _, item in sorted(dedup.items(), key=lambda x: str(x[1].get("rcept_no", ""))):
            mtd_digits = re.sub(r"[^0-9]", "", str(item.get("bd_mtd", "")))[:8]
            if mtd_digits and mtd_digits < end_de:
                continue
            face_won = parse_number(item.get("bd_fta"))
            if pd.isna(face_won) or face_won <= 0:
                continue
            total_won += face_won
            rno = str(item.get("rcept_no", ""))
            cb_rows.append({
                "사채회차": (item.get("bd_tm") or "회차미상").strip(),
                "발행규모(억원)": round(face_won / 1e8, 2),
                "전환가액(원)": parse_number(item.get("cv_prc")),
                "전환주식수(주)": parse_number(item.get("cvisstk_cnt")),
                "주식총수대비(%)": parse_number(item.get("cvisstk_tisstk_vs")),
                "이사회결의일": (item.get("bddd") or "").strip(),
                "사채만기일": (item.get("bd_mtd") or "").strip(),
                "공시링크": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rno}" if rno else "",
            })

        if cb_rows:
            out["cb_df"] = pd.DataFrame(cb_rows)
            out["cb_total_eok"] = round(total_won / 1e8, 1)

    # 5) DART 주식의 총수 현황 (stockTotqySttus.json) -> 네이버 상장주식수 누락 시 보완용
    is_pref_code = bool(re.search(r"[5789KLM]$", str(code).upper()))
    for yr in (cur_yr, cur_yr - 1):
        found_sh = False
        for rpt_cd in ("11014", "11012", "11013", "11011"):  # 3분기 -> 반기 -> 1분기 -> 사업보고서
            st_data = dart_get_json(
                session,
                "https://opendart.fss.or.kr/api/stockTotqySttus.json",
                {
                    "crtfc_key": api_key.strip(),
                    "corp_code": corp_code,
                    "bsns_year": str(yr),
                    "reprt_code": rpt_cd,
                },
            )
            if st_data and str(st_data.get("status", "")) == "000" and st_data.get("list"):
                target_se = "우선주" if is_pref_code else "보통주"
                for row_s in st_data["list"]:
                    se = str(row_s.get("se", "")).strip()
                    if target_se in se:
                        sh_cnt = parse_number(row_s.get("istc_totqy"))
                        if pd.notna(sh_cnt) and sh_cnt > 0:
                            out["dart_상장주식수"] = sh_cnt
                            found_sh = True
                            break
                if found_sh:
                    break
        if found_sh:
            break

    return out



# ==============================================================================
# 3.5 주가변동 중요이슈 최근 기사 실시간 파싱 (조회종목 직접대상 기사 정밀필터)
#     - 본문 단순언급·시황묶음·3개사↑ 나열·타사비교(관련주/협력사/출신 등) 전면 제외
#     - 기사 제목에서 조회종목이 단독 주체 또는 직접 대상(검찰/금감원/식약처/소송 피소 등)인
#       기사만 선별하고, 이슈 키워드도 제목 기준으로 정밀 매칭
# ==============================================================================
ROUNDUP_NOISE_PATTERNS = re.compile(
    r"마감시황|장중시황|개장시황|증시요약|증시브리핑|종목브리핑|장마감\s*후\s*주요\s*공시|"
    r"주요\s*공시|오늘의\s*공시|특징주\s*모음|이\s*시각\s*특징주|상승률\s*상위|하락률\s*상위|"
    r"급등주\s*TOP|인기검색종목|코스피·코스닥|테마주\s*강세|관련주\s*강세|관련주\s*급등|"
    r"관련주\s*급락|관련주\s*들썩|수혜주\s*부각|종목\s*총정리|증시\s*캘린더"
)

# 조회종목이 직접 대상이 아니라 타사 기사에서 비교·파생 언급되는 패턴
TANGENTIAL_AFTER_NAME = (
    "출신", "관련주", "테마주", "테마", "수혜주", "수혜", "협력사", "납품사", "납품",
    "공급사", "파트너사", "경쟁사", "라이벌", "대신", "제치고", "넘본다", "넘어",
    "닮은", "처럼", "효과", "발수혜", "낙수", "투자한", "투자사", "지분보유", "지분매각",
    "주주인", "이은", "이어", "따라", "보다", "대비", "비해",
)
TANGENTIAL_BEFORE_NAME = (
    "제2의", "포스트", "차세대", "한국판", "제3의", "넥스트",
)

# 조회종목이 문장 목적어/대상으로 나오는 고신뢰 주체(당국·기관·이해관계자)
AUTHORITY_ACTORS = (
    "검찰", "경찰", "특검", "금감원", "금융위", "금융감독원", "금융위원회", "증선위",
    "거래소", "한국거래소", "국세청", "공정위", "공정거래위원회", "식약처", "식품의약품안전처",
    "FDA", "EMA", "법원", "대법원", "고법", "지법", "재판부", "소액주주", "주주연대",
    "노조", "노동조합", "채권단", "감사인", "회계법인", "행동주의", "국회",
)

# 조회종목 바로 뒤에 붙을 수 있는 유효한 한국어 조사·종목맥락 어미 (타 기업명 오매칭 방지)
VALID_AFTER_NAME_REGEX = re.compile(
    r"^(?:$|[\s,.\-·/:'\"“”‘’\[\]()<>…!?~]|"
    r"(?:은|는|이|가|을|를|의|에|에서|서|도|과|와|로|으로|발|측|표|행|주|주가|"
    r"본사|사옥|공장|대표|회장|사장|부회장|임원|경영진|최대주주|대주주|오너|노조|"
    r"자회사|계열사|지분|신약|임상|파이프라인|전환사채|유상증자|유증|감자|소송|피소|"
    r"횡령|배임|압수수색|압색|구속|기소|상폐|상장폐지|거래정지|관리종목|감사의견|벌점|"
    r"과징금|영업정지|회생|파산|부도|분식회계|특허|허가|승인|매출|실적|적자|흑자|주가)(?:$|[\s,.\-·/:'\"“”‘’\[\]()<>…!?~가-힣]))"
)

VALID_BEFORE_NAME_REGEX = re.compile(r"(?:^|[\s,.\-·/:'\"“”‘’\[\]()<>…!?~㈜])$")


def clean_stock_name_for_search(stock_name):
    s = re.sub(r"\(주\)|주식회사|㈜|\s+", " ", str(stock_name or "")).strip()
    return s


def strip_headline_tags(title):
    """기사 제목 앞의 [단독], [특징주], (속보) 등 말머리 태그를 제거해 핵심 문장 반환"""
    t = html.unescape(str(title or "")).strip()
    prev = None
    while prev != t:
        prev = t
        t = re.sub(r"^\s*(?:\[[^\]]{1,24}\]|\([^)]{1,18}\)|【[^】]{1,20}】|<[^>]{1,18}>)\s*", "", t).strip()
    return t


def normalize_title_key(title):
    t = html.unescape(str(title or ""))
    t = re.sub(r"\s+[-|]\s+[^-|]{1,25}$", "", t)
    t = re.sub(r"\[[^\]]*\]|\([^)]*\)", "", t)
    t = re.sub(r"[^0-9A-Za-z가-힣]", "", t).lower()
    return t[:28]


def parse_news_datetime(dt_str):
    if not dt_str:
        return None
    s = str(dt_str).strip()
    m_digits = re.fullmatch(r"(\d{4})(\d{2})(\d{2})(\d{2})?(\d{2})?(\d{2})?", s)
    if m_digits:
        y, mo, d = int(m_digits.group(1)), int(m_digits.group(2)), int(m_digits.group(3))
        h = int(m_digits.group(4) or 0)
        mi = int(m_digits.group(5) or 0)
        try:
            return datetime.datetime(y, mo, d, h, mi)
        except ValueError:
            return None
    m_dot = re.search(r"(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})(?:\s+(\d{1,2}):(\d{2}))?", s)
    if m_dot:
        try:
            return datetime.datetime(
                int(m_dot.group(1)), int(m_dot.group(2)), int(m_dot.group(3)),
                int(m_dot.group(4) or 0), int(m_dot.group(5) or 0)
            )
        except ValueError:
            return None
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt is not None:
            if dt.tzinfo is not None:
                dt = dt.astimezone(datetime.timezone(datetime.timedelta(hours=9))).replace(tzinfo=None)
            return dt
    except Exception:
        pass
    return None


def evaluate_article_subject(title, stock_name):
    """
    기사 제목을 분석해 '조회종목 자체를 주체·직접대상으로 한 기사'인지 정밀 판별합니다.
    - 본문에만 종목명이 스쳐 지나간 기사 -> 제외 (제목에 종목명 필수)
    - 타 기업명 부분일치 오탐(예: '세원' 검색 시 '세원정공' 기사) -> 경계검증으로 제외
    - 시황/특징주 모음/3개사 이상 나열 묶음 기사 -> 제외
    - 타사 기사에서 비교·관련주·협력사·출신으로 인용된 기사 -> 제외
    반환값: (is_target: bool, target_label: str, reject_reason: str)
    """
    clean_name = clean_stock_name_for_search(stock_name)
    if not clean_name or clean_name.isdigit():
        return False, "", "종목명없음"

    raw_title = html.unescape(str(title or "")).strip()
    if not raw_title:
        return False, "", "제목없음"

    # 1) 시황/공시모음/테마묶음 기사 원천 제외
    if ROUNDUP_NOISE_PATTERNS.search(raw_title):
        return False, "", "시황·묶음기사"

    core_title = strip_headline_tags(raw_title)
    core_up = core_title.upper()
    name_up = clean_name.upper()
    name_nospace_up = re.sub(r"\s+", "", name_up)

    # 2) 제목 내 종목명 경계 매칭 (부분일치 타 기업명 오탐 차단)
    #    공백이 포함된 종목명(예: '비보존 제약')은 원형과 붙여쓰기 모두 허용
    search_patterns = [re.escape(name_up)]
    if name_nospace_up != name_up:
        search_patterns.append(re.escape(name_nospace_up))

    match_obj = None
    for pat in search_patterns:
        for m in re.finditer(pat, core_up):
            before_ch = core_title[m.start() - 1] if m.start() > 0 else ""
            after_str = core_title[m.end():]
            if not VALID_BEFORE_NAME_REGEX.search(before_ch):
                continue
            if not VALID_AFTER_NAME_REGEX.search(after_str):
                continue
            match_obj = m
            break
        if match_obj is not None:
            break

    if match_obj is None:
        return False, "", "제목미포함(본문단순언급/타사명)"

    pos = match_obj.start()
    before_txt = core_title[:pos].strip()
    after_txt = core_title[match_obj.end():].strip()
    before_ns = re.sub(r"\s+", "", before_txt)
    after_ns = re.sub(r"\s+", "", after_txt)

    # 3) 타사 기사에서의 단순 비교·관련주·협력사·출신 언급 제외
    for bad_pre in TANGENTIAL_BEFORE_NAME:
        if before_ns.endswith(bad_pre):
            return False, "", f"비교인용({bad_pre})"
    for bad_post in TANGENTIAL_AFTER_NAME:
        if after_ns.startswith(bad_post):
            return False, "", f"타사파생언급({bad_post})"

    # 4) 복수 종목 나열/묶음 기사 제외 (예: "A·B·C 등", "A, B, C 등", 3개 이상 중점 나열)
    #    단, "횡령·배임", "상폐·관리" 같은 이슈 키워드 중점과 구분하기 위해 종목명 주변의 나열 구조를 점검
    around_win = core_title[max(0, pos - 24):min(len(core_title), match_obj.end() + 24)]
    # 종목명 바로 앞/뒤에 '·'가 2회 이상 연속 나열되거나 '종목명 등' / 'A·종목명 등' 형태인 경우 제외
    if re.search(r"[^·\s]+·[^·\s]+·[^·\s]+", around_win):
        # 3개 항목이 중점으로 묶인 구간 안에 종목명이 들어가면 묶음기사로 제외
        seg_m = re.search(r"[^,\s]*·[^,\s]*·[^,\s]*", around_win)
        if seg_m and (name_up in seg_m.group(0).upper() or name_nospace_up in seg_m.group(0).upper()):
            return False, "", "복수종목나열"
    if re.search(rf"{re.escape(core_title[match_obj.start():match_obj.end()])}(?:·[^\s,]+)?\s*등(?:\s|$|[0-9]+개)", core_title):
        return False, "", "묶음기사(등)"
    if re.search(r",\s*[^,]{1,12},\s*[^,]{1,12}\s*등", core_title):
        return False, "", "복수종목나열(등)"

    # 5) 주체 / 직접대상 판정
    # 5-1) 제목 최선두(앞 12자 이내)에 조회종목이 등장하고 바로 앞 문장에 다른 주어가 없는 경우 -> 단독주체
    if pos == 0:
        return True, "🎯 단독주체", ""
    if pos <= 12 and not any(sep in before_txt for sep in (",", "…", "···", "·")):
        # 예: "코스닥 상장사 OO바이오, ...", "바이오기업 OO제약, ..."
        return True, "🎯 단독주체", ""

    # 5-2) 당국·기관·법원·이해관계자 등이 조회종목을 대상으로 조치/수사/소송/심사하는 기사 -> 직접대상
    if any(auth in before_txt for auth in AUTHORITY_ACTORS):
        return True, "🎯 직접대상(기관·법적조치)", ""

    # 5-3) 인용문/부제 뒤 또는 타사 소송 상대방으로 직접 지목된 경우
    #      예: "OO, '조회종목' 상대로 100억 손배소", "'경영진 횡령' 조회종목, 거래정지"
    if pos <= 26:
        if any(sep in before_txt for sep in ("'", '"', "‘", "’", "“", "”")):
            return True, "🎯 직접대상", ""
        if re.search(r"상대로|대상으로|피소|본사|대표|회장|경영진|최대주주|임상|신약|거래정지|관리종목|상장폐지|압수수색|횡령|배임", after_txt):
            return True, "🎯 직접대상", ""

    # 그 외 제목 후반부에 부수적으로 언급된 기사는 제외
    return False, "", "주체아님(후반부언급)"


def classify_news_article(title, custom_kws=None):
    """
    기사 '제목'만 기준으로 주가변동 중요이슈 키워드 탐지 및 위험등급 분류
    (본문 꼬리말/관련기사 텍스트로 인한 오탐 원천 차단)
    """
    text_raw = html.unescape(str(title or "")).strip()
    text_upper = text_raw.upper()
    text_nospace = re.sub(r"\s+", "", text_upper)

    matched_cats = []
    matched_kws = []
    best_rank = 99
    best_severity = "⚪ 일반"

    for rule in ISSUE_NEWS_RULES:
        cat_hits = []
        for kw in rule["keywords"]:
            kw_up = kw.upper()
            kw_ns = re.sub(r"\s+", "", kw_up)
            if kw_up.isascii():
                if re.search(rf"(?<![A-Z0-9]){re.escape(kw_up)}(?![A-Z0-9])", text_upper):
                    cat_hits.append(kw)
            else:
                if kw_up in text_upper or kw_ns in text_nospace:
                    cat_hits.append(kw)
        if cat_hits:
            matched_cats.append(rule["category"])
            for h in cat_hits:
                if h not in matched_kws:
                    matched_kws.append(h)
            if rule["rank"] < best_rank:
                best_rank = rule["rank"]
                best_severity = rule["severity"]

    if custom_kws:
        user_hits = []
        for ukw in custom_kws:
            ukw_clean = ukw.strip()
            if not ukw_clean:
                continue
            if ukw_clean.upper() in text_upper or re.sub(r"\s+", "", ukw_clean.upper()) in text_nospace:
                user_hits.append(ukw_clean)
        if user_hits:
            matched_cats.append("사용자지정키워드")
            for h in user_hits:
                if h not in matched_kws:
                    matched_kws.append(h)
            if best_rank > 3:
                best_rank = 3
                best_severity = "🔵 지정키워드"

    return {
        "is_issue": len(matched_cats) > 0,
        "위험등급": best_severity,
        "rank": best_rank,
        "이슈유형": " / ".join(matched_cats) if matched_cats else "일반뉴스",
        "primary_cat": matched_cats[0] if matched_cats else "일반뉴스",
        "탐지키워드": ", ".join(matched_kws[:6]) if matched_kws else "-",
    }


@st.cache_data(ttl=300, show_spinner=False)
def fetch_issue_news(code, stock_name, lookback_days=180, custom_keywords=""):
    """
    네이버증권 종목뉴스 + 구글뉴스 RSS(intitle)에서 '조회종목을 직접 대상으로 한 기사'만
    엄선하여 중요이슈(횡령·압수수색·소송·임상시험·상폐 등)로 분류
    """
    session = requests.Session()
    clean_name = clean_stock_name_for_search(stock_name)
    custom_kws = [k.strip() for k in re.split(r"[,;/]", str(custom_keywords or "")) if k.strip()]

    now_dt = datetime.datetime.now()
    cutoff_dt = now_dt - datetime.timedelta(days=lookback_days)

    raw_articles = []
    naver_cnt = 0
    google_cnt = 0

    # 1) 네이버증권 모바일 종목뉴스 API (최신 최대 100건 스캔)
    for page in (1, 2):
        try:
            r = session.get(
                f"https://m.stock.naver.com/api/news/stock/{code}",
                params={"pageSize": 50, "page": page},
                headers=API_HEADERS,
                timeout=8,
            )
            if r.status_code != 200:
                break
            clusters = r.json()
            if not isinstance(clusters, list) or not clusters:
                break
            for cl in clusters:
                items = cl.get("items") if isinstance(cl, dict) else None
                if not items:
                    items = [cl] if isinstance(cl, dict) else []
                for it in items:
                    title = html.unescape(str(it.get("titleFull") or it.get("title") or "")).strip()
                    if not title:
                        continue
                    office = str(it.get("officeName") or "").strip()
                    dt_obj = parse_news_datetime(it.get("datetime"))
                    oid = str(it.get("officeId") or "").strip()
                    aid = str(it.get("articleId") or "").strip()
                    link = f"https://n.news.naver.com/mnews/article/{oid}/{aid}" if (oid and aid) else ""
                    raw_articles.append({
                        "dt": dt_obj,
                        "보도일": dt_obj.strftime("%Y-%m-%d %H:%M") if dt_obj else "-",
                        "기사제목": title,
                        "언론사": office or "네이버증권",
                        "출처": "네이버증권",
                        "원문링크": link,
                    })
                    naver_cnt += 1
        except Exception:
            break

    # 2) 네이버증권 PC 종목뉴스 HTML 보완
    if naver_cnt < 5:
        for page in (1, 2):
            try:
                rp = session.get(
                    "https://finance.naver.com/item/news_news.naver",
                    params={"code": code, "page": page, "sm": "title_entity_id.basic", "clusterId": ""},
                    headers=PC_HEADERS,
                    timeout=8,
                )
                if rp.status_code != 200:
                    break
                soup = BeautifulSoup(decode_naver_html(rp), "html.parser")
                rows = soup.select("table.type5 tbody tr")
                if not rows:
                    break
                for tr in rows:
                    a_tag = tr.select_one("td.title a")
                    if not a_tag:
                        continue
                    title = html.unescape(a_tag.get_text(" ", strip=True))
                    href = a_tag.get("href", "")
                    link = f"https://finance.naver.com{href}" if href.startswith("/") else href
                    info_td = tr.select_one("td.info")
                    date_td = tr.select_one("td.date")
                    office = info_td.get_text(strip=True) if info_td else "네이버증권"
                    dt_obj = parse_news_datetime(date_td.get_text(strip=True) if date_td else "")
                    raw_articles.append({
                        "dt": dt_obj,
                        "보도일": dt_obj.strftime("%Y-%m-%d %H:%M") if dt_obj else "-",
                        "기사제목": title,
                        "언론사": office,
                        "출처": "네이버증권",
                        "원문링크": link,
                    })
                    naver_cnt += 1
            except Exception:
                break

    # 3) 구글뉴스 RSS — intitle:"종목명" 연산자로 제목에 종목명이 직접 포함된 이슈 기사만 수집
    if clean_name and not clean_name.isdigit():
        rss_queries = [
            f'intitle:"{clean_name}" (횡령 OR 배임 OR 압수수색 OR 검찰 OR 구속 OR 기소 OR 분식회계 OR 주가조작 OR 상장폐지 OR 거래정지 OR 감사의견)',
            f'intitle:"{clean_name}" (소송 OR 피소 OR 가압류 OR 경영권분쟁 OR 임상시험 OR 임상 OR FDA OR 식약처 OR 품목허가 OR 허가취소 OR 계약해지 OR 과징금 OR 영업정지 OR 회생 OR 파산)',
        ]
        if custom_kws:
            joined_custom = " OR ".join(custom_kws[:8])
            rss_queries.append(f'intitle:"{clean_name}" ({joined_custom})')

        for q_str in rss_queries:
            try:
                encoded_q = urllib.parse.quote(q_str)
                rss_url = f"https://news.google.com/rss/search?q={encoded_q}&hl=ko&gl=KR&ceid=KR:ko"
                rg = session.get(rss_url, headers=PC_HEADERS, timeout=8)
                if rg.status_code != 200 or "<item>" not in rg.text:
                    continue
                root = ET.fromstring(rg.content)
                for item in root.findall(".//item")[:40]:
                    raw_title = html.unescape((item.findtext("title") or "").strip())
                    if not raw_title:
                        continue
                    source_el = item.find("source")
                    office = (source_el.text or "").strip() if source_el is not None else ""
                    clean_title = re.sub(r"\s+-\s+" + re.escape(office) + r"$", "", raw_title).strip() if office else raw_title
                    dt_obj = parse_news_datetime(item.findtext("pubDate") or "")
                    link = (item.findtext("link") or "").strip()
                    raw_articles.append({
                        "dt": dt_obj,
                        "보도일": dt_obj.strftime("%Y-%m-%d %H:%M") if dt_obj else "-",
                        "기사제목": clean_title,
                        "언론사": office or "구글뉴스",
                        "출처": "구글뉴스",
                        "원문링크": link,
                    })
                    google_cnt += 1
            except Exception:
                continue

    # 4) 기간 필터 + 조회종목 직접대상 정밀필터 + 중복 제거 + 제목 기준 중요이슈 분류
    dedup_map = {}
    filtered_out_cnt = 0

    for art in raw_articles:
        dt_obj = art["dt"]
        if dt_obj is not None and dt_obj < cutoff_dt:
            continue

        is_target, target_label, _reason = evaluate_article_subject(art["기사제목"], clean_name)
        if not is_target:
            filtered_out_cnt += 1
            continue

        tkey = normalize_title_key(art["기사제목"])
        if not tkey:
            continue

        # 이슈 키워드 역시 제목 기준만 매칭 (본문 꼬리말 오탐 차단)
        cls = classify_news_article(art["기사제목"], custom_kws)
        enriched = {
            "위험등급": cls["위험등급"],
            "대상구분": target_label,
            "이슈유형": cls["이슈유형"],
            "탐지키워드": cls["탐지키워드"],
            "보도일": art["보도일"],
            "기사제목": art["기사제목"],
            "언론사": art["언론사"],
            "출처": art["출처"],
            "원문링크": art["원문링크"],
            "_is_issue": cls["is_issue"],
            "_rank": cls["rank"],
            "_dt_ts": dt_obj.timestamp() if dt_obj else 0.0,
        }

        if tkey not in dedup_map:
            dedup_map[tkey] = enriched
        else:
            prev = dedup_map[tkey]
            if (enriched["_rank"] < prev["_rank"]) or (
                enriched["_rank"] == prev["_rank"] and prev["출처"] != "네이버증권" and enriched["출처"] == "네이버증권"
            ):
                dedup_map[tkey] = enriched

    all_list = list(dedup_map.values())
    all_list.sort(key=lambda x: x["_dt_ts"], reverse=True)

    issue_list = [x for x in all_list if x["_is_issue"]]
    issue_list.sort(key=lambda x: (x["_rank"], -x["_dt_ts"]))

    display_cols = ["위험등급", "대상구분", "이슈유형", "탐지키워드", "보도일", "기사제목", "언론사", "출처", "원문링크"]
    issue_df = pd.DataFrame(issue_list)[display_cols] if issue_list else pd.DataFrame(columns=display_cols)
    all_news_df = pd.DataFrame(all_list)[display_cols] if all_list else pd.DataFrame(columns=display_cols)

    cat_counts = {
        "횡령·배임·압수수색·수사": sum(1 for x in issue_list if "횡령·배임·압수수색·수사" in x["이슈유형"]),
        "상폐·관리·감사의견·회생": sum(1 for x in issue_list if "상폐·관리·감사의견·회생" in x["이슈유형"]),
        "소송·분쟁·제재·벌점": sum(1 for x in issue_list if "소송·분쟁·제재·벌점" in x["이슈유형"]),
        "임상시험·바이오·인허가": sum(1 for x in issue_list if "임상시험·바이오·인허가" in x["이슈유형"]),
        "자금조달·오버행·실적충격": sum(1 for x in issue_list if "자금조달·오버행·실적충격" in x["이슈유형"]),
        "사용자지정키워드": sum(1 for x in issue_list if "사용자지정키워드" in x["이슈유형"]),
    }

    high_risk_cnt = sum(1 for x in issue_list if x["_rank"] in (1, 2))
    caution_cnt = sum(1 for x in issue_list if x["_rank"] == 3)
    bio_vol_cnt = sum(1 for x in issue_list if x["_rank"] == 4)

    return {
        "issue_df": issue_df,
        "all_news_df": all_news_df,
        "total_issue_cnt": len(issue_list),
        "high_risk_cnt": high_risk_cnt,
        "caution_cnt": caution_cnt,
        "bio_vol_cnt": bio_vol_cnt,
        "cat_counts": cat_counts,
        "lookback_days": lookback_days,
        "filtered_out_cnt": filtered_out_cnt,
        "source_stats": {"네이버증권": naver_cnt, "구글뉴스": google_cnt},
        "top_headlines": [f"[{x['보도일'][:10]}][{x['탐지키워드']}] {x['기사제목']}" for x in issue_list[:3]],
    }


# ==============================================================================
# 3.8 한국거래소(KRX) 관리종목 편입 및 상장폐지 실질심사 분류기준 자동 평가 엔진
#     - 근거: 유가증권시장 상장규정(제47·48·49조) / 코스닥시장 상장규정(제53·54·56조)
#     - 최신 반영: 2025.01 상장폐지 개선방안 + 2026.02/05 개혁방안 + 2026.12 이익면제 참고
# ==============================================================================
def evaluate_krx_classification(naver, dart, news_data, params):
    market = "코스닥" if "코스닥" in str(naver.get("시장구분", "")) else "코스피"
    reg_mgmt = "코스닥 상장규정 제53조" if market == "코스닥" else "유가증권 상장규정 제47조"
    reg_subst = "코스닥 상장규정 제56조" if market == "코스닥" else "유가증권 상장규정 제49조"

    mcap = naver.get("전일시가총액_억원", np.nan)
    prev_close = naver.get("전일종가", np.nan)
    turnover_m = naver.get("월환산거래회전율_pct", np.nan)
    low_price_days = int(naver.get("최근15일_1000원미만일수", 0) or 0)
    naver_alerts = " ".join(naver.get("네이버상태배지") or [])

    fin_dart = dart.get("fin_5y_df", pd.DataFrame())
    fin_naver = naver.get("annual_df", pd.DataFrame())

    def _series(row_d, row_n):
        if not fin_dart.empty and row_d in fin_dart.index:
            s = fin_dart.loc[row_d].dropna()
            if not s.empty:
                return s
        if not fin_naver.empty and row_n in fin_naver.index:
            cols = [c for c in fin_naver.columns if "(E)" not in str(c)]
            s = fin_naver.loc[row_n, cols].dropna()
            if not s.empty:
                return s
        return pd.Series(dtype=float)

    rev_s = _series("매출액", "매출액")
    ebt_s = _series("법인세차감전손익", "법인세비용차감전계속사업이익")
    eq_s = _series("자본총계", "자본총계")
    imp_s = _series("자본잠식률(%)", "자본잠식률")

    latest_rev = rev_s.iloc[-1] if not rev_s.empty else np.nan
    latest_ebt = ebt_s.iloc[-1] if not ebt_s.empty else np.nan
    latest_eq = eq_s.iloc[-1] if not eq_s.empty else np.nan
    latest_imp = imp_s.iloc[-1] if not imp_s.empty else np.nan

    hy_imp = dart.get("반기_자본잠식률", np.nan)
    hy_full_imp = bool(dart.get("반기_완전자본잠식", False))
    hy_label = dart.get("반기_기준시점", "")

    eff_penalty = max(float(dart.get("추정벌점합계") or 0.0), float(params.get("manual_penalty", 0.0)))

    # 3년간 법인세비용차감전계속사업손실 (코스닥: 자기자본 50% 초과 & 10억원 이상 손실 2회 이상 + 최근연도 손실)
    ebt_50_cnt_3y = 0
    ebt_recent_loss = pd.notna(latest_ebt) and (latest_ebt < 0)
    if not ebt_s.empty and not eq_s.empty:
        for col in [c for c in ebt_s.index[-3:] if c in eq_s.index]:
            if eq_s[col] > 0 and ebt_s[col] < 0 and abs(ebt_s[col]) >= 10.0 and (abs(ebt_s[col]) / eq_s[col]) > 0.5:
                ebt_50_cnt_3y += 1

    # 최근 2년 연속 자본잠식 50% 이상 / 매출액 미달
    min_rev_thr = 30.0 if market == "코스닥" else 50.0
    rev_2y_fail = len(rev_s) >= 2 and (rev_s.iloc[-1] < min_rev_thr) and (rev_s.iloc[-2] < min_rev_thr)
    imp_2y_50 = len(imp_s) >= 2 and (imp_s.iloc[-1] >= 50.0) and (imp_s.iloc[-2] >= 50.0)

    # 2026 하반기 KRX 시가총액 기준 (코스피 300억 / 코스닥 200억) & 2026.12 이익면제 참고 (세전이익 코스피 30억↑ / 코스닥 10억↑)
    krx_mcap_thr = 200.0 if market == "코스닥" else 300.0
    profit_exempt_thr = 10.0 if market == "코스닥" else 30.0
    profit_exempt_met = pd.notna(latest_ebt) and (latest_ebt >= profit_exempt_thr)

    # ==========================================================================
    # [분류기준 1] 거래소 관리종목 편입 기준 (코스피 제47조 / 코스닥 제53조)
    # ==========================================================================
    mgmt_rows = []

    def add_mgmt(group, item, rule_txt, status, detail):
        mgmt_rows.append({
            "분류군": group,
            "심사항목": item,
            f"거래소 기준 ({market})": rule_txt,
            "판정": status,
            "현재 종목 확인값": detail,
        })

    # 1. 매출액 미달
    if pd.isna(latest_rev):
        st_rev = "⚪ 확인불가"
    elif latest_rev < min_rev_thr:
        st_rev = "🔴 편입위험"
    elif latest_rev < min_rev_thr * 1.5:
        st_rev = "🟠 경계"
    else:
        st_rev = "✅ 정상"
    add_mgmt(
        "재무·성과", "매출액 미달",
        f"연간 매출 {min_rev_thr:.0f}억 미만 ('27년 {'50억' if market=='코스닥' else '100억'}↑ 상향)",
        st_rev,
        f"최근 매출 {fmt_num(latest_rev, '억원', 1)}" + (" [2년연속 미달]" if rev_2y_fail else ""),
    )

    # 2. 자본잠식률 50% 이상 (연간/반기)
    max_imp = np.nanmax([v for v in (latest_imp, hy_imp) if pd.notna(v)]) if (pd.notna(latest_imp) or pd.notna(hy_imp)) else np.nan
    if (pd.notna(max_imp) and max_imp >= 100.0) or hy_full_imp:
        st_imp = "🔴 완전자본잠식"
    elif pd.notna(max_imp) and max_imp >= 50.0:
        st_imp = "🔴 편입위험"
    elif pd.notna(max_imp) and max_imp >= 10.0:
        st_imp = "🟠 주의(10%↑)"
    elif pd.notna(max_imp):
        st_imp = "✅ 정상"
    else:
        st_imp = "⚪ 확인불가"
    imp_det = f"연간 {fmt_num(latest_imp, '%', 1)}" + (f" / 반기({hy_label}) {fmt_num(hy_imp, '%', 1)}" if pd.notna(hy_imp) else "")
    add_mgmt("재무·안정성", "자본잠식률 50% 이상", "사업연도말·반기 자본잠식률 50% 이상 (100% 즉시상폐)", st_imp, imp_det)

    # 3. 법인세비용차감전계속사업손실 (코스닥 전용)
    if market == "코스닥":
        if ebt_50_cnt_3y >= 2 and ebt_recent_loss:
            st_ebt = "🔴 편입위험"
        elif ebt_50_cnt_3y >= 1:
            st_ebt = "🟠 경계(1회발생)"
        elif not ebt_s.empty:
            st_ebt = "✅ 정상"
        else:
            st_ebt = "⚪ 확인불가"
        add_mgmt(
            "재무·성과", "법인세차감전손실 (법차손)",
            "최근 3년 중 2년↑ 자기자본 50%초과·10억↑ 손실 + 최근적자",
            st_ebt,
            f"최근 3년 내 50%초과 손실 {ebt_50_cnt_3y}회 / 최근 세전손익 {fmt_num(latest_ebt, '억원', 1)}",
        )
    else:
        add_mgmt("재무·성과", "법인세차감전손실 (코스닥전용)", "코스피 해당없음 (코스닥 제53조 전용)", "➖ 해당없음", f"최근 세전손익 {fmt_num(latest_ebt, '억원', 1)}")

    # 4. 자기자본 10억원 미만 (코스닥 전용)
    if market == "코스닥":
        if pd.isna(latest_eq):
            st_eq = "⚪ 확인불가"
        elif latest_eq < 10.0:
            st_eq = "🔴 편입위험"
        elif latest_eq < 30.0:
            st_eq = "🟠 경계"
        else:
            st_eq = "✅ 정상"
        add_mgmt("재무·안정성", "자기자본 10억원 미만", "최근 사업연도말 자기자본 10억원 미만", st_eq, f"최근 자본총계 {fmt_num(latest_eq, '억원', 1)}")
    else:
        add_mgmt("재무·안정성", "자기자본 10억원 미만 (코스닥전용)", "코스피 해당없음 (코스닥 제53조 전용)", "➖ 해당없음", f"최근 자본총계 {fmt_num(latest_eq, '억원', 1)}")

    # 5. 시가총액 미달 (2026 하반기: 코스피 300억 / 코스닥 200억, 30거래일 연속)
    if pd.isna(mcap):
        st_mcap = "⚪ 확인불가"
    elif mcap < krx_mcap_thr:
        st_mcap = "🟠 미달(이익면제가능)" if profit_exempt_met else "🔴 편입위험"
    elif mcap < krx_mcap_thr * 1.3:
        st_mcap = "🟠 경계"
    else:
        st_mcap = "✅ 정상"
    mcap_det = f"전일시총 {fmt_num(mcap, '억원', 1)}"
    if pd.notna(mcap) and mcap < krx_mcap_thr:
        mcap_det += f" (세전이익 {fmt_num(latest_ebt,'억',1)} — {'이익요건 충족' if profit_exempt_met else f'면제기준 {profit_exempt_thr:.0f}억 미달'})"
    add_mgmt(
        "시장·주가", "시가총액 미달 (30일 연속)",
        f"2026 하반기 {krx_mcap_thr:.0f}억 미만 30일연속 (세전이익 {profit_exempt_thr:.0f}억↑ 면제참고)",
        st_mcap, mcap_det,
    )

    # 6. 동전주 요건 (주가 1,000원 미만 30거래일 연속 · 2026 신설)
    if pd.isna(prev_close):
        st_penny = "⚪ 확인불가"
    elif prev_close < 1000.0:
        st_penny = "🔴 편입위험"
    elif prev_close <= 1300.0:
        st_penny = "🟠 경계(1,300원↓)"
    else:
        st_penny = "✅ 정상"
    add_mgmt(
        "시장·주가", "동전주 요건 (2026 신설)",
        "종가 1,000원 미만 30매매일 연속 지속",
        st_penny,
        f"전일종가 {fmt_num(prev_close, '원')} (최근 15거래일 중 1,000원 미만 {low_price_days}일)",
    )

    # 7. 거래량 미달 (분기/반기 월평균거래량 1% 미만)
    if pd.isna(turnover_m):
        st_vol = "⚪ 확인불가"
    elif turnover_m < 1.0:
        st_vol = "🔴 편입위험(유동성)"
    elif turnover_m < 2.0:
        st_vol = "🟠 경계"
    else:
        st_vol = "✅ 정상"
    add_mgmt(
        "시장·유동성", "거래량 미달",
        "월평균 거래량이 유동(상장)주식수의 1% 미만",
        st_vol,
        f"월환산 회전율 약 {fmt_num(turnover_m, '%', 2)} (5일평균거래량 {fmt_num(naver.get('5일평균거래량'),'주')})",
    )

    # 8. 정기보고서 미제출 / 감사의견 미달
    has_rpt_delay = len(dart.get("정기보고서미제출_공시") or []) > 0
    if dart.get("감사의견_2연속미달") or dart.get("감사의견_비적정") or has_rpt_delay:
        st_audit = "🔴 편입·상폐위험"
    else:
        st_audit = "✅ 정상"
    add_mgmt(
        "공시·감사", "정기보고서 미제출 / 감사의견 미달",
        "정기보고서 법정기한 미제출 또는 감사의견 한정·부적정·거절",
        st_audit,
        f"감사의견: {dart.get('감사의견','확인불가')} / 보고서지연 공시 {len(dart.get('정기보고서미제출_공시') or [])}건",
    )

    # 9. 불성실공시법인 지정 (벌점 누적)
    if eff_penalty >= 10.0:
        st_pen = "🔴 편입·실질위험"
    elif eff_penalty >= 7.0:
        st_pen = "🟠 경계(7점↑)"
    elif len(dart.get("벌점공시목록_2년") or []) > 0:
        st_pen = "🟠 이력주의"
    else:
        st_pen = "✅ 정상"
    add_mgmt(
        "공시·감사", "불성실공시법인 벌점 누적",
        "최근 1년 누적 벌점 10점↑(2026 강화) / 기존 15점↑",
        st_pen,
        f"적용벌점 {eff_penalty:.1f}점 (최근 2년 관련공시 {len(dart.get('벌점공시목록_2년') or [])}건)",
    )

    # 10. 회생·파산신청 / 지배구조·주식분산 미달 / 현행 관리종목 지정여부
    has_bankrupt = len(dart.get("회생파산부도_공시") or []) > 0
    has_gov = len(dart.get("지배구조분산_공시") or []) > 0
    is_already_mgmt = ("지정" in str(dart.get("관리종목여부", "")) and "해제" not in str(dart.get("관리종목여부", ""))) or ("관리종목" in naver_alerts)
    if is_already_mgmt or has_bankrupt or has_gov:
        st_gov = "🔴 지정/편입위험"
    else:
        st_gov = "✅ 정상"
    add_mgmt(
        "존속·지배구조", "회생·파산 / 지배구조·주식분산 / 기지정",
        "회생·파산신청, 사외이사·감사위 미달, 주식분산 미달, 관리종목 지정",
        st_gov,
        f"관리상태[{dart.get('관리종목여부','정상')}] / 회생·부도 {len(dart.get('회생파산부도_공시') or [])}건 / 지배구조 {len(dart.get('지배구조분산_공시') or [])}건",
    )

    # ==========================================================================
    # [분류기준 2] 거래소 상장폐지 실질심사 기준 (코스피 제49조 / 코스닥 제56조)
    # ==========================================================================
    subst_rows = []

    def add_subst(group, item, rule_txt, status, detail):
        subst_rows.append({
            "분류군": group,
            "실질심사 사유": item,
            f"실질심사 기준 ({market})": rule_txt,
            "판정": status,
            "현재 종목 확인값": detail,
        })

    news_cc = (news_data or {}).get("cat_counts") or {}
    news_crime_cnt = int(news_cc.get("횡령·배임·압수수색·수사", 0))

    # ① 횡령·배임 발생
    has_emb_disc = bool(dart.get("횡령배임최근발생일"))
    if has_emb_disc:
        st_s1 = "🔴 실질심사 사유"
    elif news_crime_cnt > 0:
        st_s1 = "🟠 기사포착(확인필수)"
    else:
        st_s1 = "✅ 정상"
    add_subst(
        "경영투명성", "① 횡령·배임 발생",
        "자기자본 5%(대규모 3%) 이상 또는 임원 10억↑ 횡령·배임 혐의",
        st_s1,
        f"DART 최근발생일: {dart.get('횡령배임최근발생일') or '없음'} / 수사·횡령기사 {news_crime_cnt}건",
    )

    # ② 중대한 회계처리기준 위반 (분식회계)
    has_acct_viol = len(dart.get("회계위반_공시") or []) > 0
    if has_acct_viol:
        st_s2 = "🔴 실질심사 사유"
    else:
        st_s2 = "✅ 정상"
    add_subst(
        "경영투명성", "② 중대한 회계처리기준 위반",
        "증선위 검찰고발·통보 등 중대한 회계처리기준 위반(분식회계)",
        st_s2,
        f"회계위반·감리 공시 {len(dart.get('회계위반_공시') or [])}건",
    )

    # ③ 감사의견 미달 해소 (2025.07 코스피 확대) / 2회 연속 미달(형식적 즉시상폐)
    if dart.get("감사의견_2연속미달"):
        st_s3 = "🔴 즉시상폐(형식)"
    elif dart.get("감사의견_해소후실질심사주의"):
        st_s3 = "🔴 실질심사 사유"
    elif dart.get("감사의견_비적정"):
        st_s3 = "🔴 형식상폐/개선기간"
    else:
        st_s3 = "✅ 정상"
    add_subst(
        "감사·신뢰성", "③ 감사의견 미달 및 해소 (2025.07 강화)",
        "2연속 미달 시 즉시상폐 / 미달 해소 시 실질심사(코스피·코스닥 공통)",
        st_s3,
        f"최근 감사의견 이력: {dart.get('감사의견','확인불가')}",
    )

    # ④ 주된 영업의 정지 / 매출액 미달 (2년 연속)
    has_ops_stop = len(dart.get("영업정지_공시") or []) > 0
    if has_ops_stop or rev_2y_fail:
        st_s4 = "🔴 실질심사 사유"
    elif pd.notna(latest_rev) and latest_rev < min_rev_thr:
        st_s4 = "🟠 1년차 미달"
    else:
        st_s4 = "✅ 정상"
    add_subst(
        "기업계속성", "④ 주된 영업정지 / 매출액 미달 누적",
        "주된 영업 정지 또는 매출액 기준 2년 연속 미달",
        st_s4,
        f"영업정지·생산중단 공시 {len(dart.get('영업정지_공시') or [])}건 / 최근 매출 {fmt_num(latest_rev,'억원',1)}",
    )

    # ⑤ 반기·연간 완전자본잠식(2026 신설) / 자본잠식 50% 2년 연속 / 코스닥 대규모손실
    full_imp_annual = pd.notna(latest_imp) and latest_imp >= 100.0
    if full_imp_annual or hy_full_imp:
        st_s5 = "🔴 완전자본잠식(즉시/실질)"
    elif imp_2y_50 or (market == "코스닥" and ebt_50_cnt_3y >= 2 and ebt_recent_loss):
        st_s5 = "🔴 실질심사 사유"
    elif (pd.notna(latest_imp) and latest_imp >= 50.0) or (pd.notna(hy_imp) and hy_imp >= 50.0):
        st_s5 = "🟠 자본잠식 50%↑(1년차)"
    else:
        st_s5 = "✅ 정상"
    add_subst(
        "재무건전성", "⑤ 완전자본잠식(반기포함) / 대규모손실",
        "연간·반기 완전자본잠식(2026 신설), 자본잠식 50% 2년연속, 코스닥 법차손 누적",
        st_s5,
        f"연간잠식 {fmt_num(latest_imp,'%',1)} / 반기잠식 {fmt_num(hy_imp,'%',1)} / 3년내 법차손 {ebt_50_cnt_3y}회",
    )

    # ⑥ 불성실공시 누적벌점 기준 초과 (2026 강화: 1년 10점 이상)
    if eff_penalty >= 10.0:
        st_s6 = "🔴 실질심사 사유"
    elif eff_penalty >= 7.0:
        st_s6 = "🟠 임계치 근접(7점↑)"
    else:
        st_s6 = "✅ 정상"
    add_subst(
        "공시신뢰성", "⑥ 불성실공시 누적벌점 초과 (2026 강화)",
        "최근 1년 누적 공시벌점 10점 이상 (기존 15점에서 강화)",
        st_s6,
        f"적용벌점 {eff_penalty:.1f}점 (최근 2년 불성실공시 {len(dart.get('벌점공시목록_2년') or [])}건)",
    )

    # ⑦ 관리종목 지정 후 경영권 변동(코스닥) / 분할재상장 존속법인 요건 미달(2025.07 코스피 확대)
    mgmt_and_owner_chg = is_already_mgmt and (dart.get("최대주주변경횟수_1년", 0) >= 1)
    has_spinoff = len(dart.get("분할재상장이력") or []) > 0
    if mgmt_and_owner_chg:
        st_s7 = "🔴 실질심사 사유"
    elif has_spinoff or dart.get("최대주주변경횟수_1년", 0) >= 2:
        st_s7 = "🟠 점검필요"
    else:
        st_s7 = "✅ 정상"
    add_subst(
        "지배구조", "⑦ 관리종목 경영권변동 / 분할재상장 존속법인",
        "관리종목 지정후 경영권 변동(코스닥) / 인적분할 존속법인 최소요건 미달",
        st_s7,
        f"관리상태[{dart.get('관리종목여부','정상')}] / 1년내 최대주주변경 {dart.get('최대주주변경횟수_1년',0)}회 / 분할공시 {len(dart.get('분할재상장이력') or [])}건",
    )

    # ⑧ 상장적격성 실질심사 공시 / 최종부도·회생·파산·거래정지
    has_delist_disc = dart.get("상장폐지위험", "정상") != "정상"
    has_halt = "거래정지" in naver_alerts or "정리매매" in naver_alerts
    if has_delist_disc or has_bankrupt or has_halt:
        st_s8 = "🔴 실질심사/거래정지"
    else:
        st_s8 = "✅ 정상"
    add_subst(
        "투자자보호", "⑧ 상장적격성 실질심사·부도·회생·거래정지",
        "실질심사 대상결정, 최종부도, 회생·파산신청, 매매거래정지 발생",
        st_s8,
        f"상폐공시[{dart.get('상장폐지위험','정상')}] / 회생·부도 {len(dart.get('회생파산부도_공시') or [])}건 / 네이버배지[{naver_alerts or '정상'}]",
    )

    mgmt_df = pd.DataFrame(mgmt_rows)
    subst_df = pd.DataFrame(subst_rows)

    mgmt_red_cnt = int(mgmt_df["판정"].str.startswith("🔴").sum())
    mgmt_warn_cnt = int(mgmt_df["판정"].str.startswith("🟠").sum())
    subst_red_cnt = int(subst_df["판정"].str.startswith("🔴").sum())
    subst_warn_cnt = int(subst_df["판정"].str.startswith("🟠").sum())

    # 종합 거래소 분류등급 결정
    if dart.get("감사의견_2연속미달") or full_imp_annual or hy_full_imp or has_halt:
        krx_grade = "🔴 즉시상폐·거래정지 고위험"
        krx_level = "reject"
    elif subst_red_cnt > 0:
        krx_grade = f"🔴 상장폐지 실질심사 위험 ({subst_red_cnt}건 저촉)"
        krx_level = "reject"
    elif mgmt_red_cnt > 0:
        krx_grade = f"🟠 거래소 관리종목 편입 위험 ({mgmt_red_cnt}건 저촉)"
        krx_level = "caution"
    elif subst_warn_cnt > 0 or mgmt_warn_cnt > 0:
        krx_grade = f"🟡 거래소 기준 경계·모니터링 (경계 {mgmt_warn_cnt + subst_warn_cnt}건)"
        krx_level = "caution"
    else:
        krx_grade = "🟢 거래소 정상 (관리편입·실질심사 사유 미해당)"
        krx_level = "pass"

    return {
        "market": market,
        "reg_mgmt": reg_mgmt,
        "reg_subst": reg_subst,
        "mgmt_df": mgmt_df,
        "subst_df": subst_df,
        "mgmt_red_cnt": mgmt_red_cnt,
        "mgmt_warn_cnt": mgmt_warn_cnt,
        "subst_red_cnt": subst_red_cnt,
        "subst_warn_cnt": subst_warn_cnt,
        "krx_grade": krx_grade,
        "krx_level": krx_level,
    }


# ==============================================================================
# 4. 통합 심사 엔진: [2025.01 상장폐지 제도개선안] + [2026.12 스탁론 리스크관리방안]
# ==============================================================================
def evaluate_integrated_rms(naver, dart, params, news_data=None, krx_cls=None):
    code = naver["종목코드"]
    name = naver["종목명"] or code
    market = "코스닥" if "코스닥" in str(naver["시장구분"]) else "코스피"
    mcap = naver["전일시가총액_억원"]
    vol5 = naver["5일평균거래량"]

    fin_dart = dart["fin_5y_df"]
    fin_naver = naver["annual_df"]

    def get_series(row_d, row_n):
        if not fin_dart.empty and row_d in fin_dart.index:
            s = fin_dart.loc[row_d].dropna()
            if not s.empty:
                return s
        if not fin_naver.empty and row_n in fin_naver.index:
            actual_cols = [c for c in fin_naver.columns if "(E)" not in str(c)]
            s = fin_naver.loc[row_n, actual_cols].dropna()
            if not s.empty:
                return s
        return pd.Series(dtype=float)

    rev_s = get_series("매출액", "매출액")
    op_s = get_series("영업이익", "영업이익")
    ebt_s = get_series("법인세차감전손익", "법인세비용차감전계속사업이익")
    ni_s = get_series("당기순이익", "당기순이익")
    eq_s = get_series("자본총계", "자본총계")
    imp_s = get_series("자본잠식률(%)", "자본잠식률")
    debt_s = get_series("부채비율(%)", "부채비율")

    latest_rev = rev_s.iloc[-1] if not rev_s.empty else np.nan
    latest_op = op_s.iloc[-1] if not op_s.empty else np.nan
    latest_eq = eq_s.iloc[-1] if not eq_s.empty else np.nan
    latest_imp = imp_s.iloc[-1] if not imp_s.empty else np.nan
    latest_debt = debt_s.iloc[-1] if not debt_s.empty else np.nan

    consec_op_loss = 0
    for v in reversed(op_s.values):
        if v < 0:
            consec_op_loss += 1
        else:
            break

    op_loss_5y = int((op_s.tail(5) < 0).sum()) if not op_s.empty else 0
    ni_loss_5y = int((ni_s.tail(5) < 0).sum()) if not ni_s.empty else 0

    ebt_50pct_hit = False
    if not ebt_s.empty and not eq_s.empty:
        for c in [c for c in ebt_s.index[-2:] if c in eq_s.index]:
            if eq_s[c] > 0 and ebt_s[c] < 0 and (abs(ebt_s[c]) / eq_s[c]) >= 0.5:
                ebt_50pct_hit = True

    # --------------------------------------------------------------------------
    # A. [2025.01 상장폐지 제도 개선방안] 2026~2029 단계별 시총·매출 스트레스 테스트
    # --------------------------------------------------------------------------
    schedule = DELISTING_SCHEDULE[market]
    delist_matrix = []
    delist_2026_fail = False
    delist_2027_fail = False
    delist_future_fail_years = []

    for row_s in schedule:
        yr = row_s["year"]
        req_mcap = row_s["mcap"]
        req_rev = row_s["rev"]
        exempt_mcap = row_s["rev_exempt_mcap"]

        mcap_ok = pd.notna(mcap) and (mcap >= req_mcap)
        mcap_status = "✅ 충족" if mcap_ok else ("❌ 미달" if pd.notna(mcap) else "확인불가")

        # 매출요건 면제 완충장치 ('27년부터 코스피 시총 1,000억↑ / 코스닥 시총 600억↑ 면제)
        is_rev_exempt = (exempt_mcap is not None) and pd.notna(mcap) and (mcap >= exempt_mcap)
        if is_rev_exempt:
            rev_ok = True
            rev_status = f"🛡️ 면제 (시총 {exempt_mcap:,}억↑)"
        elif pd.notna(latest_rev):
            rev_ok = latest_rev >= req_rev
            rev_status = "✅ 충족" if rev_ok else "❌ 미달"
        else:
            rev_ok = True
            rev_status = "확인불가"

        step_fail = (pd.notna(mcap) and not mcap_ok) or (pd.notna(latest_rev) and not rev_ok)
        if step_fail:
            delist_future_fail_years.append(str(yr))
            if yr == 2026:
                delist_2026_fail = True
            elif yr == 2027:
                delist_2027_fail = True

        delist_matrix.append({
            "적용시기": row_s["연도"],
            f"시총기준({market})": f"{req_mcap:,}억 이상",
            "전일시총 판정": mcap_status,
            "매출기준(면제기준)": f"{req_rev:,}억 이상" + (f" (시총{exempt_mcap:,}억↑면제)" if exempt_mcap else ""),
            "최근매출 판정": rev_status,
            "단계별 종합": "🚨 상폐요건 저촉" if step_fail else "✅ 안전",
        })

    # 형식적 사유(시총/매출/감사의견/완전자본잠식) + 실질심사 사유(횡령·배임/벌점/대규모손실/분할) 중복 병행심사 리스크 체크
    formal_triggers = []
    if pd.notna(latest_imp) and latest_imp >= 100.0:
        formal_triggers.append("완전자본잠식(이의신청 불가 즉시상폐)")
    if dart["감사의견_2연속미달"]:
        formal_triggers.append("2회 연속 감사의견 미달(이의신청 불가 즉시상폐)")
    elif dart["감사의견_비적정"]:
        formal_triggers.append("감사의견 미달(형식적 사유·개선기간 1년)")
    if delist_2026_fail:
        formal_triggers.append("2026년 시총/매출 상폐요건 미달")

    substantive_triggers = []
    if dart["감사의견_해소후실질심사주의"]:
        substantive_triggers.append("감사의견 미달 해소(실질심사 대상)")
    if dart["횡령배임최근발생일"]:
        substantive_triggers.append(f"횡령·배임 공시({dart['횡령배임최근발생일']})")
    if ebt_50pct_hit and market == "코스닥":
        substantive_triggers.append("코스닥 대규모 세전손실(자기자본 50%↑)")
    if dart["분할재상장이력"]:
        substantive_triggers.append("분할재상장 이력(존속법인 최소요건 심사대상)")
    if dart["상장폐지위험"] != "정상":
        substantive_triggers.append(f"상장적격성 실질심사/상폐공시({dart['상장폐지위험']})")

    parallel_review_risk = (len(formal_triggers) > 0) and (len(substantive_triggers) > 0)

    # --------------------------------------------------------------------------
    # B. [1단계] 절대불가요건 (스탁론 리스크관리방안 8개 + 2026 상폐제도 강화 연동)
    # --------------------------------------------------------------------------
    abs_checks = []

    c1 = (market == "코스닥") and (consec_op_loss >= 4)
    abs_checks.append(("① 코스닥 영업손익 (3.5~4년↑ 연속적자)", c1, f"최근 연속 {consec_op_loss}년 영업적자 ({market})"))

    c2 = (market == "코스닥") and ebt_50pct_hit
    abs_checks.append(("② 코스닥 세전손실 (2년내 자기자본 50%↑)", c2, "발생 (절대불가)" if ebt_50pct_hit else "해당없음"))

    hy_imp_val = dart.get("반기_자본잠식률", np.nan)
    c3 = (pd.notna(latest_imp) and latest_imp >= 10.0) or bool(dart.get("반기_완전자본잠식")) or (pd.notna(hy_imp_val) and hy_imp_val >= 10.0)
    c3_det = f"연간 {latest_imp:.1f}%" if pd.notna(latest_imp) else "연간 확인불가"
    if pd.notna(hy_imp_val):
        c3_det += f" / 반기({dart.get('반기_기준시점','')}) {hy_imp_val:.1f}%"
    abs_checks.append(("③ 자본잠식률 10% 이상 (연간·반기 공통)", c3, c3_det))

    min_rev_2026 = 30.0 if market == "코스닥" else 50.0
    c4 = (pd.notna(latest_rev) and latest_rev <= min_rev_2026) or delist_2026_fail
    c4_desc = f"최근 매출 {fmt_num(latest_rev, '억', 1)} / 전일 시총 {fmt_num(mcap, '억', 1)}"
    if delist_2026_fail:
        c4_desc += " [2026 상폐요건 미달]"
    abs_checks.append(("④ 최소매출 및 2026 상폐 시총·매출 요건", c4, c4_desc))

    has_naver_alert = any(k in " ".join(naver["네이버상태배지"]) for k in ("관리종목", "거래정지", "투자주의환기", "정리매매"))
    c5 = (
        dart["감사의견_비적정"]
        or dart["감사의견_2연속미달"]
        or ("지정" in dart["관리종목여부"] and "해제" not in dart["관리종목여부"])
        or ("지정" in dart["투자환기여부"] and "해제" not in dart["투자환기여부"])
        or (dart["상장폐지위험"] != "정상")
        or has_naver_alert
        or params["is_special_lock"]
    )
    c5_reasons = []
    if dart["감사의견_2연속미달"]:
        c5_reasons.append("2회연속 감사의견 미달(즉시상폐)")
    elif dart["감사의견_비적정"]:
        c5_reasons.append(f"감사의견({dart['감사의견']})")
    if "지정" in dart["관리종목여부"] and "해제" not in dart["관리종목여부"]:
        c5_reasons.append(dart["관리종목여부"])
    if "지정" in dart["투자환기여부"] and "해제" not in dart["투자환기여부"]:
        c5_reasons.append(dart["투자환기여부"])
    if dart["상장폐지위험"] != "정상":
        c5_reasons.append(dart["상장폐지위험"])
    if has_naver_alert:
        c5_reasons.append(f"네이버경고({','.join(naver['네이버상태배지'])})")
    if params["is_special_lock"]:
        c5_reasons.append("작전루머 1년미경과/별도 절대불가 지정")
    abs_checks.append(("⑤ 감사의견·관리/환기·상폐·별도락", c5, " / ".join(c5_reasons) if c5_reasons else "정상"))

    mcap_abs_thr = 400.0 if market == "코스닥" else 600.0
    prev_close = naver.get("전일종가", np.nan)
    c6_sub = []
    if pd.notna(mcap) and mcap <= mcap_abs_thr:
        c6_sub.append(f"{market} 전일시총 {mcap:,.1f}억 ({mcap_abs_thr:.0f}억↓)")
    if pd.notna(prev_close) and prev_close <= 1300.0:
        c6_sub.append(f"전일주가 {prev_close:,.0f}원 (1,300원↓)")
    c6 = len(c6_sub) > 0
    if c6:
        c6_detail = " / ".join(c6_sub)
    elif pd.isna(mcap) and pd.isna(prev_close):
        c6_detail = "확인불가"
    else:
        c6_detail = f"충족 ({market} 전일시총 {fmt_num(mcap, '억', 1)} / 전일주가 {fmt_num(prev_close, '원')})"
    abs_checks.append(("⑥ 저시총·저가주 (코스피 600억↓ / 코스닥 400억↓ / 전일주가 1,300원↓)", c6, c6_detail))

    c7 = dart["최대주주변경횟수_1년"] >= 2
    abs_checks.append(("⑦ 최근 1년 최대주주 2회↑ 변경", c7, f"{dart['최대주주변경횟수_1년']}회 변경"))

    eff_penalty = max(float(dart["추정벌점합계"] or 0.0), float(params["manual_penalty"]))
    c8 = eff_penalty >= 7.0
    abs_checks.append(("⑧ 불성실공시 벌점 7점 이상", c8, f"{eff_penalty:.1f}점 (최근2년 공시 {len(dart['벌점공시목록_2년'])}건)"))

    absolute_fails = [x for x in abs_checks if x[1]]

    # --------------------------------------------------------------------------
    # C. [100% 상품 전용 기준] 시가총액 1,000억원 이상 + 5개사 중 4개사↑ 신용가능
    # --------------------------------------------------------------------------
    p100_fails = []
    if params["product_type"] == "100% 집중투자 상품":
        if pd.notna(mcap) and mcap < 1000.0:
            p100_fails.append(f"100% 상품 전일 시가총액 1,000억원 미만 (전일기준 {mcap:,.1f}억원)")
        if params["credit_brokers"] < 4:
            p100_fails.append(f"신용가능 증권사 4개사 미만 ({params['credit_brokers']}개사 / 100% 신규매매 기준 4개사↑)")

    # --------------------------------------------------------------------------
    # D. [2단계] 허용요건 점검 (사후보고 X — 담보인정/추가매수 & 현금인출)
    # --------------------------------------------------------------------------
    today_dt = datetime.datetime.now()
    op_profit_recent = pd.notna(latest_op) and (latest_op > 0)

    allow_checks = []
    # 관리종목 해제 후 6개월 경과 & 최근 영업흑자
    if dart["관리종목해제일"]:
        rel_dt = pd.to_datetime(dart["관리종목해제일"], errors="coerce")
        days_rel = (today_dt - rel_dt).days if pd.notna(rel_dt) else 0
        ok_rel = (days_rel >= 180) and op_profit_recent
        allow_checks.append(("관리종목 해제 종목", "✅ 허용요건 충족" if ok_rel else "❌ 미충족", f"해제 후 {days_rel}일 경과(기준180일) / 최근영업이익 {fmt_num(latest_op,'억',1)}"))

    # 횡령·배임 발생 후 1년 경과 & 최근 영업흑자
    if dart["횡령배임최근발생일"]:
        emb_dt = pd.to_datetime(dart["횡령배임최근발생일"], errors="coerce")
        days_emb = (today_dt - emb_dt).days if pd.notna(emb_dt) else 0
        ok_emb = (days_emb >= 365) and op_profit_recent
        allow_checks.append(("횡령·배임 이력 종목", "✅ 허용요건 충족" if ok_emb else "❌ 미충족", f"발생 후 {days_emb}일 경과(기준365일) / 최근영업이익 {fmt_num(latest_op,'억',1)}"))

    # 이상급등락종목 (급등: 주가 <= 10일이평선 / 급락: 최근 10일 내 10%↑ 변동 없음)
    ma10 = naver["10일이평선"]
    cur_p = naver["현재가"]
    max10 = naver["최근10일최대등락률"]
    surge_ok = pd.notna(cur_p) and pd.notna(ma10) and (cur_p <= ma10)
    plunge_ok = pd.notna(max10) and (max10 < 10.0)
    allow_checks.append((
        "이상급등락 해제요건 참고",
        f"급등({'충족' if surge_ok else '미충족'}) / 급락({'충족' if plunge_ok else '미충족'})",
        f"현재가 {fmt_num(cur_p,'원')} vs 10일이평 {fmt_num(ma10,'원')} | 10일 최대변동 {fmt_num(max10,'%',1)}",
    ))

    # 현금인출 허용요건 시뮬레이션 (포트위반 / 종목위반)
    withdraw_port_ok = (
        params["withdraw_ratio_pct"] <= 10.0
        or params["post_single_stock_pct"] <= 70.0
        or (pd.notna(mcap) and mcap >= 10000.0)
    )
    withdraw_stock_ok = (params["post_blocked_pct"] <= 50.0) and (len(absolute_fails) == 0)

    # --------------------------------------------------------------------------
    # E. [3단계] 담당자판단 요건 (8개 항목 중 3개 이상 동시 해당 시 불가 / 6억 한도)
    # --------------------------------------------------------------------------
    two_yr_profit = len(op_s) >= 2 and (op_s.iloc[-1] > 0) and (op_s.iloc[-2] > 0)
    mcap_over_1t = pd.notna(mcap) and (mcap >= 10000.0)

    mgr_checks = [
        ("① 유동성 (보유수량 > 5일평균거래량 50%)", params["collateral_qty"] > 0 and pd.notna(vol5) and vol5 > 0 and params["collateral_qty"] > vol5 * 0.5),
        ("② 자본총계 300억 이하 (2년 연속흑자 제외)", pd.notna(latest_eq) and (latest_eq <= 300.0) and (not two_yr_profit)),
        ("③ 대출규모 (동일인 복수계좌 3억 초과 / 시총1조↑제외)", params["multi_account_over_3eok"] and (not mcap_over_1t)),
        ("④ 과도한담보 (건당 한종목 6억 초과 / 시총1조↑제외)", (params["loan_amount_eok"] > 6.0) and (not mcap_over_1t)),
        ("⑤ 한계좌 예외처리 불가 증권사 상품 요청", params["single_acct_not_allowed"]),
        ("⑥ 사회적 이슈 테마 관련종목", params["is_theme"]),
        ("⑦ 최근 6개월 이내 대출원리금 연체 발생", params["has_overdue"]),
        ("⑧ 4개 이상 증권사 신용불가 (100% 상품 관련)", (params["product_type"] == "100% 집중투자 상품") and (params["credit_brokers"] <= 1)),
    ]
    mgr_fails = [m[0] for m in mgr_checks if m[1]]

    # 추가 선제적 리스크 (2027~2029 상폐요건 사전경보, CB 오버행, 부채비율, 소송, 병행심사)
    cb_ratio = (dart["cb_total_eok"] / mcap * 100.0) if (pd.notna(mcap) and mcap > 0) else 0.0
    extra_warnings = []
    if delist_2027_fail:
        extra_warnings.append("🚨 2027년 1월 상장폐지 강화요건(시총/매출) 즉시 저촉 예정 — 선제적 매수불가 검토 필수")
    elif delist_future_fail_years:
        extra_warnings.append(f"⚠️ {', '.join(delist_future_fail_years)}년 단계별 상폐요건 미달 예상 (중기 퇴출위험)")
    if parallel_review_risk:
        extra_warnings.append("🚨 형식·실질 사유 중복 발생 → 2025.03 개정에 따라 '병행심사' 및 단축 개선기간 적용(조기상폐 고위험)")
    if dart["감사의견_해소후실질심사주의"]:
        extra_warnings.append("⚠️ 직전연도 감사의견 미달 '해소' 상태 → 개정규정상 실질심사 사유 해당 주의")
    if cb_ratio >= 30.0:
        extra_warnings.append(f"전환사채(CB) 시총대비 비중 과다 ({cb_ratio:.1f}% / {dart['cb_total_eok']:,.1f}억원)")
    elif cb_ratio >= 15.0:
        extra_warnings.append(f"전환사채(CB) 오버행 주의 ({cb_ratio:.1f}% / {dart['cb_total_eok']:,.1f}억원)")
    if pd.notna(latest_debt) and latest_debt >= 250.0:
        extra_warnings.append(f"부채비율 과다 ({latest_debt:,.1f}%)")
    if len(dart["소송횡령배임목록_2년"]) > 0:
        extra_warnings.append(f"최근 2년 소송·횡령·배임 공시 {len(dart['소송횡령배임목록_2년'])}건")

    # 최근 중요이슈 기사 기반 선제 경보 연동
    news_summary_line = "중요이슈 기사 미탐지"
    if news_data and news_data.get("total_issue_cnt", 0) > 0:
        cc = news_data["cat_counts"]
        parts_n = []
        if cc.get("횡령·배임·압수수색·수사", 0) > 0:
            parts_n.append(f"횡령·압수수색·수사 {cc['횡령·배임·압수수색·수사']}건")
        if cc.get("상폐·관리·감사의견·회생", 0) > 0:
            parts_n.append(f"상폐·회생·감사의견 {cc['상폐·관리·감사의견·회생']}건")
        if cc.get("소송·분쟁·제재·벌점", 0) > 0:
            parts_n.append(f"소송·분쟁·제재 {cc['소송·분쟁·제재·벌점']}건")
        if cc.get("임상시험·바이오·인허가", 0) > 0:
            parts_n.append(f"임상·인허가 {cc['임상시험·바이오·인허가']}건")
        if cc.get("자금조달·오버행·실적충격", 0) > 0:
            parts_n.append(f"자금조달·오버행 {cc['자금조달·오버행·실적충격']}건")
        if cc.get("사용자지정키워드", 0) > 0:
            parts_n.append(f"지정키워드 {cc['사용자지정키워드']}건")
        news_summary_line = f"총 {news_data['total_issue_cnt']}건 (" + ", ".join(parts_n) + ")"

        if news_data["high_risk_cnt"] > 0:
            extra_warnings.append(
                f"🚨 최근 {news_data['lookback_days']}일 내 고위험 기사 {news_data['high_risk_cnt']}건 탐지 "
                f"(횡령·압수수색·수사 {cc.get('횡령·배임·압수수색·수사',0)}건 / 상폐·회생 {cc.get('상폐·관리·감사의견·회생',0)}건) — 원문 필독"
            )
        if cc.get("소송·분쟁·제재·벌점", 0) > 0:
            extra_warnings.append(f"⚖️ 소송·분쟁·제재 관련 기사 {cc['소송·분쟁·제재·벌점']}건 탐지")
        if cc.get("임상시험·바이오·인허가", 0) > 0:
            extra_warnings.append(f"🧬 임상시험·FDA·식약처 인허가 이슈 기사 {cc['임상시험·바이오·인허가']}건 (주가 급변동 주의)")

    # 개인별 담보대출 한도
    cb_cnt = params["credit_brokers"]
    if cb_cnt == 0:
        personal_limit = "대출 불가 (신용가능 증권사 0개)"
    elif cb_cnt <= 2:
        personal_limit = "최대 3억원 (신용가능 증권사 1~2개)"
    else:
        personal_limit = "최대 6억원 (신용가능 증권사 3개 이상)"

    # 최종 RMS 판정
    if absolute_fails or p100_fails or len(mgr_fails) >= 3 or cb_cnt == 0:
        verdict = "불가 처리 (절대불가 · 100%기준 미달 · 담당자요건 3건↑)"
        level = "reject"
    elif mgr_fails or delist_2027_fail or extra_warnings:
        verdict = "조건부 주의 (담당자 판단 · 사후보고 및 선제적 모니터링 대상)"
        level = "caution"
    else:
        verdict = "정상 허용 가능 (2026 스탁론 · 상장폐지 기준 충족)"
        level = "pass"

    # 보고용 RMS 검토의견서 텍스트
    today_str = datetime.datetime.now().strftime("%Y-%m-%d")
    lines = [
        f"[스탁론 RMS 종목 리스크 통합 검토의견서] ({today_str})",
        f"1. 대상종목: {name} ({code} / {market} / 업종: {naver['업종']})",
        f"2. 심사조건: {params['product_type']} | 요청대출금 {params['loan_amount_eok']:.1f}억원 | 신용가능 증권사 {cb_cnt}개사 | 개인별 한도: {personal_limit}",
        f"3. 시세요약: 전일종가 {fmt_num(naver['전일종가'],'원')} | 전일 시가총액 {fmt_num(mcap,'억원',1)} ({naver['전일시가총액_산출기준']}) | 5일평균거래량 {fmt_num(vol5,'주')} | 5일평균거래대금 {fmt_num(naver['5일평균거래대금_억원'],'억원',1)}",
        f"4. 공시현황: 감사의견 [{dart['감사의견']}] | 관리종목 [{dart['관리종목여부']}] | 환기종목 [{dart['투자환기여부']}] | CB {dart['cb_total_eok']:,.1f}억({cb_ratio:.1f}%) | 벌점 {eff_penalty:.1f}점",
        f"5. 거래소(KRX) 분류기준: " + (krx_cls["krx_grade"] if krx_cls else "-") + " | 상폐(2026~2029): " + ("전 단계 통과" if not delist_future_fail_years else f"{', '.join(delist_future_fail_years)}년 미달 경고"),
        f"6. 중요이슈 최근 기사: {news_summary_line}",
        f"7. 최종 RMS 판정: ▶ {verdict}",
    ]
    if absolute_fails:
        lines.append("   [1단계 절대불가 사유] " + "; ".join([f"{x[0]}({x[2]})" for x in absolute_fails]))
    if p100_fails:
        lines.append("   [100% 상품 미달사유] " + "; ".join(p100_fails))
    if mgr_fails:
        lines.append(f"   [3단계 담당자판단 저촉 ({len(mgr_fails)}/8건)] " + ", ".join(mgr_fails))
    if extra_warnings:
        lines.append("   [제도개선·추가 유의사항] " + "; ".join(extra_warnings))
    if pd.notna(mcap) and mcap <= 2000.0:
        lines.append("   [사후관리 규정] 시총 2천억원 이하 종목 — 1억↑ 대출자 합산 10억원 이상 대출 발생 시 3개월간 매수불가 설정")

    return {
        "verdict": verdict,
        "level": level,
        "market": market,
        "delist_matrix": delist_matrix,
        "delist_2026_fail": delist_2026_fail,
        "delist_2027_fail": delist_2027_fail,
        "delist_future_fail_years": delist_future_fail_years,
        "formal_triggers": formal_triggers,
        "substantive_triggers": substantive_triggers,
        "parallel_review_risk": parallel_review_risk,
        "abs_checks": abs_checks,
        "absolute_fails": absolute_fails,
        "p100_fails": p100_fails,
        "allow_checks": allow_checks,
        "withdraw_port_ok": withdraw_port_ok,
        "withdraw_stock_ok": withdraw_stock_ok,
        "mgr_checks": mgr_checks,
        "mgr_fails": mgr_fails,
        "extra_warnings": extra_warnings,
        "personal_limit": personal_limit,
        "cb_ratio": cb_ratio,
        "summary_text": "\n".join(lines),
    }


# ==============================================================================
# 5. 단일 종목 분석 보고서 엑셀 내보내기
# ==============================================================================
def build_single_stock_excel(naver, dart, rms, fin_annual_view, fin_quarter_view, news_data=None, krx_cls=None):
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        summary_df = pd.DataFrame([
            ("종목코드", naver["종목코드"]),
            ("종목명", naver["종목명"]),
            ("시장구분", rms["market"]),
            ("업종", naver["업종"]),
            ("전일 시가총액(억원)", naver["전일시가총액_억원"]),
            ("전일 시가총액 산출기준", naver["전일시가총액_산출기준"]),
            ("상장주식수(주)", naver["상장주식수"]),
            ("전일종가(원)", naver["전일종가"]),
            ("5일평균거래량(주)", naver["5일평균거래량"]),
            ("5일평균거래대금(억원)", naver["5일평균거래대금_억원"]),
            ("PER(배)", naver["PER"]),
            ("FWD PER 12M(배)", naver["FWD_PER_12M"]),
            ("최근 감사의견", dart["감사의견"]),
            ("2연속 감사의견 미달", "예(즉시상폐위험)" if dart["감사의견_2연속미달"] else "아니오"),
            ("관리종목 여부", dart["관리종목여부"]),
            ("투자환기 여부", dart["투자환기여부"]),
            ("상장폐지 위험", dart["상장폐지위험"]),
            ("최근3년 CB발행총액(억원)", dart["cb_total_eok"]),
            ("시총대비 CB비중(%)", round(rms["cb_ratio"], 2)),
            ("중요이슈 최근기사(건)", news_data["total_issue_cnt"] if news_data else 0),
            ("고위험 기사(횡령·압색·상폐)", news_data["high_risk_cnt"] if news_data else 0),
            ("거래소(KRX) 분류판정", krx_cls["krx_grade"] if krx_cls else "-"),
            ("KRX 관리종목 편입 저촉(건)", krx_cls["mgmt_red_cnt"] if krx_cls else 0),
            ("KRX 상폐 실질심사 저촉(건)", krx_cls["subst_red_cnt"] if krx_cls else 0),
            ("최종 RMS 판정", rms["verdict"]),
            ("1단계 절대불가 사유", "; ".join([f"{x[0]}({x[2]})" for x in rms["absolute_fails"]]) if rms["absolute_fails"] else "해당없음"),
            ("개인별 담보대출 한도", rms["personal_limit"]),
        ], columns=["항목", "내용"])
        summary_df.to_excel(writer, sheet_name="종목요약_RMS", index=False)

        if krx_cls:
            krx_cls["mgmt_df"].to_excel(writer, sheet_name="KRX_관리종목_편입기준", index=False)
            krx_cls["subst_df"].to_excel(writer, sheet_name="KRX_상폐실질심사기준", index=False)
        pd.DataFrame(rms["delist_matrix"]).to_excel(writer, sheet_name="상폐요건_2026_2029", index=False)

        if not fin_annual_view.empty:
            fin_annual_view.to_excel(writer, sheet_name="연간_5년재무제표")
        if not fin_quarter_view.empty:
            fin_quarter_view.to_excel(writer, sheet_name="분기_재무제표")
        if not dart["cb_df"].empty:
            dart["cb_df"].to_excel(writer, sheet_name="전환사채_CB현황", index=False)
        if dart["위험공시전체"]:
            pd.DataFrame(dart["위험공시전체"]).to_excel(writer, sheet_name="주요위험공시", index=False)
        if news_data and not news_data["issue_df"].empty:
            news_data["issue_df"].to_excel(writer, sheet_name="중요이슈_최근기사", index=False)

    return output.getvalue()



# ==============================================================================
# 5.5 구글 스프레드시트(Google Sheets) 원클릭 동기화 및 팀 공유 모듈
#     - 본인 빈 시트 URL(https://sheets.new) 입력 시 Google Sheets API 단독 스코프 실행
#       (Google Drive API 미활성화 403 오류 원천 방지)
#     - ① '00_심사이력_누적로그' 탭 1행 자동 누적 + ② 현재 종목 상세 심사표 8개 탭 자동 갱신
# ==============================================================================
def _to_gsheet_cell(val):
    if val is None:
        return ""
    if isinstance(val, (bool, np.bool_)):
        return "Y" if val else "N"
    if isinstance(val, (float, np.floating)):
        if np.isnan(val) or np.isinf(val):
            return ""
        return round(float(val), 4)
    if isinstance(val, (int, np.integer)):
        return int(val)
    try:
        if pd.isna(val):
            return ""
    except Exception:
        pass
    return str(val)


def _df_to_gsheet_matrix(df, include_index=False, index_label="구분"):
    if df is None or df.empty:
        return [["데이터 없음"]]
    if include_index:
        df_tmp = df.copy()
        df_tmp.insert(0, index_label, df_tmp.index.astype(str))
    else:
        df_tmp = df.copy()
    headers = [str(c) for c in df_tmp.columns]
    matrix = [headers]
    for row_vals in df_tmp.itertuples(index=False, name=None):
        matrix.append([_to_gsheet_cell(v) for v in row_vals])
    return matrix


def sync_single_stock_to_google_sheets(
    naver, dart, rms, krx_cls, fin_annual_view, fin_quarter_view, news_data,
    service_account_info, sheet_url_or_id,
    append_history_log=True, sync_detail_tabs=True, share_emails=None
):
    """
    현재 심사 중인 종목의 분석 결과를 구글 스프레드시트에 동기화합니다.
    - sheet_url_or_id가 입력된 경우: Google Sheets API 단독 스코프 사용 (Drive API 불필요)
    - 반환값: (sheet_url, synced_tab_names, warnings_list)
    """
    if not HAS_GSPREAD:
        raise RuntimeError(
            "gspread 패키지가 설치되어 있지 않습니다. 명령 프롬프트에서 "
            "`python -m pip install gspread google-auth` 실행 후 다시 시도해 주세요."
        )

    raw_id = str(sheet_url_or_id or "").strip()
    clean_emails = [e.strip() for e in (share_emails or []) if e and "@" in e.strip()]
    warnings_list = []

    need_drive_scope = (not raw_id) or (len(clean_emails) > 0)
    scopes = ["https://www.googleapis.com/auth/spreadsheets"]
    if need_drive_scope:
        scopes.append("https://www.googleapis.com/auth/drive")

    creds = Credentials.from_service_account_info(service_account_info, scopes=scopes)
    gc = gspread.authorize(creds)

    if raw_id:
        if raw_id.startswith("http"):
            m_key = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", raw_id)
            sh = gc.open_by_key(m_key.group(1)) if m_key else gc.open_by_url(raw_id)
        else:
            sh = gc.open_by_key(raw_id)
    else:
        title = f"스탁론_RMS_종목심사_{naver.get('종목명', '')}_{datetime.datetime.now().strftime('%Y%m%d_%H%M')}"
        try:
            sh = gc.create(title)
        except Exception as e:
            cause_txt = str(e.__cause__ or e.__context__ or "")
            err_txt = str(e) or cause_txt or repr(e)
            sa_email = service_account_info.get("client_email", "")
            raise RuntimeError(
                "DRIVE_API_OR_QUOTA_ERROR::"
                f"새 시트 자동 생성에는 Google Drive API 활성화 및 서비스계정 저장공간이 필요합니다.\n\n"
                f"👉 가장 빠르고 확실한 방법 (Drive API 불필요 · 내 구글 드라이브에 바로 저장):\n"
                f"1) 브라우저에서 https://sheets.new 를 열어 빈 시트를 만듭니다.\n"
                f"2) 우측 상단 [공유]에서 아래 서비스계정 이메일을 '편집자'로 추가합니다.\n"
                f"   서비스계정: {sa_email}\n"
                f"3) 만든 빈 시트의 URL을 '내 구글 스프레드시트 URL' 칸에 붙여넣고 다시 클릭하세요.\n"
                f"(원본 오류: {err_txt[:220]})"
            )

    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    existing_titles = {ws.title: ws for ws in sh.worksheets()}
    synced_tabs = []

    abs_fail_str = (
        "; ".join([f"{x[0]}({x[2]})" for x in rms["absolute_fails"]])
        if rms["absolute_fails"] else "해당없음"
    )
    mgr_fail_str = ", ".join(rms["mgr_fails"]) if rms["mgr_fails"] else "해당없음"

    # 1) [옵션 A] 00_심사이력_누적로그 탭에 현재 종목 1행 자동 누적
    if append_history_log:
        log_tab_name = "00_심사이력_누적로그"
        log_headers = [
            "심사일시", "종목코드", "종목명", "시장구분", "업종",
            "전일종가(원)", "전일시가총액(억원)", "5일평균거래량(주)", "5일평균거래대금(억원)",
            "PER(배)", "FWD_PER_12M(배)", "최근감사의견", "반기자본잠식률(%)",
            "관리종목여부", "투자환기여부", "CB발행총액(억원)", "시총대비CB비중(%)",
            "중요이슈기사(건)", "고위험기사(건)", "KRX거래소분류", "KRX관리저촉(건)",
            "KRX실질저촉(건)", "최종RMS판정", "1단계절대불가사유", "3단계담당자판단", "개인별대출한도"
        ]
        log_row = [
            now_str,
            str(naver.get("종목코드", "")),
            str(naver.get("종목명", "")),
            str(rms.get("market", "")),
            str(naver.get("업종", "-")),
            _to_gsheet_cell(naver.get("전일종가")),
            _to_gsheet_cell(naver.get("전일시가총액_억원")),
            _to_gsheet_cell(naver.get("5일평균거래량")),
            _to_gsheet_cell(naver.get("5일평균거래대금_억원")),
            _to_gsheet_cell(naver.get("PER")),
            _to_gsheet_cell(naver.get("FWD_PER_12M")),
            str(dart.get("감사의견", "확인불가")),
            _to_gsheet_cell(dart.get("반기_자본잠식률")),
            str(dart.get("관리종목여부", "정상")),
            str(dart.get("투자환기여부", "정상")),
            _to_gsheet_cell(dart.get("cb_total_eok", 0.0)),
            _to_gsheet_cell(round(rms.get("cb_ratio", 0.0), 2)),
            int((news_data or {}).get("total_issue_cnt", 0)),
            int((news_data or {}).get("high_risk_cnt", 0)),
            str(krx_cls.get("krx_grade", "-")),
            int(krx_cls.get("mgmt_red_cnt", 0)),
            int(krx_cls.get("subst_red_cnt", 0)),
            str(rms.get("verdict", "")),
            abs_fail_str,
            mgr_fail_str,
            str(rms.get("personal_limit", "")),
        ]

        if log_tab_name in existing_titles:
            ws_log = existing_titles[log_tab_name]
            try:
                first_row = ws_log.row_values(1)
            except Exception:
                first_row = []
            if not first_row:
                ws_log.update(range_name="A1", values=[log_headers], value_input_option="RAW")
            ws_log.append_row(log_row, value_input_option="RAW")
        else:
            ws_log = sh.add_worksheet(title=log_tab_name, rows=200, cols=len(log_headers))
            ws_log.update(range_name="A1", values=[log_headers, log_row], value_input_option="RAW")
            existing_titles[log_tab_name] = ws_log
            try:
                ws_log.freeze(rows=1)
            except Exception:
                pass
        synced_tabs.append(log_tab_name)

    # 2) [옵션 B] 현재 종목 상세 심사표 8개 탭 일괄 갱신
    if sync_detail_tabs:
        summary_rows = [
            ["항목", "내용"],
            ["갱신일시", now_str],
            ["종목코드", str(naver.get("종목코드", ""))],
            ["종목명", str(naver.get("종목명", ""))],
            ["시장구분", str(rms.get("market", ""))],
            ["업종", str(naver.get("업종", "-"))],
            ["전일종가(원)", _to_gsheet_cell(naver.get("전일종가"))],
            ["전일 시가총액(억원)", _to_gsheet_cell(naver.get("전일시가총액_억원"))],
            ["전일 시가총액 산출기준", str(naver.get("전일시가총액_산출기준", "-"))],
            ["상장주식수(주)", _to_gsheet_cell(naver.get("상장주식수"))],
            ["5일평균거래량(주)", _to_gsheet_cell(naver.get("5일평균거래량"))],
            ["5일평균거래대금(억원)", _to_gsheet_cell(naver.get("5일평균거래대금_억원"))],
            ["PER(배)", _to_gsheet_cell(naver.get("PER"))],
            ["FWD PER 12M(배)", _to_gsheet_cell(naver.get("FWD_PER_12M"))],
            ["최근 감사의견", str(dart.get("감사의견", "확인불가"))],
            ["반기 자본잠식률(%)", _to_gsheet_cell(dart.get("반기_자본잠식률"))],
            ["관리종목 여부", str(dart.get("관리종목여부", "정상"))],
            ["투자환기 여부", str(dart.get("투자환기여부", "정상"))],
            ["상장폐지 위험", str(dart.get("상장폐지위험", "정상"))],
            ["최근3년 CB발행총액(억원)", _to_gsheet_cell(dart.get("cb_total_eok", 0.0))],
            ["시총대비 CB비중(%)", _to_gsheet_cell(round(rms.get("cb_ratio", 0.0), 2))],
            ["중요이슈 최근기사(건)", int((news_data or {}).get("total_issue_cnt", 0))],
            ["고위험 기사(횡령·압색·상폐)", int((news_data or {}).get("high_risk_cnt", 0))],
            ["KRX 거래소 분류판정", str(krx_cls.get("krx_grade", "-"))],
            ["최종 RMS 판정", str(rms.get("verdict", ""))],
            ["1단계 절대불가 사유", abs_fail_str],
            ["3단계 담당자판단 저촉", mgr_fail_str],
            ["개인별 담보대출 한도", str(rms.get("personal_limit", ""))],
            ["", ""],
            ["[RMS 통합 검토의견서 전문]", ""],
        ]
        for ln in str(rms.get("summary_text", "")).splitlines():
            summary_rows.append(["검토의견", ln])

        abs_df = pd.DataFrame([
            {"구분": "1단계 절대불가", "심사항목": k, "판정": "불가" if hit else "통과", "세부내용": det}
            for k, hit, det in rms["abs_checks"]
        ])
        mgr_df = pd.DataFrame([
            {"구분": "3단계 담당자판단", "심사항목": k, "판정": "해당" if hit else "정상", "세부내용": "3건↑ 동시해당 시 불가"}
            for k, hit in rms["mgr_checks"]
        ])
        rms_checks_df = pd.concat([abs_df, mgr_df], ignore_index=True)

        risk_disc_df = pd.DataFrame(dart.get("위험공시전체") or [])
        issue_news_df = (news_data or {}).get("issue_df", pd.DataFrame())

        tabs_payload = [
            ("01_종목요약_RMS", summary_rows),
            ("02_RMS_단계별심사표", _df_to_gsheet_matrix(rms_checks_df)),
            ("03_KRX_관리종목기준", _df_to_gsheet_matrix(krx_cls.get("mgmt_df"))),
            ("04_KRX_상폐실질심사", _df_to_gsheet_matrix(krx_cls.get("subst_df"))),
            ("05_상폐요건_2026_2029", _df_to_gsheet_matrix(pd.DataFrame(rms.get("delist_matrix") or []))),
            ("06_5년재무제표_연간", _df_to_gsheet_matrix(fin_annual_view, include_index=True, index_label="재무항목(억원/%)")),
            ("07_재무제표_분기", _df_to_gsheet_matrix(fin_quarter_view, include_index=True, index_label="재무항목(억원/%)")),
            ("08_전환사채_CB현황", _df_to_gsheet_matrix(dart.get("cb_df"))),
            ("09_위험공시_목록", _df_to_gsheet_matrix(risk_disc_df)),
            ("10_중요이슈_최근기사", _df_to_gsheet_matrix(issue_news_df)),
        ]

        for tab_name, values in tabs_payload:
            nrows = max(len(values), 2)
            ncols = max(len(values[0]), 2)
            if tab_name in existing_titles:
                ws = existing_titles[tab_name]
                ws.clear()
                ws.resize(rows=nrows, cols=ncols)
            else:
                ws = sh.add_worksheet(title=tab_name, rows=nrows, cols=ncols)
                existing_titles[tab_name] = ws
            ws.update(range_name="A1", values=values, value_input_option="RAW")
            try:
                ws.freeze(rows=1)
            except Exception:
                pass
            synced_tabs.append(tab_name)

    # 기본 빈 시트('시트1'/'Sheet1') 자동 정리
    for default_nm in ("시트1", "Sheet1"):
        if default_nm in existing_titles and len(sh.worksheets()) > 1:
            try:
                sh.del_worksheet(existing_titles[default_nm])
            except Exception:
                pass

    # 선택적 팀원 이메일 자동 공유 (Drive API 미활성화여도 데이터 동기화는 성공 유지)
    if clean_emails:
        share_failed = []
        for em in clean_emails:
            try:
                sh.share(em, perm_type="user", role="writer")
            except Exception as se:
                share_failed.append(f"{em} ({type(se).__name__})")
        if share_failed:
            warnings_list.append(
                "데이터 동기화는 완료되었으나 자동 이메일 공유에 실패했습니다(Google Drive API 미활성화 등): "
                + ", ".join(share_failed)
                + " → 생성된 시트를 열어 우측 상단 [공유] 버튼에서 직접 공유해 주세요."
            )
    elif not raw_id:
        warnings_list.append(
            "새 시트가 서비스계정 소유로 생성되었습니다. 내 구글 드라이브에 바로 보관하려면 https://sheets.new 에서 만든 빈 시트 URL을 입력해 동기화하세요."
        )

    return sh.url, synced_tabs, warnings_list


# ==============================================================================
# 6. 메인 대시보드 UI (모바일 반응형 + 외부접속 보안잠금 + 상단 빠른 검색바)
# ==============================================================================
# 외부 배포 시 APP_PASSWORD가 설정된 경우 간단한 비밀번호 잠금 활성화
if APP_ACCESS_PASSWORD:
    if not st.session_state.get("rms_auth_ok", False):
        st.markdown("""
        <div class="main-banner">
            <h1>🛡️ 스탁론 RMS · 거래소(KRX) 통합 심사 대시보드</h1>
            <p>외부 접속 보호 모드 활성화됨 — 담당자 비밀번호를 입력해 주세요.</p>
        </div>
        """, unsafe_allow_html=True)
        with st.form("rms_login_form"):
            pw_in = st.text_input("접속 비밀번호", type="password", placeholder="비밀번호 입력")
            if st.form_submit_button("🔓 대시보드 접속", type="primary", use_container_width=True):
                if pw_in == APP_ACCESS_PASSWORD:
                    st.session_state["rms_auth_ok"] = True
                    st.rerun()
                else:
                    st.error("비밀번호가 일치하지 않습니다.")
        st.stop()

st.markdown("""
<div class="main-banner">
    <h1>🛡️ 스탁론 RMS · 거래소(KRX) 관리종목·실질심사 통합 대시보드</h1>
    <p>모바일·외부접속 지원 | 네이버증권 + Open DART + 조회종목 직접대상 중요이슈 기사 실시간 파싱</p>
</div>
""", unsafe_allow_html=True)

# URL 쿼리 파라미터(?q=삼성전자) 및 세션 상태 연동 (모바일 링크 공유 즉시 조회 지원)
if "active_query" not in st.session_state:
    qp_val = ""
    try:
        qp_val = str(st.query_params.get("q") or st.query_params.get("code") or "").strip()
    except Exception:
        qp_val = ""
    st.session_state["active_query"] = qp_val if qp_val else "삼성전자"

# [모바일·외부 접속 최적화] 사이드바를 열지 않고도 메인 화면 최상단에서 바로 종목 검색 가능
with st.form("top_mobile_search_form", clear_on_submit=False):
    ms_c1, ms_c2 = st.columns([3.8, 1.2])
    top_q_val = ms_c1.text_input(
        "종목명 또는 6자리 종목코드 검색",
        value=st.session_state["active_query"],
        placeholder="종목명 또는 6자리 코드 입력 (예: 삼성전자, 오스코텍, 경남제약)",
        label_visibility="collapsed",
    )
    top_search_clicked = ms_c2.form_submit_button("🔍 종목 조회", type="primary", use_container_width=True)
    if top_search_clicked and top_q_val.strip():
        st.session_state["active_query"] = top_q_val.strip()
        try:
            st.query_params["q"] = top_q_val.strip()
        except Exception:
            pass

qp_cols = st.columns(4)
for idx_q, sample_nm in enumerate(["삼성전자", "오스코텍", "경남제약", "남선알미늄"]):
    if qp_cols[idx_q].button(sample_nm, key=f"top_quick_{sample_nm}", use_container_width=True):
        st.session_state["active_query"] = sample_nm
        try:
            st.query_params["q"] = sample_nm
        except Exception:
            pass
        st.rerun()

st.markdown(
    '<div class="quick-search-hint">📱 <b>모바일 팁:</b> 위 검색창에서 바로 조회할 수 있으며, 왼쪽 상단 <b>&gt;</b> 메뉴에서 대출금액·신용가능 증권사 수·벌점 등 상세 심사 조건을 조정할 수 있습니다.</div>',
    unsafe_allow_html=True,
)

with st.sidebar:
    st.header("⚙️ 심사 조건 및 API 설정")
    dart_api_key = st.text_input("Open DART 인증키 (40자리)", value=DEFAULT_DART_KEY, type="password")
    code_to_corp, name_to_code, code_to_name = load_dart_corp_maps(dart_api_key)
    if code_to_corp:
        st.caption(f"✅ Open DART 연결 완료 ({len(code_to_corp):,}개 상장사)")
    else:
        st.warning("DART 인증키 확인 필요 (네이버 시세는 정상 조회)")

    st.divider()
    sidebar_q = st.text_input(
        "종목명 또는 6자리 코드",
        value=st.session_state["active_query"],
        placeholder="예: 삼성전자, 오스코텍, 005930",
    )
    if sidebar_q.strip() and sidebar_q.strip() != st.session_state["active_query"]:
        st.session_state["active_query"] = sidebar_q.strip()
        try:
            st.query_params["q"] = sidebar_q.strip()
        except Exception:
            pass

    query_input = st.session_state["active_query"]

    st.divider()
    st.subheader("⚖️ 스탁론 심사 파라미터")
    product_type = st.radio("상품 구분", ["일반상품", "100% 집중투자 상품"], index=0)
    loan_amount_eok = st.number_input("요청 대출금액 (억원)", min_value=0.0, max_value=100.0, value=1.0, step=0.5)
    collateral_qty = st.number_input("담보제공/보유 주식수 (주)", min_value=0, max_value=100000000, value=0, step=1000)
    credit_brokers = st.slider("신용가능 증권사 수 (하나·NH·한투·신한·SK 중)", 0, 5, 4)
    manual_penalty = st.number_input("KRX 최근 2년 누적벌점 (수동보정)", min_value=0.0, max_value=50.0, value=0.0, step=1.0)

    with st.expander("담당자 판단 · 별도락 추가 체크"):
        is_special_lock = st.checkbox("작전루머 1년 미경과 / 절대불가 별도지정 종목", value=False)
        multi_account_over_3eok = st.checkbox("동일인 복수계좌 대출 3억 초과", value=False)
        single_acct_not_allowed = st.checkbox("한계좌 예외처리 불가 증권사 상품 요청", value=False)
        is_theme = st.checkbox("사회적 이슈 테마 관련종목", value=False)
        has_overdue = st.checkbox("최근 6개월 이내 대출원리금 연체", value=False)

    with st.expander("📰 중요이슈 기사 모니터링 설정", expanded=True):
        news_period_label = st.selectbox(
            "기사 조회 기간",
            ["최근 1개월 (30일)", "최근 3개월 (90일)", "최근 6개월 (180일)", "최근 1년 (365일)"],
            index=2,
        )
        news_lookback_map = {
            "최근 1개월 (30일)": 30,
            "최근 3개월 (90일)": 90,
            "최근 6개월 (180일)": 180,
            "최근 1년 (365일)": 365,
        }
        news_lookback_days = news_lookback_map[news_period_label]
        custom_news_keywords = st.text_input(
            "추가 감시 키워드 (쉼표 구분)",
            value="",
            placeholder="예: 리베이트, 기술유출, 국세청",
        )

    with st.expander("현금인출 허용요건 시뮬레이터 (선택)"):
        withdraw_ratio_pct = st.number_input("인출금액 / 계좌평가금액 (%)", min_value=0.0, max_value=100.0, value=10.0, step=1.0)
        post_single_stock_pct = st.number_input("인출 후 한종목 비중 (%)", min_value=0.0, max_value=100.0, value=60.0, step=5.0)
        post_blocked_pct = st.number_input("인출 후 매수불가종목 비중 (%)", min_value=0.0, max_value=100.0, value=40.0, step=5.0)

    b_col1, b_col2 = st.columns([1.4, 1.0])
    b_col1.button("🚀 실시간 심사 실행", type="primary", use_container_width=True)
    if b_col2.button("🔄 캐시 초기화", use_container_width=True, help="저장된 캐시를 비우고 네이버·DART에서 최신 시세를 다시 받아옵니다."):
        st.cache_data.clear()
        st.rerun()

candidates = search_stock_candidates(query_input, name_to_code, code_to_name)
if not candidates:
    st.error(f"'{query_input}'에 해당하는 국내 상장종목을 찾지 못했습니다.")
    st.stop()

if len(candidates) > 1:
    opt_labels = [f"{c['name']} ({c['code']}) {c['market']}".strip() for c in candidates]
    default_idx = next(
        (i for i, c in enumerate(candidates) if c["name"].strip().upper() == query_input.strip().upper() or c["code"] == query_input.strip()),
        0,
    )
    chosen_label = st.selectbox("조회할 종목을 선택하세요:", opt_labels, index=default_idx)
    selected = candidates[opt_labels.index(chosen_label)]
else:
    selected = candidates[0]

target_code = selected["code"]
corp_code = code_to_corp.get(target_code, "")

with st.spinner(f"🔄 [{selected['name']} ({target_code})] 네이버증권 · Open DART · 중요이슈 최근기사 실시간 파싱 중..."):
    naver = dict(fetch_naver_all(target_code))
    if not naver["종목명"]:
        naver["종목명"] = selected["name"]
    if not naver["시장구분"] and selected["market"]:
        naver["시장구분"] = "코스닥" if "KOSDAQ" in selected["market"].upper() or "코스닥" in selected["market"] else "코스피"
    dart = fetch_dart_all(target_code, corp_code, dart_api_key)

    # 네이버에서 상장주식수를 못 가져온 경우 DART 발행주식총수로 보완 후 전일 시가총액 재계산
    if pd.isna(naver["상장주식수"]) and pd.notna(dart.get("dart_상장주식수")):
        naver["상장주식수"] = dart["dart_상장주식수"]
        compute_prev_market_cap(naver)
        if naver["전일시가총액_산출기준"] == "전일종가×상장주식수":
            naver["전일시가총액_산출기준"] = "전일종가×DART발행주식수"
        if pd.notna(naver["5일평균거래량"]) and naver["상장주식수"] > 0:
            naver["월환산거래회전율_pct"] = round(((naver["5일평균거래량"] * 20.0) / naver["상장주식수"]) * 100.0, 2)

    news_data = fetch_issue_news(
        target_code,
        naver["종목명"],
        lookback_days=news_lookback_days,
        custom_keywords=custom_news_keywords,
    )

    rms_params = {
        "product_type": product_type,
        "loan_amount_eok": loan_amount_eok,
        "collateral_qty": collateral_qty,
        "credit_brokers": credit_brokers,
        "manual_penalty": manual_penalty,
        "is_special_lock": is_special_lock,
        "multi_account_over_3eok": multi_account_over_3eok,
        "single_acct_not_allowed": single_acct_not_allowed,
        "is_theme": is_theme,
        "has_overdue": has_overdue,
        "withdraw_ratio_pct": withdraw_ratio_pct,
        "post_single_stock_pct": post_single_stock_pct,
        "post_blocked_pct": post_blocked_pct,
    }
    krx_cls = evaluate_krx_classification(naver, dart, news_data, rms_params)
    rms = evaluate_integrated_rms(naver, dart, rms_params, news_data=news_data, krx_cls=krx_cls)

# ==============================================================================
# 상단 통합 RMS 최종 판정 배너
# ==============================================================================
box_cls = f"verdict-{rms['level']}"
pill_cls = "pill-red" if rms["level"] == "reject" else ("pill-amber" if rms["level"] == "caution" else "pill-green")
alert_pills = "".join([f' &nbsp;<span class="pill-red">🚨 {b}</span>' for b in naver["네이버상태배지"]])
if dart["감사의견_2연속미달"]:
    alert_pills += ' &nbsp;<span class="pill-red">⛔ 2연속 감사의견 미달 (즉시상폐 요건)</span>'
if rms["delist_2027_fail"]:
    alert_pills += ' &nbsp;<span class="pill-amber">⚠️ 2027 상폐강화요건 미달 예정</span>'
if rms["parallel_review_risk"]:
    alert_pills += ' &nbsp;<span class="pill-red">⚡ 형식·실질 병행심사 위험</span>'
if news_data["high_risk_cnt"] > 0:
    alert_pills += f' &nbsp;<span class="pill-red">📰 고위험 기사 {news_data["high_risk_cnt"]}건 (횡령·압수수색·상폐 등)</span>'
elif news_data["cat_counts"].get("임상시험·바이오·인허가", 0) > 0:
    alert_pills += f' &nbsp;<span class="pill-purple">🧬 임상·인허가 기사 {news_data["cat_counts"]["임상시험·바이오·인허가"]}건</span>'

st.markdown(f"""
<div class="{box_cls}">
    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
        <div>
            <span class="verdict-title">{naver['종목명']}</span>
            <span class="verdict-meta">({target_code} · {rms['market']} · {naver['업종']})</span>
            {alert_pills}
        </div>
        <div><span class="{pill_cls}" style="font-size:0.95rem; padding:6px 14px;">최종 판정: {rms['verdict']}</span></div>
    </div>
    <div class="verdict-sub">
        <b>개인별 한도:</b> {rms['personal_limit']} &nbsp;|&nbsp;
        <b>KRX 거래소 분류:</b> {krx_cls['krx_grade']} &nbsp;|&nbsp;
        <b>1단계 절대불가:</b> {len(rms['absolute_fails'])}건 &nbsp;|&nbsp;
        <b>3단계 담당자판단:</b> {len(rms['mgr_fails'])}/8건 &nbsp;|&nbsp;
        <b>상폐 스트레스테스트(2026~2029):</b> {"전 단계 충족" if not rms['delist_future_fail_years'] else ", ".join(rms['delist_future_fail_years']) + "년 미달 위험"} &nbsp;|&nbsp;
        <b>중요이슈 기사({news_lookback_days}일):</b> {news_data['total_issue_cnt']}건 (고위험 {news_data['high_risk_cnt']}건)
    </div>
</div>
""", unsafe_allow_html=True)

# ==============================================================================
# SECTION 1 & 2: 기본정보 · 시세 · 거래량 · 밸류에이션
# ==============================================================================
st.markdown('<div class="sec-hdr">1~2. 종목 기본정보 · 시세 · 5일 거래량/대금 · 밸류에이션 (네이버증권 실시간)</div>', unsafe_allow_html=True)

m1, m2, m3, m4, m5, m6 = st.columns(6)
m1.metric("전일종가", fmt_num(naver["전일종가"], "원"))
m2.metric("전일 시가총액", fmt_num(naver["전일시가총액_억원"], "억원", 1), help=f"산출기준: {naver['전일시가총액_산출기준'] or '-'}")
m3.metric("5일 평균거래량", fmt_num(naver["5일평균거래량"], "주"))
m4.metric("5일 평균거래대금", fmt_num(naver["5일평균거래대금_억원"], "억원", 1))
m5.metric("PER", fmt_num(naver["PER"], "배", 2))
m6.metric("FWD PER (12M)", fmt_num(naver["FWD_PER_12M"], "배", 2))

st.dataframe(pd.DataFrame([{
    "종목코드": naver["종목코드"],
    "종목명": naver["종목명"],
    "시장": rms["market"],
    "업종": naver["업종"],
    "전일 시가총액(억원)": fmt_num(naver["전일시가총액_억원"], "", 1),
    "전일종가(원)": fmt_num(naver["전일종가"]),
    "상장주식수(주)": fmt_num(naver["상장주식수"]),
    "액면가(원)": fmt_num(naver["액면가"]),
    "5일평균거래량(주)": fmt_num(naver["5일평균거래량"]),
    "전일거래대금(억원)": fmt_num(naver["전일거래대금_억원"], "", 1),
    "PER(배)": fmt_num(naver["PER"], "", 2),
    "FWD PER 12M(배)": fmt_num(naver["FWD_PER_12M"], "", 2),
}]), use_container_width=True, hide_index=True)

# ==============================================================================
# SECTION 2.5 (UPGRADED): 한국거래소(KRX) 관리종목 편입 · 상장폐지 실질심사 분류기준
# ==============================================================================
st.markdown(
    f'<div class="sec-hdr">🏛️ [거래소 분류기준] 한국거래소(KRX) 관리종목 편입 · 상장폐지 실질심사 심사기준 ({krx_cls["market"]})</div>',
    unsafe_allow_html=True,
)

k1, k2, k3, k4 = st.columns([1.7, 1.0, 1.0, 1.0])
k1.metric("KRX 거래소 종합 분류", krx_cls["krx_grade"])
k2.metric("관리종목 편입 기준 저촉", f"{krx_cls['mgmt_red_cnt']}건", delta=f"경계 {krx_cls['mgmt_warn_cnt']}건" if krx_cls["mgmt_warn_cnt"] else "경계 없음", delta_color="inverse")
k3.metric("상폐 실질심사 사유 저촉", f"{krx_cls['subst_red_cnt']}건", delta=f"주의 {krx_cls['subst_warn_cnt']}건" if krx_cls["subst_warn_cnt"] else "주의 없음", delta_color="inverse")
k4.metric("반기 자본잠식률 (2026신설)", fmt_num(dart.get("반기_자본잠식률"), "%", 1), help=f"기준: {dart.get('반기_기준시점') or '미조회'} (100% 완전자본잠식 시 상폐/실질심사)")

krx_filter_mode = st.radio(
    "분류기준 표시 필터",
    ["전체 항목 보기", "🔴/🟠 위험·경계 항목만 보기"],
    horizontal=True,
    label_visibility="collapsed",
)

kt1, kt2, kt3, kt4 = st.tabs([
    f"📌 ① 관리종목 편입 기준 ({krx_cls['reg_mgmt']} · 저촉 {krx_cls['mgmt_red_cnt']}건)",
    f"⚖️ ② 상장폐지 실질심사 기준 ({krx_cls['reg_subst']} · 저촉 {krx_cls['subst_red_cnt']}건)",
    "📉 ③ 2026~2029 시총·매출 단계별 스트레스테스트",
    "⏱️ ④ 상폐 심의단계·개선기간·병행심사 절차",
])

with kt1:
    st.caption(
        f"※ 근거: {krx_cls['reg_mgmt']} + 2026년 상장폐지 개혁방안(동전주 1,000원↓, 2026 하반기 시총기준 코스피 300억/코스닥 200억, 반기 자본잠식, 벌점 10점↑) 반영"
    )
    mdf = krx_cls["mgmt_df"]
    if "위험" in krx_filter_mode:
        mdf = mdf[mdf["판정"].str.startswith(("🔴", "🟠"))]
    if not mdf.empty:
        st.dataframe(style_status_rows(mdf, "판정"), use_container_width=True, hide_index=True)
    else:
        st.success(f"{krx_cls['reg_mgmt']} 기준 위험·경계에 해당하는 관리종목 편입 사유가 없습니다.")

with kt2:
    st.caption(
        f"※ 근거: {krx_cls['reg_subst']} + 2025.07/2026.05 상장규정 개정(감사의견 미달 해소 시 실질심사, 반기 완전자본잠식, 1년 누적벌점 10점↑, 분할재상장 존속법인 심사) 반영"
    )
    sdf = krx_cls["subst_df"]
    if "위험" in krx_filter_mode:
        sdf = sdf[sdf["판정"].str.startswith(("🔴", "🟠"))]
    if not sdf.empty:
        st.dataframe(style_status_rows(sdf, "판정"), use_container_width=True, hide_index=True)
    else:
        st.success(f"{krx_cls['reg_subst']} 기준 위험·주의에 해당하는 상장폐지 실질심사 사유가 없습니다.")

with kt3:
    st.markdown(f"**{rms['market']} 시가총액 · 매출액 단계별 상향 기준 대조표 (2026.1.1~2029.1.1)**")
    st.dataframe(style_status_rows(pd.DataFrame(rms["delist_matrix"]), "단계별 종합"), use_container_width=True, hide_index=True)
    st.caption("※ 전일 시가총액(전일종가×상장주식수) 기준 판정 | 2027년부터 시가총액 완충장치(코스피 1,000억↑ / 코스닥 600억↑) 충족 시 매출액 요건 면제 적용")

with kt4:
    proc = PROCEDURE_RULES[rms["market"]]
    st.markdown(f"**강화된 비재무·절차 효율화 점검 ({rms['market']} 기준)**")
    proc_df = pd.DataFrame([
        {"점검 항목": "2회 연속 감사의견 미달 (이의신청 불가 즉시상폐)", "현재 상태": "⛔ 해당 (즉시상폐)" if dart["감사의견_2연속미달"] else ("⚠️ 1회 미달/해소주의" if (dart["감사의견_비적정"] or dart["감사의견_해소후실질심사주의"]) else "✅ 정상")},
        {"점검 항목": "형식·실질 중복 병행심사 리스크 ('25.3월 시행)", "현재 상태": "🚨 병행심사 위험" if rms["parallel_review_risk"] else "✅ 해당없음"},
        {"점검 항목": "분할재상장 존속법인 심사 이력 ('25.7월 코스피 확대)", "현재 상태": f"⚠️ 공시 {len(dart['분할재상장이력'])}건" if dart["분할재상장이력"] else "✅ 해당없음"},
        {"점검 항목": "형식(이의신청) 심의단계 · 최대개선기간", "현재 상태": f"{proc['형식_심의']} / {proc['형식_개선']}"},
        {"점검 항목": "실질심사 심의단계 · 최대개선기간", "현재 상태": f"{proc['실질_심의']} / {proc['실질_개선']}"},
        {"점검 항목": "상장폐지 후 비상장거래 지원 ('26.1월 시행)", "현재 상태": "K-OTC 상장폐지기업부 6개월 거래지원 연계"},
    ])
    st.dataframe(style_status_rows(proc_df, "현재 상태"), use_container_width=True, hide_index=True)

# ==============================================================================
# SECTION 3: 5년간 재무제표 (연간 / 분기별 / 차트)
# ==============================================================================
st.markdown('<div class="sec-hdr">3. 5년간 재무제표 (연간 · 분기별) — 매출 · 영업이익 · 세전손익 · 순이익 · 부채/유보/자본잠식률</div>', unsafe_allow_html=True)

def build_annual_display(fin_dart, fin_naver):
    target_rows = [
        "매출액", "영업이익", "법인세차감전손익", "당기순이익",
        "자본총계", "자본금", "부채비율(%)", "유보율(%)", "자본잠식률(%)"
    ]
    if not fin_dart.empty:
        df_out = fin_dart.copy()
        if not fin_naver.empty and "유보율" in fin_naver.index:
            reserve_row = {}
            for col in df_out.columns:
                yr4 = str(col)[:4]
                matched = [nc for nc in fin_naver.columns if str(nc).startswith(yr4) and "(E)" not in str(nc)]
                reserve_row[col] = fin_naver.loc["유보율", matched[0]] if matched else np.nan
            df_out.loc["유보율(%)"] = pd.Series(reserve_row)
        else:
            df_out.loc["유보율(%)"] = np.nan
        return df_out.loc[[r for r in target_rows if r in df_out.index]]

    if not fin_naver.empty:
        df_n = fin_naver.rename(index={"부채비율": "부채비율(%)", "유보율": "유보율(%)"})
        return df_n.loc[[r for r in ["매출액", "영업이익", "당기순이익", "부채비율(%)", "유보율(%)"] if r in df_n.index]]
    return pd.DataFrame()


def build_quarter_display(fin_naver):
    if fin_naver.empty:
        return pd.DataFrame()
    df_q = fin_naver.rename(index={"부채비율": "부채비율(%)", "유보율": "유보율(%)"})
    return df_q.loc[[r for r in ["매출액", "영업이익", "당기순이익", "부채비율(%)", "유보율(%)"] if r in df_q.index]]


fin_annual_view = build_annual_display(dart["fin_5y_df"], naver["annual_df"])
fin_quarter_view = build_quarter_display(naver["quarter_df"])

tab_y, tab_q, tab_c = st.tabs(["📅 연간 5개년 재무제표 (DART+네이버)", "🗓️ 분기별 재무제표 (네이버증권)", "📈 실적 추이 차트"])

with tab_y:
    if not fin_annual_view.empty:
        st.caption("※ 단위: 금액(억원), 비율(%) | 법인세차감전손익·자본총계·자본금·자본잠식률은 DART 사업보고서 정밀 추출")
        st.dataframe(fin_annual_view.style.format("{:,.1f}", na_rep="-"), use_container_width=True)
    else:
        st.info("연간 재무제표 데이터가 없습니다.")

with tab_q:
    if not fin_quarter_view.empty:
        st.caption("※ 단위: 금액(억원), 비율(%) | 출처: 네이버증권 분기 재무정보")
        st.dataframe(fin_quarter_view.style.format("{:,.1f}", na_rep="-"), use_container_width=True)
    else:
        st.info("분기별 재무제표 데이터가 없습니다.")

with tab_c:
    if not fin_annual_view.empty and "매출액" in fin_annual_view.index:
        fig = go.Figure()
        x_cols = list(fin_annual_view.columns)
        fig.add_trace(go.Bar(name="매출액(억)", x=x_cols, y=fin_annual_view.loc["매출액"], marker_color="#3B82F6"))
        if "영업이익" in fin_annual_view.index:
            fig.add_trace(go.Bar(name="영업이익(억)", x=x_cols, y=fin_annual_view.loc["영업이익"], marker_color="#10B981"))
        if "당기순이익" in fin_annual_view.index:
            fig.add_trace(go.Scatter(name="당기순이익(억)", x=x_cols, y=fin_annual_view.loc["당기순이익"], mode="lines+markers", line=dict(color="#EF4444", width=2.5)))
        fig.update_layout(
            title=f"{naver['종목명']} 최근 5개년 실적 추이 (억원)",
            barmode="group", height=330, margin=dict(l=20, r=20, t=42, b=20),
            paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        st.plotly_chart(fig, use_container_width=True, theme="streamlit")
    else:
        st.info("차트 표시용 재무 데이터가 부족합니다.")

# ==============================================================================
# SECTION 4: 주요 공시 현황
# ==============================================================================
st.markdown('<div class="sec-hdr">4. 주요 공시 리스크 현황 (Open DART 실시간 파싱)</div>', unsafe_allow_html=True)

st.dataframe(pd.DataFrame([{
    "감사의견 (연속성포함)": dart["감사의견"],
    "관리종목 여부": dart["관리종목여부"],
    "투자환기 여부": dart["투자환기여부"],
    "상장폐지 위험": dart["상장폐지위험"],
    "최대주주 변경(1년)": f"{dart['최대주주변경횟수_1년']}회",
    "최대주주 담보공시(2년)": f"{len([x for x in dart['최대주주담보현황'] if x['유형']=='주식담보제공'])}건",
    "전환사채(CB) 총액": f"{dart['cb_total_eok']:,.1f}억원 ({rms['cb_ratio']:.1f}%)",
    "최근2년 벌점": f"{len(dart['벌점공시목록_2년'])}건 (적용 {max(dart['추정벌점합계'], manual_penalty):.1f}점)",
    "최근2년 소송/횡령·배임": f"{len(dart['소송횡령배임목록_2년'])}건",
}]), use_container_width=True, hide_index=True)

ct1, ct2, ct3, ct4 = st.tabs([
    f"💳 전환사채(CB) 발행내역 ({len(dart['cb_df'])}건)",
    f"🏛️ 최대주주 담보·변경 ({len(dart['최대주주담보현황'])}건)",
    f"⚖️ 최근 2년 벌점·불성실공시 ({len(dart['벌점공시목록_2년'])}건)",
    f"🚨 소송·횡령·배임·상폐위험 ({len(dart['소송횡령배임목록_2년']) + len(dart['위험공시전체'])}건)",
])

with ct1:
    if not dart["cb_df"].empty:
        st.dataframe(
            dart["cb_df"], use_container_width=True, hide_index=True,
            column_config={
                "공시링크": st.column_config.LinkColumn("DART 원문", display_text="공시보기"),
                "발행규모(억원)": st.column_config.NumberColumn(format="%.2f"),
                "전환가액(원)": st.column_config.NumberColumn(format="%d"),
                "전환주식수(주)": st.column_config.NumberColumn(format="%d"),
                "주식총수대비(%)": st.column_config.NumberColumn(format="%.2f%%"),
            },
        )
    else:
        st.success("최근 3년 내 만기 미도래 전환사채(CB) 발행 공시가 없습니다.")

with ct2:
    if dart["최대주주담보현황"]:
        st.dataframe(
            pd.DataFrame(dart["최대주주담보현황"]), use_container_width=True, hide_index=True,
            column_config={"링크": st.column_config.LinkColumn("DART 원문", display_text="공시보기")},
        )
    else:
        st.success("최근 2년 내 최대주주 변경 및 주식담보제공 관련 공시가 없습니다.")

with ct3:
    if dart["벌점공시목록_2년"]:
        st.dataframe(
            pd.DataFrame(dart["벌점공시목록_2년"]), use_container_width=True, hide_index=True,
            column_config={"링크": st.column_config.LinkColumn("DART 원문", display_text="공시보기")},
        )
    else:
        st.success("최근 2년 내 불성실공시법인 지정 및 벌점 공시가 없습니다.")

with ct4:
    sc1, sc2 = st.columns(2)
    with sc1:
        st.markdown("**소송 · 횡령 · 배임 공시 (최근 2년)**")
        if dart["소송횡령배임목록_2년"]:
            st.dataframe(
                pd.DataFrame(dart["소송횡령배임목록_2년"]), use_container_width=True, hide_index=True,
                column_config={"링크": st.column_config.LinkColumn("DART 원문", display_text="공시보기")},
            )
        else:
            st.success("최근 2년 내 소송·횡령·배임 관련 공시가 없습니다.")
    with sc2:
        st.markdown("**감사의견·관리·환기·상폐 위험공시**")
        if dart["위험공시전체"]:
            st.dataframe(
                pd.DataFrame(dart["위험공시전체"]), use_container_width=True, hide_index=True,
                column_config={"링크": st.column_config.LinkColumn("DART 원문", display_text="공시보기")},
            )
        else:
            st.success("감사의견 비적정·관리종목·상폐 위험 공시가 없습니다.")


# ==============================================================================
# SECTION 5: 주가변동 중요이슈 최근 기사 모니터링 (횡령·압수수색·소송·임상시험 등)
# ==============================================================================
st.markdown(
    f'<div class="sec-hdr">5. 주가변동 중요이슈 최근 기사 모니터링 (최근 {news_lookback_days}일 · 네이버증권 + 구글뉴스 실시간)</div>',
    unsafe_allow_html=True,
)

nm1, nm2, nm3, nm4, nm5 = st.columns(5)
nm1.metric("전체 중요이슈 기사", f"{news_data['total_issue_cnt']}건")
nm2.metric("🔴 횡령·배임·압수수색·수사", f"{news_data['cat_counts']['횡령·배임·압수수색·수사']}건")
nm3.metric("🔴 상폐·관리·감사의견·회생", f"{news_data['cat_counts']['상폐·관리·감사의견·회생']}건")
nm4.metric("🟠 소송·분쟁·제재·벌점", f"{news_data['cat_counts']['소송·분쟁·제재·벌점']}건")
nm5.metric("🟣 임상시험·바이오·인허가", f"{news_data['cat_counts']['임상시험·바이오·인허가']}건")

st.caption(
    f"※ **조회종목 직접대상 기사 정밀필터 적용:** 스캔 {news_data['source_stats']['네이버증권'] + news_data['source_stats']['구글뉴스']}건 "
    f"(네이버증권 {news_data['source_stats']['네이버증권']}건 + 구글뉴스 intitle {news_data['source_stats']['구글뉴스']}건) 중 "
    f"**본문 단순언급·시황묶음·타사비교 {news_data.get('filtered_out_cnt', 0)}건 자동 제외** → "
    f"직접대상 {len(news_data['all_news_df'])}건 (중요이슈 {news_data['total_issue_cnt']}건) 엄선"
)

issue_df = news_data["issue_df"]
all_news_df = news_data["all_news_df"]

high_legal_df = (
    issue_df[issue_df["이슈유형"].str.contains("횡령|상폐|소송", na=False)]
    if not issue_df.empty else issue_df
)
bio_clinical_df = (
    issue_df[issue_df["이슈유형"].str.contains("임상시험", na=False)]
    if not issue_df.empty else issue_df
)

nt1, nt2, nt3, nt4 = st.tabs([
    f"🔥 중요이슈 기사 전체 ({len(issue_df)}건)",
    f"🚨 횡령·압수수색·소송·상폐 ({len(high_legal_df)}건)",
    f"🧬 임상시험·바이오·인허가 ({len(bio_clinical_df)}건)",
    f"📰 최근 종목뉴스 전체 ({len(all_news_df)}건)",
])

news_col_cfg = {
    "위험등급": st.column_config.TextColumn("위험등급", width="small"),
    "대상구분": st.column_config.TextColumn("대상구분", width="small"),
    "이슈유형": st.column_config.TextColumn("이슈유형", width="medium"),
    "탐지키워드": st.column_config.TextColumn("탐지키워드", width="medium"),
    "보도일": st.column_config.TextColumn("보도일시", width="small"),
    "기사제목": st.column_config.TextColumn("기사제목", width="large"),
    "언론사": st.column_config.TextColumn("언론사", width="small"),
    "출처": st.column_config.TextColumn("출처", width="small"),
    "원문링크": st.column_config.LinkColumn("기사원문", display_text="기사보기", width="small"),
}

with nt1:
    if not issue_df.empty:
        st.dataframe(style_status_rows(issue_df, "위험등급"), use_container_width=True, hide_index=True, column_config=news_col_cfg)
    else:
        st.success(f"최근 {news_lookback_days}일 내 횡령·압수수색·소송·임상·상폐 등 주요 변동성 이슈 기사가 탐지되지 않았습니다.")

with nt2:
    if not high_legal_df.empty:
        st.dataframe(style_status_rows(high_legal_df, "위험등급"), use_container_width=True, hide_index=True, column_config=news_col_cfg)
    else:
        st.success(f"최근 {news_lookback_days}일 내 횡령·배임·압수수색·소송·상폐 관련 기사가 없습니다.")

with nt3:
    if not bio_clinical_df.empty:
        st.dataframe(style_status_rows(bio_clinical_df, "위험등급"), use_container_width=True, hide_index=True, column_config=news_col_cfg)
    else:
        st.info(f"최근 {news_lookback_days}일 내 임상시험·FDA·식약처 인허가 관련 기사가 없습니다.")

with nt4:
    if not all_news_df.empty:
        st.dataframe(style_status_rows(all_news_df, "위험등급"), use_container_width=True, hide_index=True, column_config=news_col_cfg)
    else:
        st.info("수집된 최근 종목 기사가 없습니다.")

# ==============================================================================
# SECTION 6: 스탁론 RMS 3단계 통합 검토의견 (절대불가 -> 허용요건 -> 담당자판단)
# ==============================================================================
st.markdown('<div class="sec-hdr">6. RMS 검토의견 (스탁론 리스크관리방안 3단계 심사표)</div>', unsafe_allow_html=True)

s_tab1, s_tab2, s_tab3 = st.tabs([
    f"① 절대불가요건 ({len(rms['absolute_fails'])}건 저촉)",
    "② 허용요건 점검 (사후보고 X · 담보/인출)",
    f"③ 담당자판단 ({len(rms['mgr_fails'])}/8건 · 3건↑불가)",
])

with s_tab1:
    abs_view_df = pd.DataFrame([
        {"절대불가 심사항목": k, "판정": "❌ 불가" if hit else "✅ 통과", "세부 확인내용": det}
        for k, hit, det in rms["abs_checks"]
    ])
    st.dataframe(style_status_rows(abs_view_df, "판정"), use_container_width=True, hide_index=True)
    if rms["p100_fails"]:
        st.error("**100% 집중투자 상품 기준 미달:** " + " / ".join(rms["p100_fails"]))

with s_tab2:
    ac1, ac2 = st.columns(2)
    with ac1:
        st.markdown("**(1) 담보인정 / 추가매수 허용요건 (사후보고 X)**")
        allow_view_df = pd.DataFrame([
            {"구분": a[0], "판정": a[1], "상세 근거": a[2]} for a in rms["allow_checks"]
        ])
        st.dataframe(style_status_rows(allow_view_df, "판정"), use_container_width=True, hide_index=True)
    with ac2:
        st.markdown("**(2) 현금인출 허용요건 시뮬레이션 (사이드바 값 기준)**")
        withdraw_view_df = pd.DataFrame([
            {
                "인출유형": "포트(최초잔고) 위반",
                "판정": "✅ 허용 가능" if rms["withdraw_port_ok"] else "❌ 요건 미충족",
                "기준": "인출액 10%↓ OR 인출후 한종목 70%↓ OR 시총 1조↑",
            },
            {
                "인출유형": "종목위반 인출",
                "판정": "✅ 허용 가능" if rms["withdraw_stock_ok"] else "❌ 요건 미충족",
                "기준": "인출후 매수불가종목 50%↓ AND 절대불가 미해당",
            },
        ])
        st.dataframe(style_status_rows(withdraw_view_df, "판정"), use_container_width=True, hide_index=True)

with s_tab3:
    mgr_view_df = pd.DataFrame([
        {"담당자판단 요건 (6억 이내 · 3개↑ 동시해당 시 불가)": k, "해당여부": "⚠️ 해당" if hit else "✅ 정상"}
        for k, hit in rms["mgr_checks"]
    ])
    st.dataframe(style_status_rows(mgr_view_df, "해당여부"), use_container_width=True, hide_index=True)
    if rms["extra_warnings"]:
        st.warning("**상폐제도 개선안 및 추가 모니터링 경보:**\n- " + "\n- ".join(rms["extra_warnings"]))

st.markdown("**📝 최종 RMS 통합 검토의견서 (품의·결재 복사용)**")
st.text_area("RMS 통합 검토의견서", value=rms["summary_text"], height=215, label_visibility="collapsed")

# ==============================================================================
# SECTION 7: 엑셀(.xlsx) 다운로드 & 구글 스프레드시트 팀 공유
# ==============================================================================
st.markdown('<div class="sec-hdr">7. 보고서 저장 및 구글 스프레드시트 공유</div>', unsafe_allow_html=True)

share_col1, share_col2 = st.columns([1.0, 1.25])

with share_col1:
    st.markdown("**📥 방법 1. 엑셀(.xlsx) · CSV 다운로드 (API 설정 없이 30초 공유)**")
    excel_bytes = build_single_stock_excel(
        naver, dart, rms, fin_annual_view, fin_quarter_view, news_data=news_data, krx_cls=krx_cls
    )
    fname_base = f"RMS_통합심사_{naver['종목명']}_{target_code}_{datetime.datetime.now().strftime('%Y%m%d')}"
    st.download_button(
        label=f"📥 [{naver['종목명']}] 통합 RMS·상폐심사 엑셀(.xlsx) 다운로드",
        data=excel_bytes,
        file_name=f"{fname_base}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary",
        use_container_width=True,
    )

    # 구글시트 1줄 빠른 붙여넣기용 CSV
    quick_csv_df = pd.DataFrame([{
        "심사일시": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "종목코드": naver["종목코드"],
        "종목명": naver["종목명"],
        "시장구분": rms["market"],
        "업종": naver["업종"],
        "전일종가(원)": naver["전일종가"],
        "전일시가총액(억원)": naver["전일시가총액_억원"],
        "5일평균거래량(주)": naver["5일평균거래량"],
        "PER": naver["PER"],
        "FWD_PER_12M": naver["FWD_PER_12M"],
        "감사의견": dart["감사의견"],
        "관리종목여부": dart["관리종목여부"],
        "CB총액(억원)": dart["cb_total_eok"],
        "시총대비CB비중(%)": round(rms["cb_ratio"], 2),
        "중요이슈기사(건)": news_data["total_issue_cnt"],
        "KRX분류판정": krx_cls["krx_grade"],
        "최종RMS판정": rms["verdict"],
        "개인별대출한도": rms["personal_limit"],
    }])
    st.download_button(
        label=f"📄 [{naver['종목명']}] 구글시트 빠른 가져오기용 CSV 다운로드",
        data=quick_csv_df.to_csv(index=False).encode("utf-8-sig"),
        file_name=f"{fname_base}_요약.csv",
        mime="text/csv",
        use_container_width=True,
    )

    st.info(
        "**💡 별도 API 없이 바로 공유하기:**\n"
        "1. 위 **엑셀(.xlsx) 다운로드** 버튼을 눌러 저장합니다.\n"
        "2. [Google Drive](https://drive.google.com)에 끌어다 올린 뒤 파일을 열어 상단 **`Google 스프레드시트로 열기`**를 클릭합니다.\n"
        "3. 우측 상단 **`공유`** 버튼으로 팀원에게 링크를 공유합니다."
    )

with share_col2:
    st.markdown("**☁️ 방법 2. 구글 스프레드시트 원클릭 자동 동기화 (내 계정 바로 저장)**")
    if not HAS_GSPREAD:
        st.warning(
            "구글 스프레드시트 원클릭 동기화를 사용하려면 명령 프롬프트(`cmd`)에서 아래 패키지를 1회 설치한 뒤 대시보드를 재실행해 주세요:\n\n"
            "`python -m pip install gspread google-auth`"
        )
    else:
        st.caption(
            "💡 **Google Drive API 403 오류 방지 구조:** 내 구글 계정에서 빈 시트를 만들고 서비스계정 이메일을 **편집자**로 공유한 뒤 "
            "URL을 넣으면 **Google Sheets API만으로** 즉시 동기화됩니다. (종목을 바꿔 조회해도 설정이 유지됩니다)"
        )

        # 세션 상태 유지 + Streamlit Cloud Secrets(gcp_service_account / DEFAULT_GSHEET_URL) 자동 연동
        if "gs_sa_info" not in st.session_state:
            try:
                st.session_state["gs_sa_info"] = dict(st.secrets["gcp_service_account"]) if "gcp_service_account" in st.secrets else None
            except Exception:
                st.session_state["gs_sa_info"] = None
        if "gs_sheet_url" not in st.session_state:
            st.session_state["gs_sheet_url"] = DEFAULT_GSHEET_URL

        sa_file = st.file_uploader(
            "① Google 서비스계정 JSON 키 파일 업로드",
            type=["json"],
            key="gs_sa_uploader",
        )
        if sa_file is not None:
            try:
                st.session_state["gs_sa_info"] = json.loads(sa_file.getvalue().decode("utf-8"))
            except Exception as je:
                st.error(f"JSON 키 파일 형식이 올바르지 않습니다: {je}")

        sa_info_parsed = st.session_state["gs_sa_info"]
        if sa_info_parsed:
            sa_email = sa_info_parsed.get("client_email", "")
            sa_pid = sa_info_parsed.get("project_id", "")
            if sa_email:
                st.markdown("**② 내 구글 시트 [공유 → 편집자]에 추가할 서비스계정 이메일 (복사):**")
                st.code(sa_email, language=None)
                st.markdown(
                    "👉 **[새 구글 스프레드시트 바로 만들기 (sheets.new)](https://sheets.new)** "
                    "→ 우측 상단 **`공유`** → 위 이메일을 **`편집자`**로 추가 후 URL 복사"
                )
                if sa_pid:
                    st.caption(
                        f"※ 최초 1회 [Google Sheets API 사용 설정 확인](https://console.cloud.google.com/apis/library/sheets.googleapis.com?project={sa_pid})이 켜져 있어야 합니다."
                    )

        sheet_url_input = st.text_input(
            "③ 내 구글 스프레드시트 URL 붙여넣기 (권장 · Drive API 불필요)",
            value=st.session_state["gs_sheet_url"],
            placeholder="https://docs.google.com/spreadsheets/d/...",
            help="내 구글 계정에서 만든 빈 시트 URL을 넣으면 본인 구글 드라이브에 바로 기록됩니다.",
        )
        st.session_state["gs_sheet_url"] = sheet_url_input

        opt_c1, opt_c2 = st.columns(2)
        append_history_log = opt_c1.checkbox(
            "📋 심사이력 누적로그 탭에 1행 추가",
            value=True,
            help="조회한 여러 종목의 심사 결과를 `00_심사이력_누적로그` 탭에 계속 쌓아 팀과 공유합니다.",
        )
        sync_detail_tabs = opt_c2.checkbox(
            "📑 현재 종목 상세표(10개 탭) 갱신",
            value=True,
            help="현재 종목의 요약·RMS·KRX기준·5년재무·CB·위험공시·이슈기사 전체 탭을 최신화합니다.",
        )

        share_emails_raw = st.text_input(
            "④ 추가 공유할 팀원 구글 이메일 (선택 · 비워두면 시트에서 직접 공유)",
            value="",
            placeholder="비워두셔도 됩니다 (필요시 쉼표로 구분 입력)",
        )

        if st.button(f"☁️ [{naver['종목명']}] 구글 스프레드시트로 지금 동기화", type="primary", use_container_width=True):
            if sa_info_parsed is None:
                st.error("먼저 ① Google 서비스계정 JSON 키 파일을 업로드해 주세요.")
            elif not append_history_log and not sync_detail_tabs:
                st.warning("최소 1개 이상의 동기화 옵션(심사이력 누적로그 또는 상세표 갱신)을 체크해 주세요.")
            elif not sheet_url_input.strip() and not share_emails_raw.strip():
                st.warning(
                    "⚠️ **구글 스프레드시트 URL이 비어 있습니다.**\n\n"
                    "URL을 비워두면 Google Drive API가 필요(403 오류 원인)하며 내 드라이브가 아닌 서비스계정에 저장됩니다.\n"
                    "1. 위 **[새 구글 스프레드시트 바로 만들기 (sheets.new)](https://sheets.new)** 를 눌러 내 계정에 빈 시트를 만듭니다.\n"
                    "2. 우측 상단 **`공유`**에서 ②의 서비스계정 이메일을 **`편집자`**로 추가합니다.\n"
                    "3. 시트 URL을 ③ 칸에 붙여넣고 다시 클릭해 주세요."
                )
            else:
                try:
                    emails = [e.strip() for e in share_emails_raw.split(",") if e.strip()]
                    with st.spinner(f"☁️ [{naver['종목명']}] 분석 데이터를 구글 스프레드시트에 동기화하는 중..."):
                        gs_url, synced_tabs, gs_warns = sync_single_stock_to_google_sheets(
                            naver, dart, rms, krx_cls, fin_annual_view, fin_quarter_view, news_data,
                            sa_info_parsed, sheet_url_input,
                            append_history_log=append_history_log,
                            sync_detail_tabs=sync_detail_tabs,
                            share_emails=emails,
                        )
                    st.success(f"✅ 구글 스프레드시트 동기화 완료! (반영 탭 {len(synced_tabs)}개: {', '.join(synced_tabs[:4])}{' 등' if len(synced_tabs) > 4 else ''})")
                    st.markdown(f"👉 **[동기화된 구글 스프레드시트 바로 열기]({gs_url})** *(우측 상단 `공유` 버튼으로 팀원에게 바로 공유하세요)*")
                    for w in gs_warns:
                        st.warning(w)
                except Exception as e:
                    cause_msg = str(e.__cause__ or e.__context__ or "")
                    err_msg = str(e) or cause_msg or repr(e)
                    if "DRIVE_API_OR_QUOTA_ERROR::" in err_msg:
                        st.error(err_msg.split("DRIVE_API_OR_QUOTA_ERROR::", 1)[1])
                    elif "sheets.googleapis.com" in err_msg or "Sheets API" in err_msg:
                        pid = sa_info_parsed.get("project_id", "")
                        st.error(
                            f"❌ Google Sheets API가 아직 활성화되지 않았습니다.\n\n"
                            f"아래 링크에서 **`사용(ENABLE)`** 버튼을 누른 뒤 1~2분 후 다시 시도해 주세요:\n"
                            f"https://console.cloud.google.com/apis/library/sheets.googleapis.com?project={pid}\n\n"
                            f"(상세 오류: {err_msg[:300]})"
                        )
                    elif "403" in err_msg or "PermissionError" in type(e).__name__ or "PERMISSION_DENIED" in err_msg:
                        sa_em = sa_info_parsed.get("client_email", "")
                        pid = sa_info_parsed.get("project_id", "")
                        st.error(
                            f"❌ 시트 편집 권한이 없거나 Google Sheets API가 꺼져 있습니다.\n\n"
                            f"1) 입력하신 구글 스프레드시트 우측 상단 **`공유`**에서 아래 이메일을 **`편집자`**로 추가했는지 확인해 주세요:\n"
                            f"   `{sa_em}`\n"
                            f"2) 프로젝트(`{pid}`)의 **Google Sheets API**가 **`사용`** 상태인지 확인해 주세요.\n\n"
                            f"(상세 오류: {err_msg[:300]})"
                        )
                    else:
                        st.error(f"동기화 중 오류가 발생했습니다: {err_msg}")



with st.expander("📱 모바일 · 외부 접속 및 종목별 바로가기 링크 안내"):
    encoded_nm = urllib.parse.quote(str(naver["종목명"]))
    st.markdown(
        f"- **현재 종목 바로가기 쿼리:** `?q={encoded_nm}` (배포된 대시보드 주소 뒤에 붙여서 카카오톡/메신저로 공유하면 모바일에서 바로 **`{naver['종목명']}`** 심사 화면이 열립니다)\n"
        "- **방법 A (24시간 무료 클라우드 접속 · 추천):** GitHub에 `rms_dashboard_2026-v9.py`와 `requirements.txt`를 올린 뒤 [Streamlit Community Cloud](https://share.streamlit.io)에서 무료 배포하면 고정 HTTPS 주소로 언제 어디서나 스마트폰 접속이 가능합니다.\n"
        "- **방법 B (사내 PC에서 즉시 외부 접속):** 함께 제공된 **`모바일_외부접속_실행.bat`**를 더블클릭하면 PC에서 대시보드와 Cloudflare 터널이 동시에 실행되어 외부·모바일 HTTPS 접속 주소(`https://xxxx.trycloudflare.com`)가 즉시 표시됩니다."
    )

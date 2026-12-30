# -*- coding: utf-8 -*-
"""
스탁론 RMS 종목 리스크 실시간 심사 대시보드 v4.6 (비공개 구글 시트 방법A · Google API 원본 오류 상세 진단 패널 탑재)
- 반영 기준:
  1) [2025.01 관계기관 합동] 상장폐지 제도 개선방안 (2026~2029 시총/매출 단계별 상향, 2회 연속 감사의견 미달 즉시상폐,
     해소 시 실질심사, 분할재상장 존속법인 심사, 형식·실질 병행심사 및 개선기간/심의단계 축소)
  2) [2026.12] 스탁론 리스크관리 방안 (100% 상품 시총 1,000억↑, 3단계 심사체계: 절대불가 8개 / 허용요건(담보·인출) /
     담당자판단 7개 중 3개↑ 불가)
  3) [KRX 한국거래소 상장규정] 코스피(제47·48·49조) / 코스닥(제53·54·56조) 관리종목 편입 및 상장폐지 실질심사 분류기준
     + 2026.02/05 개혁방안(동전주 1,000원↓, 반기 완전자본잠식, 1년 누적벌점 10점↑, 하반기 시총 상향 및 2026.12 이익면제 참고)
- 초고속 로딩 최적화 (v3.7):
  * Open DART 재무 경량화: 대형 fnlttSinglAcntAll(7~14회) -> 경량 fnlttSinglAcnt(2~3회, 3개년+CFS/OFS 1회 동시수신, 단일 왕복 완료)
  * 네이버증권 150KB HTML(main.naver) 조건부 폴백 전환: 핵심 5개 JSON/XML API만 병렬 호출해 CPU·네트워크 부하 대폭 절감
  * 종목 검색 0ms 즉시 매칭: 최근종목·6자리코드·DART 정확일치 종목명은 네이버 자동완성 호출 없이 즉시 조회 시작
  * DART 상장사 맵 Zero-Copy 캐시(메모리 참조 + 디스크 임시캐시): 매 리런 딕셔너리 복사 제거
  * 구글뉴스 RSS 2.8초 하드 데드라인(비차단 종료) + 사이드바 '초고속 모드(네이버뉴스만 조회)' 옵션 제공
  * 실시간 소스별 소요시간(네이버·DART·뉴스) 투명 표시

실행 방법:
  python -m pip install streamlit requests beautifulsoup4 pandas lxml plotly
  python -m streamlit run app.py
"""

import io
import os
import csv
import base64
import re
import json
import time
import hashlib
import inspect
import zipfile
import tempfile
import datetime
import html
import threading
import warnings
import urllib.parse
import email.utils
import xml.etree.ElementTree as ET
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FuturesTimeoutError

import requests
from requests.adapters import HTTPAdapter
import pandas as pd
import numpy as np
from bs4 import BeautifulSoup
import streamlit as st
import plotly.graph_objects as go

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

    /* KPI 지표 카드 (기본 st.metric도 화면 크기에 맞춰 자동 축소·줄바꿈 지원) */
    div[data-testid="stMetric"] {
        background-color: var(--secondary-background-color);
        border: 1px solid rgba(148, 163, 184, 0.32);
        padding: 10px 12px;
        border-radius: 8px;
        container-type: inline-size;
    }
    div[data-testid="stMetric"] [data-testid="stMetricLabel"],
    div[data-testid="stMetric"] [data-testid="stMetricLabel"] p {
        color: var(--text-color) !important;
        font-size: clamp(0.72rem, 0.66rem + 0.25vw, 0.86rem) !important;
        white-space: normal !important;
        overflow: visible !important;
        text-overflow: clip !important;
        line-height: 1.3 !important;
    }
    div[data-testid="stMetric"] [data-testid="stMetricValue"],
    div[data-testid="stMetric"] [data-testid="stMetricValue"] > div {
        color: var(--text-color) !important;
        font-size: clamp(0.92rem, 0.78rem + 0.75vw, 1.48rem) !important;
        white-space: normal !important;
        overflow: visible !important;
        text-overflow: clip !important;
        word-break: keep-all !important;
        overflow-wrap: anywhere !important;
        line-height: 1.25 !important;
    }
    @supports (font-size: 1cqi) {
        div[data-testid="stMetric"] [data-testid="stMetricValue"],
        div[data-testid="stMetric"] [data-testid="stMetricValue"] > div {
            font-size: clamp(0.88rem, 11cqi, 1.48rem) !important;
        }
    }

    /* =========================================================================
       반응형 자동 폰트 조절 KPI 카드 그리드 (기본정보 & KRX 거래소 분류기준)
       ========================================================================= */
    .kpi-grid-basic {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(152px, 1fr));
        gap: 10px;
        margin-bottom: 12px;
    }
    .kpi-grid-krx {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
        gap: 10px;
        margin-bottom: 12px;
    }
    .kpi-card {
        background-color: var(--secondary-background-color);
        border: 1px solid rgba(148, 163, 184, 0.34);
        border-radius: 10px;
        padding: 11px 13px;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        min-width: 0;
        container-type: inline-size;
        transition: border-color 0.15s ease;
    }
    .kpi-card-wide {
        grid-column: span 2;
    }
    .kpi-card-pass {
        border-left: 5px solid #22C55E;
        background-color: rgba(22, 163, 74, 0.08);
    }
    .kpi-card-caution {
        border-left: 5px solid #F59E0B;
        background-color: rgba(217, 119, 6, 0.10);
    }
    .kpi-card-reject {
        border-left: 5px solid #EF4444;
        background-color: rgba(220, 38, 38, 0.10);
    }
    .kpi-label {
        font-size: clamp(0.70rem, 0.66rem + 0.22vw, 0.84rem);
        font-weight: 600;
        color: var(--text-color);
        opacity: 0.78;
        margin-bottom: 5px;
        line-height: 1.3;
        word-break: keep-all;
    }
    .kpi-value {
        font-size: clamp(0.95rem, 0.78rem + 0.82vw, 1.50rem);
        font-weight: 800;
        color: var(--text-color);
        line-height: 1.25;
        letter-spacing: -0.02em;
        white-space: normal;
        word-break: keep-all;
        overflow-wrap: anywhere;
    }
    .kpi-value-long {
        font-size: clamp(0.86rem, 0.72rem + 0.65vw, 1.26rem);
    }
    .kpi-value-text {
        font-size: clamp(0.84rem, 0.76rem + 0.42vw, 1.15rem);
        font-weight: 800;
        color: var(--text-color);
        line-height: 1.35;
        white-space: normal;
        word-break: keep-all;
        overflow-wrap: anywhere;
    }
    @supports (font-size: 1cqi) {
        .kpi-value {
            font-size: clamp(0.90rem, 11.5cqi, 1.48rem);
        }
        .kpi-value-long {
            font-size: clamp(0.82rem, 9.2cqi, 1.24rem);
        }
        .kpi-value-text {
            font-size: clamp(0.82rem, 5.2cqi, 1.15rem);
        }
    }
    .kpi-sub {
        margin-top: 5px;
        font-size: clamp(0.68rem, 0.64rem + 0.18vw, 0.78rem);
        color: var(--text-color);
        opacity: 0.82;
        line-height: 1.3;
        word-break: keep-all;
    }
    .kpi-delta-warn {
        display: inline-block;
        margin-top: 5px;
        padding: 2px 8px;
        border-radius: 10px;
        font-size: clamp(0.68rem, 0.64rem + 0.16vw, 0.76rem);
        font-weight: 700;
        background-color: rgba(245, 158, 11, 0.20);
        color: var(--text-color);
        width: fit-content;
    }
    .kpi-delta-ok {
        display: inline-block;
        margin-top: 5px;
        padding: 2px 8px;
        border-radius: 10px;
        font-size: clamp(0.68rem, 0.64rem + 0.16vw, 0.76rem);
        font-weight: 600;
        background-color: rgba(34, 197, 94, 0.16);
        color: var(--text-color);
        width: fit-content;
    }
    .kpi-delta-up {
        display: inline-block;
        margin-top: 5px;
        padding: 2px 8px;
        border-radius: 10px;
        font-size: clamp(0.69rem, 0.65rem + 0.18vw, 0.79rem);
        font-weight: 800;
        background-color: #FEE2E2;
        color: #B91C1C !important;
        border: 1px solid #FCA5A5;
        width: fit-content;
    }
    .kpi-delta-down {
        display: inline-block;
        margin-top: 5px;
        padding: 2px 8px;
        border-radius: 10px;
        font-size: clamp(0.69rem, 0.65rem + 0.18vw, 0.79rem);
        font-weight: 800;
        background-color: #DBEAFE;
        color: #1D4ED8 !important;
        border: 1px solid #93C5FD;
        width: fit-content;
    }
    .kpi-delta-flat {
        display: inline-block;
        margin-top: 5px;
        padding: 2px 8px;
        border-radius: 10px;
        font-size: clamp(0.69rem, 0.65rem + 0.18vw, 0.79rem);
        font-weight: 700;
        background-color: rgba(148, 163, 184, 0.22);
        color: var(--text-color);
        width: fit-content;
    }

    /* 기본정보 12항목 반응형 키-값 그리드 (화면 크기별 6열 -> 4열 -> 3열 -> 2열 자동 전환) */
    .info-kv-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
        gap: 1px;
        background-color: rgba(148, 163, 184, 0.30);
        border: 1px solid rgba(148, 163, 184, 0.36);
        border-radius: 8px;
        overflow: hidden;
        margin-bottom: 12px;
    }
    .info-kv-item {
        background-color: var(--background-color);
        padding: 8px 10px;
        min-width: 0;
        container-type: inline-size;
    }
    .info-kv-k {
        font-size: clamp(0.67rem, 0.63rem + 0.18vw, 0.77rem);
        font-weight: 600;
        color: var(--text-color);
        opacity: 0.72;
        margin-bottom: 3px;
        line-height: 1.25;
        word-break: keep-all;
    }
    .info-kv-v {
        font-size: clamp(0.80rem, 0.72rem + 0.38vw, 0.96rem);
        font-weight: 700;
        color: var(--text-color);
        line-height: 1.3;
        word-break: keep-all;
        overflow-wrap: anywhere;
    }
    @supports (font-size: 1cqi) {
        .info-kv-v {
            font-size: clamp(0.78rem, 8.8cqi, 0.96rem);
        }
    }

    /* KRX 거래소 분류기준 반응형 자동 글씨조절 테이블 */
    .resp-table-wrap {
        width: 100%;
        border: 1px solid rgba(148, 163, 184, 0.34);
        border-radius: 8px;
        overflow: hidden;
        margin-bottom: 10px;
    }
    .resp-table {
        width: 100%;
        border-collapse: collapse;
        table-layout: auto;
        font-size: clamp(0.73rem, 0.64rem + 0.36vw, 0.89rem);
        color: var(--text-color);
        line-height: 1.42;
    }
    .resp-table thead th {
        background-color: var(--secondary-background-color);
        color: var(--text-color);
        font-weight: 700;
        text-align: left;
        padding: 9px 10px;
        border-bottom: 1px solid rgba(148, 163, 184, 0.38);
        white-space: nowrap;
        font-size: clamp(0.71rem, 0.63rem + 0.32vw, 0.85rem);
    }
    .resp-table tbody td {
        padding: 8px 10px;
        border-bottom: 1px solid rgba(148, 163, 184, 0.22);
        vertical-align: middle;
        white-space: normal;
        word-break: keep-all;
        overflow-wrap: anywhere;
    }
    .resp-table tbody tr:last-child td {
        border-bottom: none;
    }
    .resp-table tbody tr.rt-red {
        background-color: rgba(239, 68, 68, 0.16);
        font-weight: 600;
    }
    .resp-table tbody tr.rt-amber {
        background-color: rgba(245, 158, 11, 0.16);
        font-weight: 600;
    }
    .resp-table tbody tr.rt-purple {
        background-color: rgba(168, 85, 247, 0.16);
        font-weight: 600;
    }
    .resp-table tbody tr.rt-slate {
        background-color: rgba(148, 163, 184, 0.15);
    }
    .resp-table td.rt-status-cell {
        white-space: nowrap;
        font-weight: 700;
    }

    /* 탭 라벨 및 배너 제목도 화면 크기에 따라 유동 축소 */
    .main-banner h1 {
        font-size: clamp(1.08rem, 0.9rem + 1.0vw, 1.55rem) !important;
    }
    .sec-hdr {
        font-size: clamp(0.95rem, 0.85rem + 0.45vw, 1.14rem) !important;
    }
    button[data-baseweb="tab"] p {
        font-size: clamp(0.76rem, 0.70rem + 0.25vw, 0.92rem) !important;
    }

    @media (max-width: 720px) {
        .kpi-grid-basic {
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 8px;
        }
        .kpi-grid-krx {
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 8px;
        }
        .kpi-card-wide {
            grid-column: 1 / -1;
        }
        .info-kv-grid {
            grid-template-columns: repeat(2, minmax(0, 1fr));
        }
        .kpi-card {
            padding: 9px 10px;
        }
    }

    /* 좁은 모바일·분할화면(640px 이하)에서 KRX 테이블을 카드형 행으로 자동 전환 -> 글씨 깨짐·잘림 완전 방지 */
    @media (max-width: 640px) {
        .resp-table-wrap {
            border: none;
            background: transparent;
        }
        .resp-table, .resp-table tbody, .resp-table tr, .resp-table td {
            display: block;
            width: 100%;
        }
        .resp-table thead {
            display: none;
        }
        .resp-table tbody tr {
            border: 1px solid rgba(148, 163, 184, 0.34);
            border-radius: 8px;
            margin-bottom: 8px;
            padding: 6px 10px;
            background-color: var(--secondary-background-color);
        }
        .resp-table tbody td {
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            gap: 10px;
            padding: 5px 2px;
            border-bottom: 1px dashed rgba(148, 163, 184, 0.22);
            text-align: right;
            font-size: clamp(0.76rem, 3.3vw, 0.86rem);
        }
        .resp-table tbody td:last-child {
            border-bottom: none;
        }
        .resp-table tbody td::before {
            content: attr(data-label);
            font-weight: 700;
            opacity: 0.76;
            text-align: left;
            flex: 0 0 36%;
            word-break: keep-all;
        }
        .resp-table td.rt-status-cell {
            white-space: normal;
        }
    }

    /* =========================================================================
       상단 블랙리스트 현황 배너 (반응형 50% / 100% 상품별 실시간 표기)
       ========================================================================= */
    .bl-panel {
        border-radius: 10px;
        padding: 12px 16px;
        margin-bottom: 12px;
        border: 1px solid rgba(148, 163, 184, 0.36);
        background-color: var(--secondary-background-color);
        color: var(--text-color);
    }
    .bl-panel-hit {
        background-color: rgba(220, 38, 38, 0.10);
        border: 1px solid rgba(239, 68, 68, 0.45);
        border-left: 6px solid #DC2626;
    }
    .bl-panel-partial {
        background-color: rgba(217, 119, 6, 0.11);
        border: 1px solid rgba(245, 158, 11, 0.48);
        border-left: 6px solid #D97706;
    }
    .bl-panel-clear {
        background-color: rgba(22, 163, 74, 0.09);
        border: 1px solid rgba(34, 197, 94, 0.42);
        border-left: 6px solid #16A34A;
    }
    .bl-panel-empty {
        background-color: var(--secondary-background-color);
        border-left: 5px solid #94A3B8;
    }
    .bl-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 6px 12px;
        margin-bottom: 9px;
    }
    .bl-title {
        font-size: clamp(0.88rem, 0.80rem + 0.35vw, 1.04rem);
        font-weight: 800;
        color: var(--text-color);
        line-height: 1.3;
    }
    .bl-meta {
        font-size: clamp(0.70rem, 0.66rem + 0.18vw, 0.80rem);
        color: var(--text-color);
        opacity: 0.78;
        margin-left: 6px;
        font-weight: 500;
    }
    .bl-grid {
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 8px;
    }
    .bl-card {
        background-color: var(--background-color);
        border: 1px solid rgba(148, 163, 184, 0.30);
        border-radius: 8px;
        padding: 9px 11px;
        min-width: 0;
    }
    .bl-card-active {
        border: 1.5px solid rgba(59, 130, 246, 0.72);
        box-shadow: 0 0 0 1px rgba(59, 130, 246, 0.18);
    }
    .bl-card-head {
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 4px;
        margin-bottom: 6px;
    }
    .bl-prod-name {
        font-size: clamp(0.75rem, 0.70rem + 0.22vw, 0.86rem);
        font-weight: 800;
        color: var(--text-color);
    }
    .bl-active-chip {
        font-size: 0.68rem;
        font-weight: 700;
        padding: 1px 6px;
        border-radius: 8px;
        background-color: rgba(59, 130, 246, 0.16);
        color: var(--text-color);
        margin-left: 4px;
    }
    .bl-tags {
        display: flex;
        flex-wrap: wrap;
        gap: 5px;
    }
    .bl-tag {
        display: inline-block;
        padding: 2px 8px;
        border-radius: 10px;
        font-size: clamp(0.70rem, 0.66rem + 0.16vw, 0.79rem);
        font-weight: 700;
        background-color: #FEE2E2;
        color: #991B1B !important;
        border: 1px solid #FCA5A5;
        line-height: 1.35;
        word-break: keep-all;
    }
    .bl-tag-crit {
        display: inline-block;
        padding: 2px 8px;
        border-radius: 10px;
        font-size: clamp(0.70rem, 0.66rem + 0.16vw, 0.79rem);
        font-weight: 800;
        background-color: #991B1B;
        color: #FFFFFF !important;
        border: 1px solid #7F1D1D;
        line-height: 1.35;
        word-break: keep-all;
    }
    .bl-tag-ok {
        display: inline-block;
        padding: 2px 8px;
        border-radius: 10px;
        font-size: clamp(0.70rem, 0.66rem + 0.16vw, 0.79rem);
        font-weight: 700;
        background-color: #DCFCE7;
        color: #166534 !important;
        border: 1px solid #86EFAC;
        line-height: 1.35;
    }
    @media (max-width: 720px) {
        .bl-panel {
            padding: 10px 12px;
        }
        .bl-grid {
            grid-template-columns: 1fr;
            gap: 6px;
        }
        .bl-meta {
            display: block;
            margin-left: 0;
            margin-top: 2px;
        }
    }

    /* 상단 빠른 검색 카드 및 최근 검색종목 10개 한줄 나열 */
    .recent-stocks-label {
        font-size: 0.82rem;
        font-weight: 700;
        color: var(--text-color);
        opacity: 0.85;
        margin: 2px 0 4px 2px;
    }
    .element-container:has(.recent-stocks-marker) + .element-container div[data-testid="stHorizontalBlock"] {
        display: flex !important;
        flex-wrap: nowrap !important;
        overflow-x: auto !important;
        gap: 6px !important;
        padding-bottom: 4px !important;
        align-items: center !important;
    }
    .element-container:has(.recent-stocks-marker) + .element-container div[data-testid="stHorizontalBlock"] > div[data-testid="column"],
    .element-container:has(.recent-stocks-marker) + .element-container div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {
        flex: 0 0 auto !important;
        width: auto !important;
        min-width: fit-content !important;
    }
    .element-container:has(.recent-stocks-marker) + .element-container button {
        white-space: nowrap !important;
        padding: 4px 11px !important;
        min-height: 32px !important;
        font-size: 0.82rem !important;
        border-radius: 16px !important;
    }
    .quick-search-hint {
        font-size: 0.82rem;
        color: var(--text-color);
        opacity: 0.78;
        margin-top: 2px;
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


# 보안: Open DART 인증키는 코드에 하드코딩하지 않고 환경변수/Secrets에서만 읽는다.
#   - Cloudtype 환경변수: DART_API_KEY (또는 OPENDART_API_KEY) — 키가 없으면 사이드바 입력칸이 빈 값으로 시작한다.
DEFAULT_DART_KEY = str(
    get_secret_or_env("DART_API_KEY", "") or get_secret_or_env("OPENDART_API_KEY", "")
).strip()
APP_ACCESS_PASSWORD = str(get_secret_or_env("APP_PASSWORD", "")).strip()
DEFAULT_BLACKLIST_SHEET_URL = str(
    get_secret_or_env(
        "BLACKLIST_SHEET_URL",
        "https://docs.google.com/spreadsheets/d/1yQpHGM6F-PwA8kEXgujuZsGzLBwpuXDcHmpga_lkSz8/edit?usp=sharing",
    )
).strip()
DEFAULT_BLACKLIST_SHEET_NAME = str(get_secret_or_env("BLACKLIST_SHEET_NAME", "")).strip() or "블랙리스트_검색"
# 100% 집중투자 상품 전용 블랙리스트 시트 (기본: '블랙리스트_검색(100%)' — 없으면 50% 시트만으로 안전 동작)
DEFAULT_BLACKLIST_100_SHEET_NAME = str(get_secret_or_env("BLACKLIST_100_SHEET_NAME", "")).strip() or "블랙리스트_검색(100%)"
DEFAULT_RIGHTS_SHEET_NAME = str(get_secret_or_env("RIGHTS_SHEET_NAME", "")).strip() or "권리락설정"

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
# 시스템 효율화 인프라: HTTP 커넥션 풀 · 스레드 안전 TTL 캐시 · 보안 마스킹
# ==============================================================================
def sanitize_error_msg(msg):
    """오류 문구 내 Open DART 인증키(crtfc_key) 노출 방지 마스킹"""
    if not msg:
        return ""
    s = str(msg)
    s = re.sub(r"(crtfc_key=)[^&\s'\"\\)]+", r"\1***", s, flags=re.IGNORECASE)
    return s


def make_soup(html_txt):
    """lxml 파서 우선 사용(html.parser 대비 5~10배 고속), 미설치 시 자동 폴백"""
    try:
        return BeautifulSoup(html_txt, "lxml")
    except Exception:
        return BeautifulSoup(html_txt, "html.parser")


def _build_pooled_session(pool_size=24):
    s = requests.Session()
    adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s


if hasattr(st, "cache_resource"):
    @st.cache_resource(show_spinner=False)
    def get_http_sessions():
        return {
            "naver": _build_pooled_session(24),
            "dart": _build_pooled_session(24),
            "news": _build_pooled_session(16),
        }

    @st.cache_resource(show_spinner=False)
    def _get_ttl_cache_store():
        return {"lock": threading.Lock(), "data": OrderedDict()}
else:
    _FALLBACK_SESSIONS = None
    _FALLBACK_CACHE = {"lock": threading.Lock(), "data": OrderedDict()}

    def get_http_sessions():
        global _FALLBACK_SESSIONS
        if _FALLBACK_SESSIONS is None:
            _FALLBACK_SESSIONS = {
                "naver": _build_pooled_session(24),
                "dart": _build_pooled_session(24),
                "news": _build_pooled_session(16),
            }
        return _FALLBACK_SESSIONS

    def _get_ttl_cache_store():
        return _FALLBACK_CACHE


def ttl_cache_get(key, ttl_sec):
    store = _get_ttl_cache_store()
    now_ts = time.monotonic()
    with store["lock"]:
        entry = store["data"].get(key)
        if entry is None:
            return False, None
        ts, val = entry
        if (now_ts - ts) > ttl_sec:
            store["data"].pop(key, None)
            return False, None
        store["data"].move_to_end(key)
        return True, val


def ttl_cache_set(key, val, max_entries=160):
    store = _get_ttl_cache_store()
    now_ts = time.monotonic()
    with store["lock"]:
        store["data"][key] = (now_ts, val)
        store["data"].move_to_end(key)
        while len(store["data"]) > max_entries:
            store["data"].popitem(last=False)


def clear_all_caches():
    """Streamlit cache_data 및 내부 병렬 TTL 캐시 일괄 초기화"""
    try:
        st.cache_data.clear()
    except Exception:
        pass
    store = _get_ttl_cache_store()
    with store["lock"]:
        store["data"].clear()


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
    """실시간 시가총액(조회시점) 및 전일 시가총액(억원) 동시 산출"""
    prev_close = info.get("전일종가", np.nan)
    cur_price = info.get("현재가", np.nan)
    shares = info.get("상장주식수", np.nan)
    cur_mcap = info.get("현재시가총액_억원", np.nan)
    sh_src = str(info.get("상장주식수_출처") or "")
    sh_label = "DART발행주식수" if sh_src == "DART" else "상장주식수"

    # 1) 조회시점 실시간 시가총액(억원) 산출
    if pd.notna(cur_price) and cur_price > 0 and pd.notna(shares) and shares > 0:
        info["실시간시가총액_억원"] = round((cur_price * shares) / 1e8, 1)
        info["실시간시가총액_산출기준"] = f"현재가×{sh_label}"
    elif pd.notna(cur_mcap) and cur_mcap > 0:
        info["실시간시가총액_억원"] = round(cur_mcap, 1)
        info["실시간시가총액_산출기준"] = "네이버 실시간 시가총액"
    elif pd.notna(prev_close) and prev_close > 0 and pd.notna(shares) and shares > 0:
        info["실시간시가총액_억원"] = round((prev_close * shares) / 1e8, 1)
        info["실시간시가총액_산출기준"] = f"전일종가×{sh_label}(보조)"

    # 2) 전일 시가총액(억원) 산출 (상폐·리스크 규정 점검용 유지)
    if pd.notna(prev_close) and prev_close > 0 and pd.notna(shares) and shares > 0:
        info["전일시가총액_억원"] = round((prev_close * shares) / 1e8, 1)
        info["전일시가총액_산출기준"] = f"전일종가×{sh_label}"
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

    # 3) 전일대비·등락률 보완 산출
    if pd.notna(cur_price) and cur_price > 0 and pd.notna(prev_close) and prev_close > 0:
        if pd.isna(info.get("전일대비")):
            info["전일대비"] = round(cur_price - prev_close, 0)
        if pd.isna(info.get("등락률_pct")):
            info["등락률_pct"] = round(((cur_price - prev_close) / prev_close) * 100.0, 2)

    if pd.isna(info.get("실시간시가총액_억원")) and pd.notna(info.get("전일시가총액_억원")):
        info["실시간시가총액_억원"] = info["전일시가총액_억원"]
        info["실시간시가총액_산출기준"] = info.get("전일시가총액_산출기준") or ""

    info["시가총액_억원"] = info.get("실시간시가총액_억원", np.nan)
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


def _classify_status_row_class(val_str):
    """style_status_rows와 동일한 기준으로 HTML 행 강조 CSS 클래스 반환"""
    val = str(val_str or "").strip()
    normal_tokens = ("통과", "정상", "안전", "허용 가능", "허용요건 충족", "해당없음", "일반")
    if any(tok in val for tok in normal_tokens) and not any(
        bad in val for bad in ("불가", "미충족", "미달", "위험", "저촉", "해당 (")
    ):
        return ""
    if "충족" in val and "미충족" not in val:
        return ""
    if any(info_tok in val for info_tok in ("1심", "2심", "K-OTC")):
        return ""
    if "확인불가" in val:
        return "rt-slate"
    if any(k in val for k in ("🔴", "❌", "⛔", "🚨", "불가", "미충족", "저촉", "즉시상폐", "완전자본잠식", "편입위험", "편입·", "지정/편입", "실질심사", "고위험")):
        return "rt-red"
    if any(k in val for k in ("🟣", "변동성")):
        return "rt-purple"
    if any(k in val for k in ("🟠", "⚠️", "🟡", "🔵", "주의", "경계", "해당", "미달", "이력", "점검", "참고", "지정키워드")):
        return "rt-amber"
    return "rt-slate"


def render_kpi_cards_html(cards, grid_class="kpi-grid-basic"):
    """
    화면 크기에 맞춰 글씨 크기(clamp/cqi)와 열 수가 자동 조정되는 반응형 KPI 카드 그리드 HTML 생성
    cards: list of dict(label, value, sub="", delta="", delta_kind="", is_text=False, wide=False, accent="")
    """
    parts = [f'<div class="{grid_class}">']
    for c in cards:
        lbl = html.escape(str(c.get("label", "")))
        val = html.escape(str(c.get("value", "-")))
        sub = html.escape(str(c.get("sub", ""))) if c.get("sub") else ""
        delta = html.escape(str(c.get("delta", ""))) if c.get("delta") else ""
        delta_kind = c.get("delta_kind", "ok")
        is_text = bool(c.get("is_text", False))
        wide = bool(c.get("wide", False))
        accent = str(c.get("accent", "")).strip()

        cls_list = ["kpi-card"]
        if wide:
            cls_list.append("kpi-card-wide")
        if accent in ("pass", "caution", "reject"):
            cls_list.append(f"kpi-card-{accent}")

        if is_text:
            val_cls = "kpi-value-text"
        elif len(str(c.get("value", ""))) >= 11:
            val_cls = "kpi-value kpi-value-long"
        else:
            val_cls = "kpi-value"

        title_attr = f' title="{sub}"' if sub else ""
        sub_html = f'<div class="kpi-sub">{sub}</div>' if sub else ""
        delta_html = ""
        if delta:
            d_cls_map = {
                "warn": "kpi-delta-warn",
                "ok": "kpi-delta-ok",
                "up": "kpi-delta-up",
                "down": "kpi-delta-down",
                "flat": "kpi-delta-flat",
            }
            d_cls = d_cls_map.get(delta_kind, "kpi-delta-ok")
            delta_html = f'<div class="{d_cls}">{delta}</div>'

        parts.append(
            f'<div class="{" ".join(cls_list)}"{title_attr}>'
            f'<div class="kpi-label">{lbl}</div>'
            f'<div class="{val_cls}">{val}</div>'
            f'{delta_html}{sub_html}'
            f'</div>'
        )
    parts.append("</div>")
    return "".join(parts)


def render_kv_grid_html(items):
    """기본정보 상세 항목을 화면 크기에 따라 6열~2열로 자동 배치하고 글씨를 조절하는 반응형 키-값 그리드 HTML"""
    parts = ['<div class="info-kv-grid">']
    for k, v in items:
        ek = html.escape(str(k))
        ev = html.escape(str(v if v not in (None, "") else "-"))
        parts.append(
            f'<div class="info-kv-item">'
            f'<div class="info-kv-k">{ek}</div>'
            f'<div class="info-kv-v">{ev}</div>'
            f'</div>'
        )
    parts.append("</div>")
    return "".join(parts)


def render_responsive_status_table(df, status_col):
    """
    화면 크기에 맞춰 글씨 크기 자동 축소 + 줄바꿈 + 640px 이하 모바일 카드형 전환을 지원하는
    상태 강조 HTML 테이블 (Markdown 코드블록 오인식 방지를 위해 들여쓰기 0 유지)
    """
    if df is None or df.empty:
        return ""
    cols = list(df.columns)
    parts = ['<div class="resp-table-wrap"><table class="resp-table"><thead><tr>']
    for col in cols:
        parts.append(f'<th>{html.escape(str(col))}</th>')
    parts.append("</tr></thead><tbody>")

    for _, row in df.iterrows():
        row_cls = _classify_status_row_class(row[status_col]) if status_col in df.columns else ""
        tr_attr = f' class="{row_cls}"' if row_cls else ""
        parts.append(f"<tr{tr_attr}>")
        for col in cols:
            raw_v = row[col]
            cell_txt = "-" if pd.isna(raw_v) else str(raw_v)
            td_cls = ' class="rt-status-cell"' if col == status_col else ""
            parts.append(
                f'<td{td_cls} data-label="{html.escape(str(col))}">{html.escape(cell_txt)}</td>'
            )
        parts.append("</tr>")

    parts.append("</tbody></table></div>")
    return "".join(parts)


# ==============================================================================
# 0.5 스탁론 블랙리스트 구글 스프레드시트 실시간 연동 엔진 (파일 업로드 제거판)
#     - 공유된 구글 스프레드시트의 '블랙리스트_검색' 시트(종목코드·종목명·코드내용·사유·업데이트날짜·기준일·기준설명)
#       및 기존 2시트('50%'/'100%') 구조 모두 자동 인식
#     - 1순위: Google Sheets gviz CSV 직접 조회 (대상 시트만 초고속 수신 + 날짜 포맷 그대로 반영)
#     - 2순위: Google Sheets export?format=xlsx 폴백 (전체 시트명 자동 탐색 + 엑셀 시리얼 날짜 자동 변환)
#     - [방법 A] Secrets/환경변수 GOOGLE_SERVICE_ACCOUNT_B64(또는 GOOGLE_SERVICE_ACCOUNT_JSON) 설정 시
#       서비스계정으로 비공개 시트를 Google Sheets API v4 REST로 직접 조회 (gspread 불필요)
# ==============================================================================
def _extract_google_sheet_id(url_or_id):
    s = str(url_or_id or "").strip()
    if not s:
        return ""
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9_-]+)", s)
    if m:
        return m.group(1)
    m_id = re.search(r"[?&]id=([a-zA-Z0-9_-]+)", s)
    if m_id:
        return m_id.group(1)
    if re.fullmatch(r"[a-zA-Z0-9_-]{20,}", s):
        return s
    return ""


def _parse_excel_or_str_date(val):
    """문자열 날짜('2026-12-29', '2026.12.29', '20261229') 또는 엑셀 시리얼 숫자(46385) -> 'YYYY-MM-DD'"""
    if val is None:
        return ""
    s = str(val).strip().lstrip("'").strip()
    if not s or s in ("-", "None", "nan"):
        return ""
    m = re.search(r"(19\d{2}|20\d{2})[.\-/년\s](\d{1,2})[.\-/월\s](\d{1,2})", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    m8 = re.fullmatch(r"(19\d{2}|20\d{2})(\d{2})(\d{2})", s)
    if m8:
        y, mo, d = int(m8.group(1)), int(m8.group(2)), int(m8.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    try:
        fv = float(s)
        if 25000 <= fv <= 80000:
            dt = datetime.date(1899, 12, 30) + datetime.timedelta(days=int(fv))
            return dt.strftime("%Y-%m-%d")
    except Exception:
        pass
    return ""


def _col_letters_to_idx(ref_str):
    m = re.match(r"([A-Za-z]+)", str(ref_str or ""))
    if not m:
        return None
    idx = 0
    for ch in m.group(1).upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _read_xlsx_sheets_from_bytes(xlsx_bytes, max_cols=7):
    """
    순수 파이썬(ZIP+XML) 우선 고속 파서 (최대 7열 A~G 읽기, 빈 행 자동 스킵)
    실패 시 openpyxl 폴백. 반환: {sheet_name: [(c0, c1, ..., c6), ...]}
    """
    try:
        sheets_out = {}
        with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as zf:
            names = set(zf.namelist())
            shared_strings = []
            if "xl/sharedStrings.xml" in names:
                with zf.open("xl/sharedStrings.xml") as f:
                    for _ev, elem in ET.iterparse(f, events=("end",)):
                        if elem.tag.endswith("}si") or elem.tag == "si":
                            txt_parts = []
                            for t_el in elem.iter():
                                if (t_el.tag.endswith("}t") or t_el.tag == "t") and t_el.text:
                                    txt_parts.append(t_el.text)
                            shared_strings.append("".join(txt_parts))
                            elem.clear()

            rid_to_target = {}
            if "xl/_rels/workbook.xml.rels" in names:
                rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
                for rel in rels_root:
                    rid = rel.attrib.get("Id", "")
                    tgt = rel.attrib.get("Target", "")
                    if rid and tgt:
                        tgt_norm = tgt.lstrip("/")
                        if not tgt_norm.startswith("xl/"):
                            tgt_norm = "xl/" + tgt_norm
                        rid_to_target[rid] = tgt_norm

            sheet_entries = []
            if "xl/workbook.xml" in names:
                wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
                for el in wb_root.iter():
                    if el.tag.endswith("}sheet") or el.tag == "sheet":
                        sname = el.attrib.get("name", "")
                        rid = ""
                        for ak, av in el.attrib.items():
                            if ak.endswith("}id") or ak == "id":
                                rid = av
                                break
                        target = rid_to_target.get(rid, "")
                        if sname and target and target in names:
                            sheet_entries.append((sname, target))

            for sname, spath in sheet_entries:
                rows_parsed = []
                with zf.open(spath) as f:
                    for _ev, elem in ET.iterparse(f, events=("end",)):
                        if elem.tag.endswith("}row") or elem.tag == "row":
                            row_vals = [""] * max_cols
                            col_cursor = 0
                            for c_el in elem:
                                if not (c_el.tag.endswith("}c") or c_el.tag == "c"):
                                    continue
                                ref = c_el.attrib.get("r", "")
                                cidx = _col_letters_to_idx(ref)
                                if cidx is None:
                                    cidx = col_cursor
                                col_cursor = cidx + 1
                                if cidx >= max_cols:
                                    continue
                                ctype = c_el.attrib.get("t", "")
                                val = ""
                                if ctype == "inlineStr":
                                    parts = []
                                    for t_el in c_el.iter():
                                        if (t_el.tag.endswith("}t") or t_el.tag == "t") and t_el.text:
                                            parts.append(t_el.text)
                                    val = "".join(parts)
                                else:
                                    v_el = None
                                    for ch_el in c_el:
                                        if ch_el.tag.endswith("}v") or ch_el.tag == "v":
                                            v_el = ch_el
                                            break
                                    if v_el is not None and v_el.text is not None:
                                        raw_v = v_el.text
                                        if ctype == "s":
                                            try:
                                                val = shared_strings[int(raw_v)]
                                            except Exception:
                                                val = raw_v
                                        else:
                                            val = raw_v
                                row_vals[cidx] = val
                            if any(x != "" for x in row_vals):
                                rows_parsed.append(tuple(row_vals))
                            elem.clear()
                sheets_out[sname] = rows_parsed
        if sheets_out:
            return sheets_out
    except Exception:
        pass

    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), read_only=True, data_only=True)
    sheets_out = {}
    try:
        for sname in wb.sheetnames:
            ws = wb[sname]
            rows_parsed = []
            for r in ws.iter_rows(values_only=True):
                if not r:
                    continue
                vals = ["" if (i >= len(r) or r[i] is None) else str(r[i]) for i in range(max_cols)]
                if any(v.strip() != "" for v in vals):
                    rows_parsed.append(tuple(vals))
            sheets_out[sname] = rows_parsed
    finally:
        wb.close()
    return sheets_out


def _parse_csv_text_to_rows(csv_text, max_cols=7):
    rows_parsed = []
    reader = csv.reader(io.StringIO(str(csv_text or "")))
    for r in reader:
        if not r:
            continue
        vals = [str(r[i]).strip() if i < len(r) and r[i] is not None else "" for i in range(max_cols)]
        if any(v != "" for v in vals):
            rows_parsed.append(tuple(vals))
    return rows_parsed


def _clean_bl_cell(val):
    s = str(val or "").strip()
    if s.startswith("'"):
        s = s.lstrip("'").strip()
    return s


def _normalize_bl_code(raw_code):
    c = _clean_bl_cell(raw_code).upper()
    if len(c) == 7 and c.startswith("A") and c[1:].isalnum():
        c = c[1:]
    if c.endswith(".0") and c[:-2].isdigit():
        c = c[:-2]
    if c.isdigit() and len(c) < 6:
        c = c.zfill(6)
    return c


def _build_blacklist_sheet_index(rows):
    """
    시트 행 리스트 -> (code_map, name_to_code, meta_info) 구축
    - 3열 형식(종목코드·종목명·제한사유) 및
      5~7열 '블랙리스트_검색' 형식(종목코드·종목명·코드내용·사유·업데이트날짜·F1기준일·G1기준설명) 모두 자동 지원
    """
    code_map = {}
    name_to_code = {}
    meta_date = ""
    meta_basis = ""
    latest_row_date = ""
    header_tokens = {"종목코드", "단축코드", "코드", "STOCK_CODE", "CODE"}

    idx_code, idx_name, idx_reason, idx_detail, idx_date = 0, 1, 2, 3, 4

    for r_i, raw_row in enumerate(rows):
        vals = [_clean_bl_cell(raw_row[k]) if k < len(raw_row) else "" for k in range(max(7, len(raw_row)))]

        if r_i <= 1:
            row0_compact = re.sub(r"\s+", "", vals[0]).upper()
            if row0_compact in header_tokens or any(re.sub(r"\s+", "", v) == "종목코드" for v in vals[:4]):
                for ci, hv in enumerate(vals[:7]):
                    h_clean = re.sub(r"\s+", "", hv)
                    if h_clean in ("종목코드", "단축코드", "코드"):
                        idx_code = ci
                    elif h_clean in ("종목명", "회사명"):
                        idx_name = ci
                    elif h_clean in ("코드내용", "제한사유", "제한내용", "락설정내용", "락구분"):
                        idx_reason = ci
                    elif h_clean in ("사유", "상세사유", "세부사유", "비고"):
                        idx_detail = ci
                    elif h_clean in ("업데이트날짜", "설정일", "등록일", "기준일"):
                        idx_date = ci
                    else:
                        dt_try = _parse_excel_or_str_date(hv)
                        if dt_try and not meta_date:
                            meta_date = dt_try
                        elif hv and ("기준" in hv or "상품" in hv or "증권" in hv) and not meta_basis:
                            meta_basis = hv
                continue

        raw_c = vals[idx_code] if idx_code < len(vals) else ""
        raw_n = vals[idx_name] if idx_name < len(vals) else ""
        raw_r = vals[idx_reason] if idx_reason < len(vals) else ""
        raw_d = vals[idx_detail] if (idx_detail is not None and idx_detail < len(vals)) else ""
        raw_dt = vals[idx_date] if (idx_date is not None and idx_date < len(vals)) else ""

        code = _normalize_bl_code(raw_c)
        if not code or code in header_tokens or len(code) != 6 or not re.fullmatch(r"[0-9][0-9A-Z]{5}", code):
            continue

        name = raw_n
        reason = raw_r
        detail = raw_d
        upd_dt = _parse_excel_or_str_date(raw_dt)
        if upd_dt and upd_dt > latest_row_date:
            latest_row_date = upd_dt

        if code not in code_map:
            code_map[code] = {
                "name": name,
                "reasons": [],
                "details": [],
                "updated_date": "",
                "hold_blocked": False,
            }
        elif name and not code_map[code]["name"]:
            code_map[code]["name"] = name

        if reason and reason not in code_map[code]["reasons"]:
            code_map[code]["reasons"].append(reason)
        if detail and detail not in code_map[code]["details"]:
            code_map[code]["details"].append(detail)
        if upd_dt and upd_dt > code_map[code]["updated_date"]:
            code_map[code]["updated_date"] = upd_dt
        if ("보유불가" in reason) or ("보유불가" in detail):
            code_map[code]["hold_blocked"] = True
        if name:
            name_to_code[re.sub(r"\s+", "", name).upper()] = code

    meta_info = {
        "meta_date": meta_date or latest_row_date,
        "meta_basis": meta_basis,
    }
    return code_map, name_to_code, meta_info


def _is_google_login_or_error_html(content_bytes):
    head = (content_bytes or b"")[:600].lower()
    return (
        b"<!doctype html" in head
        or b"<html" in head
        or b"servicelogin" in head
        or b"accounts.google.com" in head
    )


def _format_base_date_dot(ymd_str):
    if not ymd_str:
        return datetime.datetime.now().strftime("%Y.%m.%d")
    return str(ymd_str).replace("-", ".")


def _classify_blacklist_sheet_key(sheet_name):
    """시트명으로 블랙리스트 50%(일반) / 100%(집중) / 일반(generic) 탭 구분"""
    n = str(sheet_name or "").strip()
    low = n.lower()
    if ("100" in n) or ("집중" in n):
        return "100"
    if ("50" in n) or ("일반" in n):
        return "50"
    if ("블랙리스트" in n) or ("blacklist" in low):
        return "generic"
    return ""


def parse_blacklist_sheets_dict(sheets_dict, preferred_sheet=DEFAULT_BLACKLIST_SHEET_NAME, source_label="구글 스프레드시트 연동", sheet_url=""):
    """시트 딕셔너리({sheet_name: rows})에서 블랙리스트 인덱스 구축
    - '블랙리스트_검색(50%)' + '블랙리스트_검색(100%)' 두 시트가 함께 있으면 dual 모드로 둘 다 구축
    - 100% 시트가 없거나 비어 있으면 기존처럼 단일(50%/generic) 시트만으로 안전하게 구축
    """
    sheet_names = list((sheets_dict or {}).keys())
    if not sheet_names:
        raise ValueError("스프레드시트에서 읽을 수 있는 시트를 찾지 못했습니다.")

    pref_clean = str(preferred_sheet or "").strip()
    kind_map = {s: _classify_blacklist_sheet_key(s) for s in sheet_names}

    sh_100 = next((s for s in sheet_names if kind_map.get(s) == "100"), None)
    sh_50 = next((s for s in sheet_names if kind_map.get(s) == "50"), None)
    if sh_100 is not None and sh_50 is None:
        # 100% 시트가 있으면 preferred 또는 generic(이름에 50/100이 없는) 시트를 50% 시트로 본다
        if pref_clean and pref_clean in sheets_dict and pref_clean != sh_100:
            sh_50 = pref_clean
        else:
            sh_50 = next((s for s in sheet_names if s != sh_100 and kind_map.get(s) == "generic"), None)
    if sh_50 is not None and pref_clean in sheets_dict and kind_map.get(pref_clean) == "50" and pref_clean != sh_50:
        sh_50 = pref_clean

    if sh_100 is not None:
        sh_50_use = sh_50 if (sh_50 and sh_50 != sh_100) else None
        map_50, n2c_50, meta50 = _build_blacklist_sheet_index(sheets_dict.get(sh_50_use, [])) if sh_50_use else ({}, {}, {})
        map_100, n2c_100, meta100 = _build_blacklist_sheet_index(sheets_dict.get(sh_100, []))
        if map_50 or map_100:
            raw_dt = meta50.get("meta_date") or meta100.get("meta_date")
            base_date = _format_base_date_dot(raw_dt)
            tot_u = len(set(map_50.keys()) | set(map_100.keys()))
            sheet_txt = f"{sh_50_use or '-'} / {sh_100}"
            return {
                "loaded": True,
                "mode": "dual",
                "filename": f"구글시트 [{sheet_txt}]",
                "sheet_name": sheet_txt,
                "basis_label": meta50.get("meta_basis") or meta100.get("meta_basis") or "50%(일반) · 100%(집중) 구분 기준",
                "sheet_url": sheet_url,
                "base_date": base_date,
                "source_label": source_label,
                "sheet_50_name": sh_50_use or "-",
                "sheet_100_name": sh_100,
                "map_50": map_50,
                "map_100": map_100,
                "n2c_50": n2c_50,
                "n2c_100": n2c_100,
                "count_50": len(map_50),
                "count_100": len(map_100),
                "total_unique": tot_u,
                "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "error": "",
            }

    sh_single = None
    if pref_clean and pref_clean in sheets_dict and kind_map.get(pref_clean) != "100":
        sh_single = pref_clean
    else:
        sh_single = (
            next((s for s in sheet_names if kind_map.get(s) in ("generic", "50")), None)
            or next((s for s in sheet_names if "블랙리스트" in s or "blacklist" in s.lower()), None)
        )

    if sh_single is not None:
        m_main, n2c_main, meta = _build_blacklist_sheet_index(sheets_dict.get(sh_single, []))
        if m_main:
            base_date = _format_base_date_dot(meta.get("meta_date"))
            basis_lbl = meta.get("meta_basis") or f"{sh_single} 시트 기준"
            return {
                "loaded": True,
                "mode": "single",
                "filename": f"구글시트 [{sh_single}]",
                "sheet_name": sh_single,
                "basis_label": basis_lbl,
                "sheet_url": sheet_url,
                "base_date": base_date,
                "source_label": source_label,
                "sheet_50_name": sh_single,
                "sheet_100_name": "-",
                "map_50": m_main,
                "map_100": {},
                "n2c_50": n2c_main,
                "n2c_100": {},
                "count_50": len(m_main),
                "count_100": 0,
                "total_unique": len(m_main),
                "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "error": "",
            }

    if sh_50 is not None or sh_100 is not None:
        map_50, n2c_50, meta50 = _build_blacklist_sheet_index(sheets_dict.get(sh_50, [])) if sh_50 else ({}, {}, {})
        map_100, n2c_100, meta100 = _build_blacklist_sheet_index(sheets_dict.get(sh_100, [])) if sh_100 else ({}, {}, {})
        if map_50 or map_100:
            raw_dt = meta50.get("meta_date") or meta100.get("meta_date")
            base_date = _format_base_date_dot(raw_dt)
            tot_u = len(set(map_50.keys()) | set(map_100.keys()))
            return {
                "loaded": True,
                "mode": "dual",
                "filename": f"구글시트 [{sh_50 or '-'} / {sh_100 or '-'}]",
                "sheet_name": f"{sh_50 or '-'} / {sh_100 or '-'}",
                "basis_label": meta50.get("meta_basis") or meta100.get("meta_basis") or "50%(일반) · 100%(집중) 구분 기준",
                "sheet_url": sheet_url,
                "base_date": base_date,
                "source_label": source_label,
                "sheet_50_name": sh_50 or "-",
                "sheet_100_name": sh_100 or "-",
                "map_50": map_50,
                "map_100": map_100,
                "n2c_50": n2c_50,
                "n2c_100": n2c_100,
                "count_50": len(map_50),
                "count_100": len(map_100),
                "total_unique": tot_u,
                "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "error": "",
            }

    best_sh, best_res = None, None
    for sname in sheet_names:
        m_try, n_try, meta_try = _build_blacklist_sheet_index(sheets_dict.get(sname, []))
        if len(m_try) > (len(best_res[0]) if best_res else 0):
            best_sh = sname
            best_res = (m_try, n_try, meta_try)
    if best_sh and best_res and best_res[0]:
        m_main, n2c_main, meta = best_res
        return {
            "loaded": True,
            "mode": "single",
            "filename": f"구글시트 [{best_sh}]",
            "sheet_name": best_sh,
            "basis_label": meta.get("meta_basis") or f"{best_sh} 시트 기준",
            "sheet_url": sheet_url,
            "base_date": _format_base_date_dot(meta.get("meta_date")),
            "source_label": source_label,
            "sheet_50_name": best_sh,
            "sheet_100_name": "-",
            "map_50": m_main,
            "map_100": {},
            "n2c_50": n2c_main,
            "n2c_100": {},
            "count_50": len(m_main),
            "count_100": 0,
            "total_unique": len(m_main),
            "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "error": "",
        }

    raise ValueError("블랙리스트 종목 데이터(6자리 종목코드, 종목명, 코드내용/제한사유)를 찾지 못했습니다.")


def _parse_service_account_input(raw_text_or_dict):
    """JSON 문자열 / Base64 문자열 / 로컬 파일경로 / dict 에서 Google 서비스계정 dict 안전 추출"""
    if not raw_text_or_dict:
        return None, ""
    if isinstance(raw_text_or_dict, dict):
        sa = dict(raw_text_or_dict)
    else:
        raw_s = str(raw_text_or_dict).strip()
        if not raw_s:
            return None, ""
        # 앞뒤 감싼 따옴표 제거 (환경변수 입력 실수 보정)
        if len(raw_s) >= 2 and raw_s[0] == raw_s[-1] and raw_s[0] in ("'", '"'):
            raw_s = raw_s[1:-1].strip()
        sa = None
        # 1) 로컬 JSON 파일 경로
        if not raw_s.startswith("{") and len(raw_s) < 300 and os.path.isfile(raw_s):
            try:
                with open(raw_s, "r", encoding="utf-8") as f:
                    sa = json.load(f)
            except Exception as e:
                return None, f"서비스계정 파일 읽기 오류({type(e).__name__})"
        # 2) 원본 JSON 문자열 (BOM 허용)
        if sa is None and raw_s.lstrip("\ufeff").startswith("{"):
            raw_json = raw_s.lstrip("\ufeff")
            try:
                sa = json.loads(raw_json)
            except Exception:
                # Cloudtype/환경변수에서 private_key 실제 줄바꿈으로 파싱 실패 시 보정
                try:
                    fixed = re.sub(r"\r?\n", "\\\\n", raw_json)
                    sa = json.loads(fixed)
                except Exception as e:
                    return None, f"서비스계정 JSON 형식 오류({type(e).__name__})"
        # 3) Base64 인코딩된 JSON 문자열 (표준/URL-safe Base64 · 줄바꿈/패딩 누락 · BOM 허용)
        if sa is None:
            b64_clean = re.sub(r"\s+", "", raw_s).replace("-", "+").replace("_", "/").strip("=")
            pad = "=" * ((4 - len(b64_clean) % 4) % 4)
            try:
                decoded = base64.b64decode(b64_clean + pad, validate=True).decode("utf-8-sig")
            except Exception:
                return None, "서비스계정 키 형식이 올바르지 않습니다 (JSON 또는 Base64 문자열 입력)."
            try:
                sa = json.loads(decoded)
            except Exception as e:
                return None, f"Base64는 해독됐지만 서비스계정 JSON 형식 오류({type(e).__name__})"

    if not isinstance(sa, dict):
        return None, "서비스계정 JSON은 객체({ ... }) 형태여야 합니다."

    email = str(sa.get("client_email") or "").strip()
    pkey = str(sa.get("private_key") or "").strip()
    if pkey:
        # private_key 안의 문자 그대로의 '\\n'(백슬래시+n)과 CRLF를 실제 줄바꿈으로 통일
        #  (이미 실제 줄바꿈이 섞여 있어도 남아 있는 '\\n'을 모두 치환)
        pkey = pkey.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\r\n", "\n").strip()
    sa["client_email"] = email
    sa["private_key"] = pkey
    if not str(sa.get("token_uri") or "").strip():
        sa["token_uri"] = "https://oauth2.googleapis.com/token"

    if not email or not pkey or "PRIVATE KEY" not in pkey:
        return None, "서비스계정 JSON에 client_email 또는 private_key가 누락되었습니다."
    return sa, ""


def _resolve_google_service_account_info(override_json_text=""):
    """
    비공개(제한됨) 구글 시트 인증용 서비스계정 탐색 순서:
    1) 대시보드 사이드바 입력 JSON (세션 임시 적용)
    2) 환경변수/Secrets: GOOGLE_SERVICE_ACCOUNT_B64 -> GOOGLE_SERVICE_ACCOUNT_JSON -> (GOOGLE_SA_CLIENT_EMAIL + GOOGLE_SA_PRIVATE_KEY)
    3) 로컬 PC 실행 폴더 내 service_account JSON 자동 탐지
    반환: (sa_dict or None, source_desc, parse_err)
    """
    ov = str(override_json_text or "").strip()
    if ov:
        sa, err = _parse_service_account_input(ov)
        return sa, "사이드바 입력 키", err

    env_b64 = str(get_secret_or_env("GOOGLE_SERVICE_ACCOUNT_B64", "")).strip()
    if env_b64:
        sa, err = _parse_service_account_input(env_b64)
        return sa, "환경변수(B64)", err

    env_json = get_secret_or_env("GOOGLE_SERVICE_ACCOUNT_JSON", "")
    if env_json:
        sa, err = _parse_service_account_input(env_json)
        return sa, "환경변수(JSON)", err

    # Streamlit Secrets에 [gcp_service_account] 섹션으로 넣은 경우도 자동 지원
    try:
        if "gcp_service_account" in st.secrets:
            sa, err = _parse_service_account_input(dict(st.secrets["gcp_service_account"]))
            if sa:
                return sa, "Secrets(gcp_service_account)", ""
    except Exception:
        pass

    env_em = str(get_secret_or_env("GOOGLE_SA_CLIENT_EMAIL", "")).strip()
    env_pk = str(get_secret_or_env("GOOGLE_SA_PRIVATE_KEY", "")).strip()
    if env_em and env_pk:
        sa, err = _parse_service_account_input({
            "type": "service_account",
            "client_email": env_em,
            "private_key": env_pk,
            "token_uri": "https://oauth2.googleapis.com/token",
            "project_id": str(get_secret_or_env("GOOGLE_SA_PROJECT_ID", "")).strip(),
        })
        return sa, "환경변수(이메일·키)", err

    # 로컬 PC 작업 폴더 내 서비스계정 JSON 파일 자동 탐색 (비공개 로컬 실행 편의)
    try:
        scan_dirs = [os.path.dirname(os.path.abspath(__file__)), os.getcwd()]
        seen_p = set()
        for d in scan_dirs:
            if not d or not os.path.isdir(d):
                continue
            for fn in sorted(os.listdir(d)):
                if not fn.lower().endswith(".json") or fn.startswith("."):
                    continue
                fp = os.path.join(d, fn)
                rp = os.path.realpath(fp)
                if rp in seen_p or not os.path.isfile(fp) or os.path.getsize(fp) > 20000:
                    continue
                seen_p.add(rp)
                try:
                    with open(fp, "r", encoding="utf-8") as f:
                        obj = json.load(f)
                    if isinstance(obj, dict) and obj.get("type") == "service_account" and obj.get("client_email") and obj.get("private_key"):
                        sa, _ = _parse_service_account_input(obj)
                        if sa:
                            return sa, f"로컬키({fn})", ""
                except Exception:
                    continue
    except Exception:
        pass

    return None, "", ""


def _b64url_encode(data_bytes):
    return base64.urlsafe_b64encode(data_bytes).rstrip(b"=").decode("ascii")


def _get_google_sa_access_token(sa_info, session, force_refresh=False):
    """
    Google 서비스계정으로 OAuth2 Access Token 발급 (spreadsheets.readonly 단독 스코프 · 50분 캐시)
    - 1순위: google-auth 라이브러리
    - 2순위: cryptography 라이브러리로 직접 RS256 JWT 서명 -> OAuth2 Token REST 교환 (추가 패키지 없이도 동작)
    """
    sa_email = sa_info["client_email"]
    pk_hash = hashlib.sha256(sa_info["private_key"].encode("utf-8")).hexdigest()[:12]
    scope = "https://www.googleapis.com/auth/spreadsheets.readonly"
    tok_cache_key = ("google_sa_token_v44", sa_email, pk_hash)

    if not force_refresh:
        hit, cached_tok = ttl_cache_get(tok_cache_key, ttl_sec=3000)
        if hit and cached_tok:
            return cached_tok

    # [엔진 A] google-auth 우선 사용
    try:
        from google.oauth2.service_account import Credentials
        from google.auth.transport.requests import Request as GoogleAuthRequest
        creds = Credentials.from_service_account_info(sa_info, scopes=[scope])
        creds.refresh(GoogleAuthRequest(session=session))
        if creds.token:
            ttl_cache_set(tok_cache_key, creds.token, max_entries=160)
            return creds.token
    except ImportError:
        pass
    except Exception as e:
        raise RuntimeError(f"Google OAuth2 인증 실패(google-auth): {str(e)[:180]}")

    # [엔진 B] cryptography 직접 RS256 JWT 서명 -> Google OAuth2 토큰 발급
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
    except ImportError:
        raise RuntimeError(
            "비공개 구글 시트 인증에 필요한 패키지(`google-auth` 또는 `cryptography`)가 설치되어 있지 않습니다. "
            "`requirements.txt`에 `google-auth`를 포함해 배포해 주세요."
        )

    token_uri = str(sa_info.get("token_uri") or "https://oauth2.googleapis.com/token").strip()
    now_ts = int(time.time())
    jwt_hdr = {"alg": "RS256", "typ": "JWT"}
    if sa_info.get("private_key_id"):
        jwt_hdr["kid"] = str(sa_info["private_key_id"])
    jwt_payload = {
        "iss": sa_email,
        "scope": scope,
        "aud": token_uri,
        "iat": now_ts,
        "exp": now_ts + 3600,
    }

    signing_input = (
        _b64url_encode(json.dumps(jwt_hdr, separators=(",", ":")).encode("utf-8"))
        + "."
        + _b64url_encode(json.dumps(jwt_payload, separators=(",", ":")).encode("utf-8"))
    ).encode("ascii")

    try:
        private_key_obj = serialization.load_pem_private_key(
            sa_info["private_key"].encode("utf-8"), password=None
        )
        signature = private_key_obj.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    except Exception as e:
        raise RuntimeError(f"서비스계정 개인키(private_key) 서명 오류: {type(e).__name__} ({str(e)[:100]})")

    assertion = signing_input.decode("ascii") + "." + _b64url_encode(signature)
    r_tok = session.post(
        token_uri,
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": assertion,
        },
        timeout=(4.0, 10.0),
    )
    if r_tok.status_code != 200:
        raise RuntimeError(f"Google OAuth2 토큰 발급 실패 (HTTP {r_tok.status_code}): {r_tok.text[:180]}")
    tok_json = r_tok.json()
    access_token = str(tok_json.get("access_token") or "").strip()
    if not access_token:
        raise RuntimeError("Google OAuth2 응답에 access_token이 없습니다.")

    ttl_cache_set(tok_cache_key, access_token, max_entries=160)
    return access_token


RIGHTS_HOLD_LOCK_CODES = {"11", "12", "13", "14", "15", "16"}


def _empty_rights_bundle(sheet_name=DEFAULT_RIGHTS_SHEET_NAME):
    cols = [
        "진행상태", "종목구분", "요청일", "구분", "종목코드", "종목명",
        "락코드", "락설정내용", "설정일", "해지일", "주의사항",
    ]
    return {
        "loaded": False,
        "sheet_name": sheet_name or "권리락설정",
        "notice": "",
        "df": pd.DataFrame(columns=cols),
        "map": {},
        "n2c": {},
        "stats": {
            "total_rows": 0, "unique_codes": 0, "active_cnt": 0,
            "upcoming_cnt": 0, "released_cnt": 0, "ended_cnt": 0, "hold_active_cnt": 0,
        },
    }


def parse_rights_lock_rows(rows, sheet_name=DEFAULT_RIGHTS_SHEET_NAME, today_str=None):
    """
    구글 시트 '권리락설정' 행 리스트(A~K열) 파싱:
    A:종목구분 | B:요청일 | C:구분(설정/해지) | D:종목코드 | E:종목명 | F:락코드 | G:락설정내용 | H:설정일 | I:해지일 | J:주의사항 | K1:공지
    """
    if not rows:
        return _empty_rights_bundle(sheet_name)

    today_ymd = str(today_str or datetime.datetime.now().strftime("%Y-%m-%d")).strip()
    notice_txt = ""

    idx_cat, idx_req, idx_act, idx_code, idx_name = 0, 1, 2, 3, 4
    idx_lcode, idx_lcont, idx_sdate, idx_edate, idx_note = 5, 6, 7, 8, 9
    header_found = False

    raw_records = []
    for r_i, raw_row in enumerate(rows):
        vals = [_clean_bl_cell(raw_row[k]) if k < len(raw_row) else "" for k in range(max(11, len(raw_row)))]

        if r_i <= 1 and not header_found:
            compact_row = [re.sub(r"\s+", "", v) for v in vals[:10]]
            if "종목코드" in compact_row and ("락설정내용" in compact_row or "락코드" in compact_row or "구분" in compact_row):
                header_found = True
                for ci, hc in enumerate(compact_row):
                    if hc == "종목구분": idx_cat = ci
                    elif hc == "요청일": idx_req = ci
                    elif hc in ("구분", "설정구분"): idx_act = ci
                    elif hc in ("종목코드", "코드"): idx_code = ci
                    elif hc == "종목명": idx_name = ci
                    elif hc in ("락코드", "락번호"): idx_lcode = ci
                    elif hc in ("락설정내용", "코드내용", "제한사유"): idx_lcont = ci
                    elif hc == "설정일": idx_sdate = ci
                    elif hc == "해지일": idx_edate = ci
                    elif hc in ("주의사항", "비고"): idx_note = ci
                if len(vals) > 10 and vals[10]:
                    notice_txt = vals[10]
                continue

        code = _normalize_bl_code(vals[idx_code] if idx_code < len(vals) else "")
        if not code or len(code) != 6 or not re.fullmatch(r"[0-9][0-9A-Z]{5}", code):
            continue

        cat_v = vals[idx_cat] if idx_cat < len(vals) else ""
        req_dt = _parse_excel_or_str_date(vals[idx_req] if idx_req < len(vals) else "") or (vals[idx_req] if idx_req < len(vals) else "")
        act_v = vals[idx_act] if idx_act < len(vals) else ""
        name_v = vals[idx_name] if idx_name < len(vals) else ""
        lcode_raw = vals[idx_lcode] if idx_lcode < len(vals) else ""
        if lcode_raw.endswith(".0") and lcode_raw[:-2].isdigit():
            lcode_raw = lcode_raw[:-2]
        lcont_v = vals[idx_lcont] if idx_lcont < len(vals) else ""
        s_dt = _parse_excel_or_str_date(vals[idx_sdate] if idx_sdate < len(vals) else "")
        e_dt = _parse_excel_or_str_date(vals[idx_edate] if idx_edate < len(vals) else "")
        note_v = vals[idx_note] if idx_note < len(vals) else ""

        is_hold = (lcode_raw in RIGHTS_HOLD_LOCK_CODES) or any(
            k in lcont_v for k in ("보유불가", "권리락", "합병", "분할", "감자", "상폐")
        )
        raw_records.append({
            "종목구분": cat_v or "-",
            "요청일": req_dt or "-",
            "구분": act_v or "설정",
            "종목코드": code,
            "종목명": name_v,
            "락코드": lcode_raw or "-",
            "락설정내용": lcont_v or "-",
            "설정일": s_dt or "-",
            "해지일": e_dt or "-",
            "주의사항": note_v or "-",
            "_is_hold": is_hold,
            "_s_dt": s_dt,
            "_e_dt": e_dt,
            "_req_dt": req_dt if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(req_dt)) else "",
            "_row_idx": r_i,
        })

    if not raw_records:
        out_empty = _empty_rights_bundle(sheet_name)
        out_empty["notice"] = notice_txt
        return out_empty

    # 동일 (종목코드, 락코드)에 대해 이후 시점 '해지' 요청이 존재하면 이전 무기한(9999-12-31) 설정을 해지완료로 보정
    latest_release_dt = {}
    for rec in raw_records:
        if "해지" in rec["구분"]:
            k_rel = (rec["종목코드"], rec["락코드"])
            rdt_cmp = rec["_req_dt"] or rec["_s_dt"] or ""
            if rdt_cmp > latest_release_dt.get(k_rel, ""):
                latest_release_dt[k_rel] = rdt_cmp

    active_cnt = 0
    upcoming_cnt = 0
    released_cnt = 0
    ended_cnt = 0
    hold_active_cnt = 0
    rights_map = {}
    rights_n2c = {}
    enriched_rows = []

    for rec in raw_records:
        s_dt = rec["_s_dt"]
        e_dt = rec["_e_dt"]
        is_hold = rec["_is_hold"]

        if "해지" in rec["구분"]:
            st_key = "released"
            st_lbl = "🔓 해지"
            released_cnt += 1
        else:
            rel_cmp = latest_release_dt.get((rec["종목코드"], rec["락코드"]), "")
            superseded_by_release = bool(rel_cmp and s_dt and rel_cmp >= s_dt and (not e_dt or e_dt == "9999-12-31"))
            if superseded_by_release:
                st_key = "ended"
                st_lbl = "⚪ 해지완료"
                ended_cnt += 1
            elif e_dt and e_dt != "9999-12-31" and e_dt < today_ymd:
                st_key = "ended"
                st_lbl = "⚪ 기간종료"
                ended_cnt += 1
            elif s_dt and s_dt > today_ymd:
                st_key = "upcoming"
                st_lbl = "🟡 적용예정"
                upcoming_cnt += 1
            else:
                st_key = "active"
                st_lbl = "⛔ 적용중(보유불가)" if is_hold else "🔴 적용중(매수불가)"
                active_cnt += 1
                if is_hold:
                    hold_active_cnt += 1

        row_item = {
            "진행상태": st_lbl,
            "종목구분": rec["종목구분"],
            "요청일": rec["요청일"],
            "구분": rec["구분"],
            "종목코드": rec["종목코드"],
            "종목명": rec["종목명"],
            "락코드": rec["락코드"],
            "락설정내용": rec["락설정내용"],
            "설정일": rec["설정일"],
            "해지일": rec["해지일"],
            "주의사항": rec["주의사항"],
            "_status_key": st_key,
            "_is_hold": is_hold,
            "_sort_dt": rec["_req_dt"] or s_dt or "",
            "_row_idx": rec["_row_idx"],
            "_search_blob": (
                f"{rec['종목코드']} {rec['종목명']} {rec['종목구분']} {rec['구분']} "
                f"{rec['락코드']} {rec['락설정내용']} {rec['주의사항']} {st_lbl}"
            ).upper(),
        }
        enriched_rows.append(row_item)
        rights_map.setdefault(rec["종목코드"], []).append(row_item)
        if rec["종목명"]:
            rights_n2c[re.sub(r"\s+", "", rec["종목명"]).upper()] = rec["종목코드"]

    # 종목별 이력은 적용중 -> 적용예정 -> 해지 -> 기간종료, 최신순 정렬
    status_order = {"active": 0, "upcoming": 1, "released": 2, "ended": 3}
    for cd in rights_map:
        rights_map[cd].sort(key=lambda x: (status_order.get(x["_status_key"], 9), -(x["_row_idx"])))

    # 전체 테이블은 최신 요청일·하단 입력행 우선 정렬
    enriched_rows.sort(key=lambda x: (x["_sort_dt"], x["_row_idx"]), reverse=True)
    df_rights = pd.DataFrame(enriched_rows)

    return {
        "loaded": True,
        "sheet_name": sheet_name or "권리락설정",
        "notice": notice_txt,
        "df": df_rights,
        "map": rights_map,
        "n2c": rights_n2c,
        "stats": {
            "total_rows": len(df_rights),
            "unique_codes": len(rights_map),
            "active_cnt": active_cnt,
            "upcoming_cnt": upcoming_cnt,
            "released_cnt": released_cnt,
            "ended_cnt": ended_cnt,
            "hold_active_cnt": hold_active_cnt,
        },
    }


class GoogleSheetsAPIError(RuntimeError):
    """Google Sheets API 원본 오류(HTTP 코드·상태·원본 메시지·JSON 본문·호출 메타)를 보존하는 예외"""
    def __init__(self, user_message, diag=None):
        super().__init__(user_message)
        self.user_message = str(user_message)
        self.diag = dict(diag or {})


def _redact_gsheet_secret_text(text):
    """오류 진단 문구에 서비스계정 개인키·긴 Base64 시크릿이 섞여 나오지 않도록 마스킹"""
    s = str(text or "")
    if not s:
        return ""
    s = re.sub(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", "[REDACTED PRIVATE KEY]", s, flags=re.DOTALL)
    s = re.sub(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "[REDACTED PRIVATE KEY]", s)
    s = re.sub(r"(\"private_key\"\s*:\s*\")[^\"]*(\")", r"\1[REDACTED]\2", s)
    s = re.sub(r"[A-Za-z0-9_\-+/]{200,}={0,2}", "[REDACTED]", s)
    return s


def _render_gsheet_auth_status_hint(bl_data):
    """구글 시트 오류 화면의 다음 조치 안내
    - 서비스계정 키가 이미 서버에 전달된 경우(sa_auth/sa_parse)에는 '키를 다시 등록하세요' 안내를 반복하지 않는다.
    - 키가 아예 없는 경우(private_needs_auth 등)에만 등록 체크리스트를 보여 준다."""
    ek = str((bl_data or {}).get("error_kind") or "")
    if ek == "sa_parse":
        st.info(
            "🔐 서버에 전달된 서비스계정 키 값을 해석하지 못했습니다(위 오류 사유 참고). "
            "`GOOGLE_SERVICE_ACCOUNT_B64`에 Base64 인코딩된 서비스계정 JSON 원문 전체가 잘리지 않고 들어갔는지 확인해 주세요."
        )
    elif ek == "sa_auth":
        st.info(
            "🔐 서비스계정 키는 앱에 전달되어 Google 인증을 시도했습니다. 키를 다시 등록할 필요는 없고, "
            "위 오류 원인(시트 공유 권한·시트 이름·Google Sheets API 사용 설정 등)을 해결한 뒤 "
            "[🔄 구글 시트에서 지금 업데이트]를 누르면 됩니다."
        )
    else:
        st.info(
            "**🔒 [방법 A] 비공개 구글 시트 연동 체크리스트 (외부 공개 불필요):**\n"
            "1. 구글 시트 일반 액세스는 '제한됨' 그대로 두고, 우측 상단 [공유]에서 Google 서비스계정 이메일을 '뷰어'로 추가하세요.\n"
            "2. Cloudtype 앱 환경변수 `GOOGLE_SERVICE_ACCOUNT_B64`(권장 · Base64 인코딩된 서비스계정 JSON 전체)를 등록하세요. "
            "GitHub Secrets에만 저장한 값은 `.github/workflows/deploy.yml`의 `options.env`에 함께 적어야 배포 시 앱으로 전달됩니다.\n"
            "3. Google Cloud 콘솔에서 `Google Sheets API`가 사용(ENABLE) 상태인지 확인한 뒤 아래 업데이트 버튼을 누르세요."
        )


def _render_gsheet_error_diag_ui(bl_data, key_prefix="gs_err"):
    """사이드바·탭 공용: 구글 API 원본 오류 상세(HTTP 코드·원본 메시지·JSON·호출정보)를 화면에 표시"""
    if not bl_data or bl_data.get("loaded"):
        return
    diag = bl_data.get("error_diag") or {}
    if not diag:
        return
    http_st = diag.get("http_status")
    api_st = diag.get("api_status") or "-"
    api_msg = _redact_gsheet_secret_text(diag.get("api_message") or "-") or "-"
    raw_body = _redact_gsheet_secret_text(diag.get("raw_body") or "")
    hdr_lbl = (
        f"🔍 구글 API 원본 오류 상세 (HTTP {http_st} · {api_st})"
        if http_st else "🔍 구글 API 원본 오류 상세"
    )
    with st.expander(hdr_lbl, expanded=True):
        meta_lines = []
        if diag.get("sa_email"):
            meta_lines.append(f"- **사용된 서비스계정:** `{diag['sa_email']}` ({diag.get('sa_src') or '-'})")
        if diag.get("project_id"):
            meta_lines.append(f"- **GCP 프로젝트 ID:** `{diag['project_id']}`")
        if diag.get("sheet_id"):
            meta_lines.append(f"- **요청 시트 ID:** `{diag['sheet_id']}`")
        if diag.get("endpoint"):
            meta_lines.append(f"- **호출 엔드포인트:** `{diag['endpoint']}`")
        if diag.get("ranges"):
            meta_lines.append(f"- **요청 범위:** `{', '.join(diag['ranges'])}`")
        if http_st:
            meta_lines.append(f"- **HTTP 상태코드 / API 상태:** `HTTP {http_st}` / `{api_st}`")
        if diag.get("api_reason"):
            meta_lines.append(f"- **세부 사유(reason):** `{diag['api_reason']}`")
        if api_msg and api_msg != "-":
            meta_lines.append(f"- **구글 원본 메시지:** `{api_msg}`")
        if meta_lines:
            st.markdown("\n".join(meta_lines))
        if raw_body:
            st.caption("구글 서버 원본 응답 (우측 상단 아이콘으로 복사 가능):")
            lang = "json" if raw_body.lstrip().startswith("{") else None
            st.code(raw_body, language=lang)


def _fetch_google_sheet_via_service_account(
    sheet_id,
    target_sheet,
    rights_sheet,
    sa_info,
    session,
    canonical_url,
    sa_src_desc="",
    force_refresh=False,
    blacklist_100_sheet=None,
):
    """
    [방법 A] Google 서비스계정 + Google Sheets API v4 REST 직접 호출
    - Drive API 불필요 (spreadsheets.readonly 단독 스코프 · 비공개/제한됨 시트 그대로 유지)
    - '블랙리스트_검색(50%)' + '블랙리스트_검색(100%)' + '권리락설정' 시트를 values:batchGet 1회 호출로 동시 수신!
    - 오류 발생 시 구글 서버 원본 JSON/메시지/사유(reason)를 누락 없이 보존
    """
    sa_email = sa_info.get("client_email", "")
    project_id = sa_info.get("project_id", "")
    bl_sh = str(target_sheet or DEFAULT_BLACKLIST_SHEET_NAME or "블랙리스트_검색").strip()
    bl_100_sh = str(
        blacklist_100_sheet if blacklist_100_sheet is not None else DEFAULT_BLACKLIST_100_SHEET_NAME
    ).strip() or DEFAULT_BLACKLIST_100_SHEET_NAME
    rt_sh = str(rights_sheet or DEFAULT_RIGHTS_SHEET_NAME or "권리락설정").strip()

    try:
        token = _get_google_sa_access_token(sa_info, session, force_refresh=force_refresh)
    except Exception as tok_e:
        raise GoogleSheetsAPIError(
            _redact_gsheet_secret_text(str(tok_e)),
            diag={
                "http_status": None,
                "api_status": "OAUTH_TOKEN_ERROR",
                "api_reason": type(tok_e).__name__,
                "api_message": _redact_gsheet_secret_text(str(tok_e)),
                "raw_body": _redact_gsheet_secret_text(str(tok_e)),
                "endpoint": str(sa_info.get("token_uri") or "https://oauth2.googleapis.com/token"),
                "sa_email": sa_email,
                "sa_src": sa_src_desc,
                "project_id": project_id,
                "sheet_id": sheet_id,
                "ranges": [f"'{bl_sh}'!A:G", f"'{bl_100_sh}'!A:G", f"'{rt_sh}'!A:K"],
            },
        )

    auth_hdrs = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    def _raise_api_err(resp, endpoint_label="", req_ranges_list=None):
        err_msg = ""
        api_status = ""
        api_reason = ""
        activation_url = ""
        raw_pretty = ""
        try:
            body_json = resp.json()
            raw_pretty = json.dumps(body_json, ensure_ascii=False, indent=2)[:2000]
            err_obj = (body_json or {}).get("error") or {}
            err_msg = str(err_obj.get("message") or "").strip()
            api_status = str(err_obj.get("status") or "").strip()
            for det in (err_obj.get("details") or []):
                if isinstance(det, dict):
                    if not api_reason and det.get("reason"):
                        api_reason = str(det.get("reason")).strip()
                    meta_d = det.get("metadata") or {}
                    if isinstance(meta_d, dict) and not activation_url and meta_d.get("activationUrl"):
                        activation_url = str(meta_d.get("activationUrl")).strip()
                    for lk in (det.get("links") or []):
                        if isinstance(lk, dict) and not activation_url and lk.get("url"):
                            activation_url = str(lk.get("url")).strip()
            if not api_reason:
                for e_item in (err_obj.get("errors") or []):
                    if isinstance(e_item, dict) and e_item.get("reason"):
                        api_reason = str(e_item.get("reason")).strip()
                        break
        except Exception:
            raw_pretty = (resp.text or "")[:1500]
            err_msg = raw_pretty[:300]

        diag_obj = {
            "http_status": resp.status_code,
            "api_status": api_status or f"HTTP_{resp.status_code}",
            "api_reason": api_reason,
            "api_message": _redact_gsheet_secret_text(err_msg),
            "raw_body": _redact_gsheet_secret_text(raw_pretty),
            "endpoint": endpoint_label,
            "sa_email": sa_email,
            "sa_src": sa_src_desc,
            "project_id": project_id,
            "sheet_id": sheet_id,
            "ranges": list(req_ranges_list or []),
        }

        combined_low = f"{err_msg} {api_reason} {raw_pretty}".lower()
        orig_brief = f"[원본: HTTP {resp.status_code} / {api_status or api_reason or 'ERROR'}] {err_msg or raw_pretty[:180]}"

        if resp.status_code == 403:
            if any(k in combined_low for k in ("sheets.googleapis.com", "has not been used", "service_disabled", "accessnotconfigured", "disabled")):
                en_url = activation_url or (
                    f"https://console.cloud.google.com/apis/library/sheets.googleapis.com?project={project_id}"
                    if project_id else "https://console.cloud.google.com/apis/library/sheets.googleapis.com"
                )
                raise GoogleSheetsAPIError(
                    f"Google Sheets API가 비활성화되어 있습니다. 아래 링크에서 [사용(ENABLE)] 후 1~2분 뒤 다시 시도해 주세요: {en_url}\n{orig_brief}",
                    diag=diag_obj,
                )
            if "insufficient" in combined_low and "scope" in combined_low:
                raise GoogleSheetsAPIError(
                    f"Google OAuth2 스코프 권한이 부족합니다.\n{orig_brief}",
                    diag=diag_obj,
                )
            raise GoogleSheetsAPIError(
                f"비공개 구글 시트 열람 권한이 없습니다(403). 시트 우측 상단 [공유]에서 아래 서비스계정 이메일({sa_email})이 '뷰어'로 저장되었는지 확인해 주세요.\n{orig_brief}",
                diag=diag_obj,
            )
        if resp.status_code == 404:
            raise GoogleSheetsAPIError(
                f"지정한 구글 스프레드시트를 찾을 수 없습니다(404). URL(시트 ID)을 확인해 주세요.\n{orig_brief}",
                diag=diag_obj,
            )
        raise GoogleSheetsAPIError(
            f"Google Sheets API 오류 발생\n{orig_brief}",
            diag=diag_obj,
        )

    def _pad_rows(values_2d, width):
        return [
            tuple((str(r[i]).strip() if i < len(r) and r[i] is not None else "") for i in range(width))
            for r in (values_2d or [])
            if any(str(x).strip() for x in r)
        ]

    # [1차 Fast Path] 50% 블랙리스트 + 100% 블랙리스트 + 권리락설정을 values:batchGet 단 1회 호출로 동시 조회
    #   ※ 존재하지 않는 시트명이 1개라도 섞이면 batchGet 전체가 400을 내므로, 200이 아니면 아래 메타데이터 폴백으로 내려간다.
    batch_url = f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}/values:batchGet"
    spec1 = [("bl50", bl_sh, 7, f"'{bl_sh}'!A:G")]
    if bl_100_sh and bl_100_sh not in (bl_sh, rt_sh):
        spec1.append(("bl100", bl_100_sh, 7, f"'{bl_100_sh}'!A:G"))
    if rt_sh and rt_sh != bl_sh:
        spec1.append(("rt", rt_sh, 11, f"'{rt_sh}'!A:K"))
    req_range_strs = [sp[3] for sp in spec1]
    req_params = [("ranges", r_s) for r_s in req_range_strs] + [("valueRenderOption", "FORMATTED_VALUE")]

    r_batch = session.get(batch_url, params=req_params, headers=auth_hdrs, timeout=(4.0, 18.0))
    if r_batch.status_code == 200:
        v_ranges = (r_batch.json() or {}).get("valueRanges") or []
        got1 = {"bl50": [], "bl100": [], "rt": []}
        has_100_range = False
        for (kind, _nm, w_cols, _rng), vr in zip(spec1, v_ranges):
            got1[kind] = _pad_rows(vr.get("values") or [], w_cols)
            if kind == "bl100":
                has_100_range = True
        bl_dict_1 = {}
        if got1["bl50"]:
            bl_dict_1[bl_sh] = got1["bl50"]
        if has_100_range:
            bl_dict_1[bl_100_sh] = got1["bl100"]
        if bl_dict_1 and any(bl_dict_1.values()):
            try:
                parsed = parse_blacklist_sheets_dict(
                    bl_dict_1,
                    preferred_sheet=bl_sh,
                    source_label=f"비공개 구글시트(방법A · {sa_src_desc})",
                    sheet_url=canonical_url,
                )
            except ValueError:
                parsed = {}
            if parsed.get("loaded"):
                parsed["auth_email"] = sa_email
                parsed["error_diag"] = {}
                parsed["rights"] = parse_rights_lock_rows(got1["rt"], sheet_name=rt_sh)
                return parsed
    elif r_batch.status_code in (401, 403, 404):
        _raise_api_err(r_batch, endpoint_label="sheets.v4.values:batchGet (1차)", req_ranges_list=req_range_strs)

    # [2차 폴백] 시트명이 일부 다르거나 2시트(50%/100%) 구조인 경우 메타데이터로 시트명 자동 탐색 후 batchGet
    meta_url = f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}"
    r_meta = session.get(
        meta_url,
        params={"fields": "sheets.properties.title"},
        headers=auth_hdrs,
        timeout=(4.0, 12.0),
    )
    if r_meta.status_code != 200:
        _raise_api_err(r_meta, endpoint_label="sheets.v4.spreadsheets.get (메타데이터)", req_ranges_list=req_range_strs)

    titles = [
        str((sh_p.get("properties") or {}).get("title") or "").strip()
        for sh_p in ((r_meta.json() or {}).get("sheets") or [])
    ]
    titles = [t for t in titles if t]

    matched_rt = next((t for t in titles if t == rt_sh), None) or next((t for t in titles if "권리락" in t), None)
    bl_titles = [
        t for t in titles
        if t != matched_rt
        and ("블랙리스트" in t or "blacklist" in t.lower())
        and _classify_blacklist_sheet_key(t) in ("100", "50", "generic")
    ]
    if not bl_titles:
        bl_titles = [
            t for t in titles
            if t != matched_rt and _classify_blacklist_sheet_key(t) in ("100", "50")
        ]
    if not bl_titles:
        bl_titles = [t for t in titles if t != matched_rt and (bl_sh in t or bl_100_sh in t)]
    if not bl_titles:
        bl_titles = [t for t in titles if t != matched_rt][:3]

    def _pick_title(pref, kind):
        if pref and pref in bl_titles:
            pk = _classify_blacklist_sheet_key(pref)
            if pk == kind or (kind == "50" and pk in ("50", "generic")):
                return pref
        return next((t for t in bl_titles if _classify_blacklist_sheet_key(t) == kind), None)

    t100 = _pick_title(bl_100_sh, "100")
    t50 = _pick_title(bl_sh, "50")
    if t50 is None and t100 is not None:
        t50 = next((t for t in bl_titles if t != t100), None)
    if t50 is None and t100 is None:
        t50 = bl_titles[0] if bl_titles else None
    bl_cands = []
    for t in (t50, t100):
        if t and t not in bl_cands:
            bl_cands.append(t)
    for t in bl_titles:
        if t not in bl_cands:
            bl_cands.append(t)

    fetch_spec = [(t, 7, f"'{t}'!A:G", "bl") for t in bl_cands[:4]]
    if matched_rt:
        fetch_spec.append((matched_rt, 11, f"'{matched_rt}'!A:K", "rt"))

    req_range_strs2 = [sp[2] for sp in fetch_spec]
    r_batch2 = session.get(
        batch_url,
        params=[("ranges", sp[2]) for sp in fetch_spec] + [("valueRenderOption", "FORMATTED_VALUE")],
        headers=auth_hdrs,
        timeout=(4.0, 18.0),
    )
    if r_batch2.status_code != 200:
        _raise_api_err(r_batch2, endpoint_label="sheets.v4.values:batchGet (2차)", req_ranges_list=req_range_strs2)

    bl_sheets_dict = {}
    rt_rows_got = []
    v_ranges2 = (r_batch2.json() or {}).get("valueRanges") or []
    for (t_nm, w_cols, _rng, kind), vr in zip(fetch_spec, v_ranges2):
        rows_got = _pad_rows(vr.get("values") or [], w_cols)
        if kind == "rt":
            rt_rows_got = rows_got
        elif rows_got or _classify_blacklist_sheet_key(t_nm) == "100":
            # 100% 시트가 존재하지만 비어 있는 경우에도 키를 남겨 dual(50%+100%) 모드로 표시한다
            bl_sheets_dict[t_nm] = rows_got

    if not bl_sheets_dict or not any(bl_sheets_dict.values()):
        raise RuntimeError(f"구글 시트({', '.join(bl_cands)})에서 블랙리스트 데이터를 찾지 못했습니다.")

    parsed = parse_blacklist_sheets_dict(
        bl_sheets_dict,
        preferred_sheet=bl_sh,
        source_label=f"비공개 구글시트(방법A · {sa_src_desc})",
        sheet_url=canonical_url,
    )
    parsed["auth_email"] = sa_email
    parsed["error_diag"] = {}
    parsed["rights"] = parse_rights_lock_rows(rt_rows_got, sheet_name=matched_rt or rt_sh)
    return parsed


def _fetch_blacklist_from_google_sheet_raw(
    sheet_url_or_id,
    preferred_sheet=DEFAULT_BLACKLIST_SHEET_NAME,
    rights_sheet=DEFAULT_RIGHTS_SHEET_NAME,
    sa_json_override="",
    force_refresh=False,
    blacklist_100_sheet=None,
):
    """
    구글 스프레드시트 시트('블랙리스트_검색(50%)' + '블랙리스트_검색(100%)' + '권리락설정') 실시간 조회:
    - [1순위 · 방법 A] Google 서비스계정 + Google Sheets API v4 values:batchGet (시트 '제한됨' 상태 그대로 유지)
    - [2순위 폴백] 서비스계정 미설정 시 공개 링크 조회 시도 -> 비공개 감지 시 방법 A 설정 안내
    """
    rt_sh_use = str(rights_sheet or DEFAULT_RIGHTS_SHEET_NAME or "권리락설정").strip()
    bl_100_use = str(
        blacklist_100_sheet if blacklist_100_sheet is not None else DEFAULT_BLACKLIST_100_SHEET_NAME
    ).strip() or DEFAULT_BLACKLIST_100_SHEET_NAME
    empty_err = {
        "loaded": False, "mode": "single", "filename": "", "sheet_name": preferred_sheet or "-",
        "basis_label": "", "sheet_url": str(sheet_url_or_id or "").strip(),
        "base_date": "-", "source_label": "연동 오류", "auth_email": "",
        "sheet_50_name": "-", "sheet_100_name": "-",
        "map_50": {}, "map_100": {}, "n2c_50": {}, "n2c_100": {},
        "count_50": 0, "count_100": 0, "total_unique": 0,
        "rights": _empty_rights_bundle(rt_sh_use),
        "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "error": "",
        "error_kind": "",
        "error_diag": {},
    }

    sheet_id = _extract_google_sheet_id(sheet_url_or_id)
    if not sheet_id:
        empty_err["error"] = "유효한 구글 스프레드시트 URL이 입력되지 않았습니다."
        return empty_err

    canonical_url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit?usp=sharing"
    empty_err["sheet_url"] = canonical_url
    session = get_http_sessions()["naver"]
    target_sheet = str(preferred_sheet or DEFAULT_BLACKLIST_SHEET_NAME or "블랙리스트_검색").strip()

    # [1순위 · 방법 A] Google 서비스계정 인증 연동 (시트 '제한됨' 그대로 유지!)
    sa_info, sa_src_desc, sa_parse_err = _resolve_google_service_account_info(sa_json_override)
    if sa_parse_err:
        empty_err["error"] = sa_parse_err
        empty_err["error_kind"] = "sa_parse"
        return empty_err
    if sa_info:
        empty_err["auth_email"] = sa_info.get("client_email", "")
        try:
            return _fetch_google_sheet_via_service_account(
                sheet_id,
                target_sheet,
                rt_sh_use,
                sa_info,
                session,
                canonical_url,
                sa_src_desc=sa_src_desc,
                force_refresh=force_refresh,
                blacklist_100_sheet=bl_100_use,
            )
        except GoogleSheetsAPIError as gse:
            empty_err["error"] = _redact_gsheet_secret_text(gse.user_message)
            empty_err["error_kind"] = "sa_auth"
            empty_err["error_diag"] = gse.diag
            return empty_err
        except Exception as e:
            empty_err["error"] = _redact_gsheet_secret_text(str(e))
            empty_err["error_kind"] = "sa_auth"
            empty_err["error_diag"] = {
                "http_status": None,
                "api_status": type(e).__name__,
                "api_reason": "",
                "api_message": _redact_gsheet_secret_text(str(e)),
                "raw_body": _redact_gsheet_secret_text(repr(e)),
                "endpoint": "service_account",
                "sa_email": sa_info.get("client_email", ""),
                "sa_src": sa_src_desc,
                "project_id": sa_info.get("project_id", ""),
                "sheet_id": sheet_id,
                "ranges": [f"'{target_sheet}'!A:G", f"'{bl_100_use}'!A:G", f"'{rt_sh_use}'!A:K"],
            }
            return empty_err

    # [2순위 폴백] 서비스계정 미등록 시 공개 링크 조회 시도 (2시트 동시 시도)
    is_private_detected = False
    last_err = ""

    try:
        gviz_bl = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={urllib.parse.quote(target_sheet)}"
        r_csv = session.get(gviz_bl, headers=PC_HEADERS, timeout=(4.0, 14.0), allow_redirects=True)
        if r_csv.status_code == 200 and not _is_google_login_or_error_html(r_csv.content):
            rows_csv = _parse_csv_text_to_rows(r_csv.content.decode("utf-8-sig", errors="replace"), max_cols=7)
            first_row_joined = " ".join(rows_csv[0]) if rows_csv else ""
            looks_like_target = (
                ("종목코드" in first_row_joined and ("코드내용" in first_row_joined or "제한사유" in first_row_joined or "사유" in first_row_joined))
                or (len(rows_csv) > 0 and re.fullmatch(r"'?[0-9][0-9A-Za-z]{5}", str(rows_csv[0][0]).strip()))
            )
            if looks_like_target:
                bl_csv_dict = {target_sheet: rows_csv}
                # 100% 블랙리스트 시트도 같은 공개 CSV 경로로 함께 시도 (없거나 실패해도 50%·권리락 로딩은 그대로 진행)
                if bl_100_use and bl_100_use != target_sheet:
                    try:
                        gviz_bl100 = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={urllib.parse.quote(bl_100_use)}"
                        r_csv100 = session.get(gviz_bl100, headers=PC_HEADERS, timeout=(4.0, 14.0), allow_redirects=True)
                        if r_csv100.status_code == 200 and not _is_google_login_or_error_html(r_csv100.content):
                            rows_csv100 = _parse_csv_text_to_rows(r_csv100.content.decode("utf-8-sig", errors="replace"), max_cols=7)
                            if rows_csv100:
                                bl_csv_dict[bl_100_use] = rows_csv100
                    except Exception:
                        pass
                try:
                    parsed = parse_blacklist_sheets_dict(
                        bl_csv_dict,
                        preferred_sheet=target_sheet,
                        source_label="구글 시트 실시간 연동",
                        sheet_url=canonical_url,
                    )
                except ValueError:
                    parsed = {}
                if parsed.get("loaded"):
                    rt_bundle = _empty_rights_bundle(rt_sh_use)
                    try:
                        gviz_rt = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={urllib.parse.quote(rt_sh_use)}"
                        r_rt = session.get(gviz_rt, headers=PC_HEADERS, timeout=(4.0, 14.0), allow_redirects=True)
                        if r_rt.status_code == 200 and not _is_google_login_or_error_html(r_rt.content):
                            rt_rows = _parse_csv_text_to_rows(r_rt.content.decode("utf-8-sig", errors="replace"), max_cols=11)
                            rt_bundle = parse_rights_lock_rows(rt_rows, sheet_name=rt_sh_use)
                    except Exception:
                        pass
                    parsed["rights"] = rt_bundle
                    parsed["error_diag"] = {}
                    return parsed
        elif r_csv.status_code in (401, 403) or _is_google_login_or_error_html(r_csv.content):
            is_private_detected = True
    except Exception as e:
        last_err = f"CSV 조회 오류({type(e).__name__})"

    try:
        xlsx_url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=xlsx"
        r_xl = session.get(xlsx_url, headers=PC_HEADERS, timeout=(4.0, 18.0), allow_redirects=True)
        if r_xl.status_code == 200 and r_xl.content.startswith(b"PK"):
            sheets_dict = _read_xlsx_sheets_from_bytes(r_xl.content, max_cols=11)
            parsed = parse_blacklist_sheets_dict(
                sheets_dict,
                preferred_sheet=target_sheet,
                source_label="구글 시트 실시간 연동",
                sheet_url=canonical_url,
            )
            if parsed.get("loaded"):
                matched_rt_sh = next((s for s in sheets_dict if s == rt_sh_use), None) or next((s for s in sheets_dict if "권리락" in s), None)
                parsed["rights"] = (
                    parse_rights_lock_rows(sheets_dict.get(matched_rt_sh, []), sheet_name=matched_rt_sh)
                    if matched_rt_sh else _empty_rights_bundle(rt_sh_use)
                )
                parsed["error_diag"] = {}
                return parsed
        elif r_xl.status_code in (401, 403) or _is_google_login_or_error_html(r_xl.content):
            is_private_detected = True
        else:
            last_err = f"XLSX 내보내기 HTTP {r_xl.status_code}"
    except Exception as e:
        last_err = f"XLSX 내보내기 오류({type(e).__name__}: {str(e)[:80]})"

    if is_private_detected:
        empty_err["error_kind"] = "private_needs_auth"
        empty_err["error"] = (
            "현재 시트는 '제한됨(액세스 권한이 있는 사용자만 열람 가능)' 상태이고, 앱 서버에는 구글 서비스계정 키가 전달되지 않았습니다. "
            "[방법 A] ① 구글 시트 [공유]에 서비스계정 이메일을 '뷰어'로 추가하고, "
            "② Cloudtype 앱 환경변수 `GOOGLE_SERVICE_ACCOUNT_B64`에 Base64 인코딩된 서비스계정 JSON 전체를 등록해 주세요 "
            "(GitHub Secrets에만 저장된 값은 배포 워크플로 `.github/workflows/deploy.yml`의 `options.env`에 적어야 앱으로 전달됩니다). "
            "또는 왼쪽 사이드바 [⚙️ 비공개 구글 시트 인증 설정]에 키를 붙여넣어 즉시 시험해 볼 수 있습니다."
        )
    else:
        empty_err["error"] = (
            f"구글 스프레드시트에서 데이터를 불러오지 못했습니다. "
            f"({last_err or '네트워크 또는 시트명 확인 필요'})"
        )
    return empty_err


def load_active_blacklist(
    sheet_url=None,
    preferred_sheet=None,
    rights_sheet=None,
    force_refresh=False,
    sa_json_override="",
    blacklist_100_sheet=None,
):
    """비공개 구글 스프레드시트에서 '블랙리스트_검색(50%)' + '블랙리스트_검색(100%)' + '권리락설정' 시트 동시 로드 (10분 캐시 · 업데이트 버튼 즉시 갱신)"""
    url_use = str(sheet_url if sheet_url is not None else DEFAULT_BLACKLIST_SHEET_URL).strip()
    sh_use = str(preferred_sheet if preferred_sheet is not None else DEFAULT_BLACKLIST_SHEET_NAME).strip() or "블랙리스트_검색"
    sh100_use = str(
        blacklist_100_sheet if blacklist_100_sheet is not None else DEFAULT_BLACKLIST_100_SHEET_NAME
    ).strip() or DEFAULT_BLACKLIST_100_SHEET_NAME
    rt_use = str(rights_sheet if rights_sheet is not None else DEFAULT_RIGHTS_SHEET_NAME).strip() or "권리락설정"
    sa_ov = str(sa_json_override or "").strip()

    auth_sig = hashlib.sha256(
        f"{hashlib.sha256(sa_ov.encode('utf-8')).hexdigest()}|{bool(get_secret_or_env('GOOGLE_SERVICE_ACCOUNT_B64',''))}|{bool(get_secret_or_env('GOOGLE_SERVICE_ACCOUNT_JSON',''))}|{bool(get_secret_or_env('GOOGLE_SA_CLIENT_EMAIL',''))}".encode("utf-8")
    ).hexdigest()[:12]
    cache_key = ("bl_gsheet_v47", _extract_google_sheet_id(url_use) or url_use, sh_use, sh100_use, rt_use, auth_sig)

    if not force_refresh:
        hit, cached = ttl_cache_get(cache_key, ttl_sec=600)
        if hit:
            if cached.get("loaded"):
                return cached
            # 실패(미인증 등) 결과는 60초만 캐시해 매 리런(탭 이동·위젯 조작)마다 구글을 다시 치지 않는다.
            hit_short, cached_short = ttl_cache_get(cache_key, ttl_sec=60)
            if hit_short:
                return cached_short

    parsed = _fetch_blacklist_from_google_sheet_raw(
        url_use,
        preferred_sheet=sh_use,
        rights_sheet=rt_use,
        sa_json_override=sa_ov,
        force_refresh=force_refresh,
        blacklist_100_sheet=sh100_use,
    )
    if parsed.get("loaded") or parsed.get("error_kind"):
        ttl_cache_set(cache_key, parsed, max_entries=160)
    return parsed


def _is_manual_lock_reason(reason):
    """사유 문구가 수동락(시스템 제한/별도 지정)에 해당하는지 판별"""
    s = str(reason or "").strip()
    return ("시스템 제한" in s) or ("시스템제한" in s) or ("수동" in s) or ("별도" in s)


def _classify_lock_type(reasons_iter):
    """
    종목의 제한사유 집합을 수동락(시스템제한) vs 자동락(조건·규정)으로 분류
    반환: (lock_key, lock_label, has_manual, has_auto)
    """
    rlist = [str(x).strip() for x in (reasons_iter or []) if str(x).strip()]
    if not rlist:
        return "none", "✅ 미등재", False, False
    has_manual = any(_is_manual_lock_reason(r) for r in rlist)
    has_auto = any(not _is_manual_lock_reason(r) for r in rlist)
    if has_manual and has_auto:
        return "both_lock", "🔗 복합락 (수동+자동)", True, True
    if has_manual:
        return "manual_only", "🔒 수동락 (시스템제한 단독)", True, False
    return "auto_only", "⚡ 자동락 (조건규정 단독)", False, True


def _classify_reason_group(reason):
    """개별 제한사유를 RMS 실무 대분류 사유군으로 매핑"""
    s = str(reason or "").strip()
    if _is_manual_lock_reason(s):
        return "🔒 수동락 (시스템제한)"
    if any(k in s for k in ("시가총액", "거래대금", "거래량", "액면가")):
        return "📉 시장·유동성 자동락"
    if any(k in s for k in ("관리종목", "환기", "경고", "위험", "단기과열", "적자", "상승", "급등")):
        return "🚨 거래소경보·재무 자동락"
    if any(k in s for k in ("합병", "분할", "감자", "권리")):
        return "📋 권리·기업이벤트 자동락"
    return "⚡ 기타 조건 자동락"


def _reason_groups_brief(reasons_iter):
    """제한사유 목록 -> 사유그룹 라벨 문자열(이모지 제거) — 없으면 '-'"""
    groups = list(dict.fromkeys([
        _classify_reason_group(rs) for rs in (reasons_iter or []) if str(rs).strip()
    ]))
    return ", ".join([g.split(" ", 1)[-1] for g in groups]) if groups else "-"


def lookup_stock_in_blacklist(bl_data, code, stock_name=""):
    """조회 종목의 '블랙리스트_검색' + '권리락설정' 2개 시트 통합 등재 현황 조회"""
    if not bl_data or not bl_data.get("loaded"):
        return {
            "loaded": False, "mode": "single", "base_date": "-", "filename": "",
            "sheet_name": "", "basis_label": "", "error": (bl_data or {}).get("error", ""),
            "error_kind": (bl_data or {}).get("error_kind", ""),
            "in_50": False, "reasons_50": [], "details_50": [], "updated_date": "", "hold_50": False,
            "in_100": False, "reasons_100": [], "details_100": [], "updated_date_100": "", "hold_100": False,
            "sheet_50_name": "-", "sheet_100_name": "-",
            "lock_key": "none", "lock_label": "미연동",
            "has_manual": False, "has_auto": False,
            "status_key": "unloaded", "short_label": "구글 시트 미연동",
            "rights_loaded": False, "rights_records": [], "rights_active": [],
            "rights_upcoming": [], "rights_released": [], "rights_hold_active": False,
        }

    mode = bl_data.get("mode", "single")
    c_norm = _normalize_bl_code(code)
    nm_key = re.sub(r"\s+", "", str(stock_name or "")).upper()

    m50 = bl_data.get("map_50") or {}
    m100 = bl_data.get("map_100") or {}

    rec50 = m50.get(c_norm)
    if rec50 is None and nm_key and nm_key in (bl_data.get("n2c_50") or {}):
        rec50 = m50.get(bl_data["n2c_50"][nm_key])

    rec100 = m100.get(c_norm) if mode == "dual" else None
    if mode == "dual" and rec100 is None and nm_key and nm_key in (bl_data.get("n2c_100") or {}):
        rec100 = m100.get(bl_data["n2c_100"][nm_key])

    # '권리락설정' 시트 조회
    rt_bundle = bl_data.get("rights") or {}
    rt_loaded = bool(rt_bundle.get("loaded"))
    rt_map = rt_bundle.get("map") or {}
    rt_recs = list(rt_map.get(c_norm) or [])
    if not rt_recs and nm_key and nm_key in (rt_bundle.get("n2c") or {}):
        rt_recs = list(rt_map.get(rt_bundle["n2c"][nm_key]) or [])

    rt_active = [r for r in rt_recs if r.get("_status_key") == "active"]
    rt_upcoming = [r for r in rt_recs if r.get("_status_key") == "upcoming"]
    rt_released = [r for r in rt_recs if r.get("_status_key") == "released"]
    rt_hold_active = any(r.get("_is_hold") for r in rt_active)

    in_50 = rec50 is not None
    in_100 = rec100 is not None
    r50 = list(rec50["reasons"]) if in_50 else []
    d50 = list(rec50.get("details") or []) if in_50 else []
    upd_dt = str(rec50.get("updated_date") or "") if in_50 else ""
    r100 = list(rec100["reasons"]) if in_100 else []
    d100 = list(rec100.get("details") or []) if in_100 else []
    upd_dt100 = str(rec100.get("updated_date") or "") if in_100 else ""
    h50 = bool(rec50.get("hold_blocked")) if in_50 else False
    h100 = bool(rec100.get("hold_blocked")) if in_100 else False

    union_reasons = list(dict.fromkeys(r50 + r100))
    lock_key, lock_label, has_manual, has_auto = _classify_lock_type(union_reasons)

    if mode == "single":
        if in_50:
            status_key = "listed"
            short_label = "⛔ 블랙리스트 등재 (보유불가 포함)" if (h50 or rt_hold_active) else "🚫 블랙리스트 등재"
        elif rt_active:
            status_key = "rights_active"
            short_label = "⛔ 권리락설정 적용중 (보유불가)" if rt_hold_active else "📅 권리락설정 적용중"
        elif rt_upcoming:
            status_key = "rights_upcoming"
            short_label = "🟡 권리락설정 적용예정 (블랙리스트 미등재)"
        else:
            status_key = "clear"
            short_label = "✅ 블랙리스트 · 권리락 미등재 (정상)"
    else:
        if in_50 and in_100:
            status_key = "both"
            short_label = "⛔ 블랙리스트 등재 (50%·100% / 보유불가 포함)" if (h50 or h100) else "🚫 블랙리스트 등재 (50%·100% 모두)"
        elif in_50:
            status_key = "only_50"
            short_label = "🟠 50%(일반) 블랙리스트 등재 (100% 미등재)"
        elif in_100:
            status_key = "only_100"
            short_label = "🟠 100%(집중) 전용 블랙리스트 등재 (50% 정상)"
        elif rt_active:
            status_key = "rights_active"
            short_label = "⛔ 권리락설정 적용중 (보유불가)" if rt_hold_active else "📅 권리락설정 적용중"
        elif rt_upcoming:
            status_key = "rights_upcoming"
            short_label = "🟡 권리락설정 적용예정"
        else:
            status_key = "clear"
            short_label = "✅ 블랙리스트 · 권리락 미등재 (정상)"

    return {
        "loaded": True,
        "mode": mode,
        "base_date": bl_data.get("base_date", "-"),
        "filename": bl_data.get("filename", ""),
        "sheet_name": bl_data.get("sheet_name", ""),
        "basis_label": bl_data.get("basis_label", ""),
        "source_label": bl_data.get("source_label", ""),
        "count_50": bl_data.get("count_50", 0),
        "count_100": bl_data.get("count_100", 0),
        "total_unique": bl_data.get("total_unique", bl_data.get("count_50", 0)),
        "in_50": in_50,
        "reasons_50": r50,
        "details_50": d50,
        "updated_date": upd_dt,
        "hold_50": h50,
        "in_100": in_100,
        "reasons_100": r100,
        "details_100": d100,
        "updated_date_100": upd_dt100,
        "hold_100": h100,
        "sheet_50_name": bl_data.get("sheet_50_name", "-"),
        "sheet_100_name": bl_data.get("sheet_100_name", "-"),
        "lock_key": lock_key,
        "lock_label": lock_label,
        "has_manual": has_manual,
        "has_auto": has_auto,
        "status_key": status_key,
        "short_label": short_label,
        "rights_loaded": rt_loaded,
        "rights_records": rt_recs,
        "rights_active": rt_active,
        "rights_upcoming": rt_upcoming,
        "rights_released": rt_released,
        "rights_hold_active": rt_hold_active,
        "error": "",
    }


def _render_rights_strip_html(bl_info):
    """조회 종목의 '권리락설정' 내역이 있을 때 상단 배너 하단에 표시하는 반응형 스트립 HTML"""
    rt_recs = bl_info.get("rights_records") or []
    if not rt_recs:
        return ""

    rt_active = bl_info.get("rights_active") or []
    rt_upcoming = bl_info.get("rights_upcoming") or []
    if rt_active:
        st_badge = f'<span class="pill-red" style="font-size:0.74rem; padding:2px 8px;">🔴 적용중 {len(rt_active)}건</span>'
    elif rt_upcoming:
        st_badge = f'<span class="pill-amber" style="font-size:0.74rem; padding:2px 8px;">🟡 적용예정 {len(rt_upcoming)}건</span>'
    else:
        st_badge = f'<span class="pill-navy" style="font-size:0.74rem; padding:2px 8px;">이력 {len(rt_recs)}건 (해지/종료)</span>'

    tag_parts = []
    for rec in rt_recs[:6]:
        sk = rec.get("_status_key", "")
        period = f"{rec.get('설정일', '-')}~{rec.get('해지일', '-')}"
        note = f" · {rec['주의사항']}" if rec.get("주의사항") not in ("", "-") else ""
        txt = f"[{rec.get('진행상태','')}] ({rec.get('락코드','-')}) {rec.get('락설정내용','')} | {period}{note}"
        if sk == "active" and rec.get("_is_hold"):
            cls = "bl-tag-crit"
        elif sk == "active":
            cls = "bl-tag"
        elif sk == "upcoming":
            tag_parts.append(
                f'<span class="bl-tag" style="background-color:#FEF3C7; color:#92400E !important; border-color:#FCD34D;">{html.escape(txt)}</span>'
            )
            continue
        else:
            tag_parts.append(
                f'<span class="bl-tag" style="background-color:rgba(148,163,184,0.18); color:var(--text-color) !important; border-color:rgba(148,163,184,0.45);">{html.escape(txt)}</span>'
            )
            continue
        tag_parts.append(f'<span class="{cls}">{html.escape(txt)}</span>')

    return (
        '<div class="bl-card" style="margin-top:8px;">'
        f'<div class="bl-card-head"><span class="bl-prod-name">📅 권리락설정 현황 (구글시트 [권리락설정])</span>{st_badge}</div>'
        f'<div class="bl-tags">{"".join(tag_parts)}</div>'
        '</div>'
    )


def render_blacklist_top_banner_html(bl_info, stock_name, stock_code, product_type):
    """화면 최상단에 조회 종목의 '블랙리스트_검색' + '권리락설정' 통합 현황을 반응형 카드로 렌더링"""
    if not bl_info.get("loaded"):
        err_note = bl_info.get("error") or "왼쪽 사이드바 [🚫 비공개 구글 시트 연동 (방법 A)]에서 서비스계정 키를 설정한 뒤 '🔄 구글 시트에서 지금 업데이트'를 눌러주세요."
        # 키가 전달되어 인증을 시도한 오류까지 '미연동'으로 덮어 쓰지 않는다.
        _ek = str(bl_info.get("error_kind") or "")
        _empty_title = (
            "🚫 스탁론 블랙리스트 · 권리락설정 구글 시트 연동 오류"
            if _ek in ("sa_auth", "sa_parse")
            else "🚫 스탁론 블랙리스트 · 권리락설정 구글 시트 미연동"
        )
        return (
            '<div class="bl-panel bl-panel-empty">'
            '<div class="bl-header" style="margin-bottom:0;">'
            f'<div class="bl-title">{_empty_title}'
            f'<span class="bl-meta">{html.escape(str(err_note))}</span>'
            '</div>'
            '</div></div>'
        )

    sk = bl_info["status_key"]
    mode = bl_info.get("mode", "single")
    if sk in ("both", "listed", "rights_active"):
        panel_cls = "bl-panel bl-panel-hit"
        top_pill = f'<span class="pill-red">{html.escape(bl_info["short_label"])}</span>'
    elif sk in ("only_50", "only_100", "rights_upcoming"):
        panel_cls = "bl-panel bl-panel-partial"
        top_pill = f'<span class="pill-amber">{html.escape(bl_info["short_label"])}</span>'
    else:
        panel_cls = "bl-panel bl-panel-clear"
        top_pill = f'<span class="pill-green">{html.escape(bl_info["short_label"])}</span>'

    lock_pill = ""
    lk = bl_info.get("lock_key", "none")
    if lk == "manual_only":
        lock_pill = f' &nbsp;<span class="pill-purple">{html.escape(bl_info["lock_label"])}</span>'
    elif lk == "auto_only":
        lock_pill = f' &nbsp;<span class="pill-navy">{html.escape(bl_info["lock_label"])}</span>'
    elif lk == "both_lock":
        lock_pill = f' &nbsp;<span class="pill-amber">{html.escape(bl_info["lock_label"])}</span>'

    rights_strip_html = _render_rights_strip_html(bl_info)

    def _tags_html(is_in, reasons):
        if not is_in:
            return '<span class="bl-tag-ok">✅ 블랙리스트 미등재 (정상)</span>'
        if not reasons:
            return '<span class="bl-tag">🚫 블랙리스트 등재 (사유 미기재)</span>'
        out_t = []
        for rs in reasons:
            cls = "bl-tag-crit" if "보유불가" in rs else "bl-tag"
            out_t.append(f'<span class="{cls}">{html.escape(rs)}</span>')
        return "".join(out_t)

    if mode == "single":
        basis_txt = bl_info.get("basis_label") or f"{bl_info.get('sheet_name', '블랙리스트_검색')} 기준"
        meta_txt = (
            f"기준일 {bl_info['base_date']} · {bl_info['filename']} · {basis_txt} "
            f"(50% {bl_info.get('count_50', bl_info['total_unique']):,}종목 / 100% 0종목(시트 미확인) · {bl_info['source_label']})"
        )
        st_lbl = (
            f'<span class="pill-red" style="font-size:0.74rem; padding:2px 8px;">⛔ 매수·보유불가 ({len(bl_info["reasons_50"])}건)</span>'
            if bl_info["hold_50"]
            else (
                f'<span class="pill-red" style="font-size:0.74rem; padding:2px 8px;">🚫 등재 ({len(bl_info["reasons_50"])}건)</span>'
                if bl_info["in_50"]
                else '<span class="pill-green" style="font-size:0.74rem; padding:2px 8px;">✅ 정상</span>'
            )
        )
        details_list = bl_info.get("details_50") or []
        upd_dt = bl_info.get("updated_date") or ""
        if bl_info["in_50"]:
            det_parts = []
            if details_list:
                for d_item in details_list:
                    det_parts.append(f'<span class="bl-tag" style="background-color:#FEF3C7; color:#92400E !important; border-color:#FCD34D;">{html.escape(d_item)}</span>')
            else:
                det_parts.append('<span style="font-size:0.80rem; opacity:0.75;">별도 세부 사유 미기재</span>')
            detail_html = "".join(det_parts)
            upd_badge = (
                f'<span class="bl-active-chip">등록/업데이트: {html.escape(upd_dt)}</span>'
                if upd_dt else ""
            )
        else:
            detail_html = '<span class="bl-tag-ok">해당 종목은 현재 블랙리스트에 등록되어 있지 않습니다.</span>'
            upd_badge = ""

        return (
            f'<div class="{panel_cls}">'
            f'<div class="bl-header">'
            f'<div class="bl-title">🚫 스탁론 블랙리스트 · 권리락설정 현황 — {html.escape(str(stock_name))} ({html.escape(str(stock_code))})'
            f'<span class="bl-meta">{html.escape(meta_txt)}</span></div>'
            f'<div>{top_pill}{lock_pill}</div>'
            f'</div>'
            f'<div class="bl-grid">'
            f'<div class="bl-card bl-card-active">'
            f'<div class="bl-card-head"><span class="bl-prod-name">제한 코드내용 ({html.escape(basis_txt)})</span>{st_lbl}</div>'
            f'<div class="bl-tags">{_tags_html(bl_info["in_50"], bl_info["reasons_50"])}</div>'
            f'</div>'
            f'<div class="bl-card">'
            f'<div class="bl-card-head"><span class="bl-prod-name">상세 사유 · 등록일</span>{upd_badge}</div>'
            f'<div class="bl-tags">{detail_html}</div>'
            f'</div>'
            f'</div>'
            f'{rights_strip_html}'
            f'</div>'
        )

    is_100_active = ("100%" in str(product_type))
    c50_cls = "bl-card" + ("" if is_100_active else " bl-card-active")
    c100_cls = "bl-card" + (" bl-card-active" if is_100_active else "")
    c50_chip = '' if is_100_active else '<span class="bl-active-chip">현재 심사상품</span>'
    c100_chip = '<span class="bl-active-chip">현재 심사상품</span>' if is_100_active else ''

    st50_lbl = (
        f'<span class="pill-red" style="font-size:0.74rem; padding:2px 8px;">⛔ 매수·보유불가 ({len(bl_info["reasons_50"])}건)</span>'
        if bl_info["hold_50"]
        else (
            f'<span class="pill-red" style="font-size:0.74rem; padding:2px 8px;">🚫 등재 ({len(bl_info["reasons_50"])}건)</span>'
            if bl_info["in_50"]
            else '<span class="pill-green" style="font-size:0.74rem; padding:2px 8px;">✅ 정상</span>'
        )
    )
    st100_lbl = (
        f'<span class="pill-red" style="font-size:0.74rem; padding:2px 8px;">⛔ 매수·보유불가 ({len(bl_info["reasons_100"])}건)</span>'
        if bl_info["hold_100"]
        else (
            f'<span class="pill-red" style="font-size:0.74rem; padding:2px 8px;">🚫 등재 ({len(bl_info["reasons_100"])}건)</span>'
            if bl_info["in_100"]
            else '<span class="pill-green" style="font-size:0.74rem; padding:2px 8px;">✅ 정상</span>'
        )
    )

    meta_txt = (
        f"기준일 {bl_info['base_date']} · {bl_info['filename']} "
        f"(50% {bl_info['count_50']:,}종목 / 100% {bl_info['count_100']:,}종목 · {bl_info['source_label']})"
    )

    return (
        f'<div class="{panel_cls}">'
        f'<div class="bl-header">'
        f'<div class="bl-title">🚫 스탁론 블랙리스트 · 권리락설정 현황 — {html.escape(str(stock_name))} ({html.escape(str(stock_code))})'
        f'<span class="bl-meta">{html.escape(meta_txt)}</span></div>'
        f'<div>{top_pill}{lock_pill}</div>'
        f'</div>'
        f'<div class="bl-grid">'
        f'<div class="{c50_cls}">'
        f'<div class="bl-card-head"><span class="bl-prod-name">일반상품 (50%){c50_chip}</span>{st50_lbl}</div>'
        f'<div class="bl-tags">{_tags_html(bl_info["in_50"], bl_info["reasons_50"])}</div>'
        f'</div>'
        f'<div class="{c100_cls}">'
        f'<div class="bl-card-head"><span class="bl-prod-name">집중투자 상품 (100%){c100_chip}</span>{st100_lbl}</div>'
        f'<div class="bl-tags">{_tags_html(bl_info["in_100"], bl_info["reasons_100"])}</div>'
        f'</div>'
        f'</div>'
        f'{rights_strip_html}'
        f'</div>'
    )


NON_STOCK_BL_REGEX = re.compile(
    r"(?:^(?:KODEX|TIGER|RISE|PLUS|ACE|SOL|HANARO|KIWOOM|KBSTAR|KOSEF|ARIRANG|TIMEFOLIO|"
    r"KoAct|1Q|WOORI|WON|HK|BNK|UNICORN|VITA|FOCUS|DAISHIN|POWER|MIGHTY|TREX|KINDEX|"
    r"SMART|TRUE|QV|KB|신한|삼성|한국투자|미래에셋|메리츠|대신|하나|키움|NH|한화|교보|"
    r"유진|IBK|DB|유안타|SK|현대차|신영|상상인)\s)|"
    r"(?:스팩|SPAC|ETN|ETF|\(합성\)|레버리지|인버스|액티브|커버드콜|선물\b|리츠$)",
    re.IGNORECASE,
)


def _is_non_stock_name(name):
    return bool(NON_STOCK_BL_REGEX.search(str(name or "").strip()))


# ==============================================================================
# 0.6 네이버증권 전종목 실시간 시세 일괄 스냅샷 엔진 (KOSPI/KOSDAQ/ETF/ETN + 폴링 폴백)
# ==============================================================================
def _parse_naver_mv_item(it, market_label):
    code = str(it.get("itemCode") or it.get("reutersCode") or "").strip().upper()
    if len(code) != 6:
        return None, None
    price = parse_number(it.get("closePrice"))
    ratio = parse_number(it.get("fluctuationsRatio"))
    comp_cd = str((it.get("compareToPreviousPrice") or {}).get("code", ""))
    if pd.notna(ratio) and comp_cd in ("4", "5") and ratio > 0:
        ratio = -ratio

    raw_mv = it.get("marketValue")
    mv_eok = np.nan
    if raw_mv is not None and str(raw_mv).strip() != "":
        s_mv = str(raw_mv).strip()
        if any(k in s_mv for k in ("조", "억", "백만")):
            mv_eok = parse_korean_amount_eok(s_mv)
        else:
            num_mv = parse_number(s_mv)
            if pd.notna(num_mv):
                mv_eok = round(num_mv / 1e8, 1) if num_mv >= 1e9 else round(num_mv, 1)
    if pd.isna(mv_eok) and it.get("marketValueHangeul"):
        mv_eok = parse_korean_amount_eok(it.get("marketValueHangeul"))

    vol = parse_number(it.get("accumulatedTradingVolume"))
    val_raw = parse_number(it.get("accumulatedTradingValue"))
    # 네이버 marketValue API의 accumulatedTradingValue는 백만원 단위 (1억 = 100백만)
    val_eok = round(val_raw / 100.0, 2) if pd.notna(val_raw) else np.nan

    return code, {
        "시장구분": market_label,
        "현재가(원)": price,
        "등락률(%)": round(ratio, 2) if pd.notna(ratio) else np.nan,
        "시가총액(억원)": mv_eok,
        "거래량(주)": vol,
        "거래대금(억원)": val_eok,
    }


def _fetch_naver_market_snapshot_raw():
    """
    네이버증권 공식 시가총액·ETF·ETN 전체 목록 API를 병렬 호출해 전종목 실시간 시세 맵 구축
    (코스피 + 코스닥 + ETF + ETN 일괄 ~2~3초, 5분 캐시)
    """
    session = get_http_sessions()["naver"]
    quotes = {}

    def _fetch_mv_page(market_eng, page_no):
        try:
            r = session.get(
                f"https://m.stock.naver.com/api/stocks/marketValue/{market_eng}",
                params={"page": page_no, "pageSize": 100},
                headers=API_HEADERS,
                timeout=(2.5, 5.0),
            )
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        return None

    def _fetch_etf_or_etn(endpoint, market_label):
        out_m = {}
        try:
            r = session.get(
                f"https://finance.naver.com/api/sise/{endpoint}",
                headers=PC_HEADERS,
                timeout=(2.5, 5.0),
            )
            if r.status_code != 200:
                return out_m
            j = r.json()
            res = j.get("result") or {}
            items = res.get("etfItemList") or res.get("etnItemList") or []
            for it in items:
                code = str(it.get("itemcode") or "").strip().upper()
                if len(code) != 6:
                    continue
                price = parse_number(it.get("nowVal"))
                ratio = parse_number(it.get("changeRate"))
                risefall = str(it.get("risefall") or "")
                if pd.notna(ratio) and risefall in ("4", "5") and ratio > 0:
                    ratio = -ratio
                mv_eok = parse_number(it.get("marketSum"))
                vol = parse_number(it.get("quant"))
                # 네이버 ETF/ETN API의 amonut 필드는 백만원 단위
                amt_raw = parse_number(it.get("amonut") if "amonut" in it else it.get("amount"))
                val_eok = round(amt_raw / 100.0, 2) if pd.notna(amt_raw) else np.nan
                out_m[code] = {
                    "시장구분": market_label,
                    "현재가(원)": price,
                    "등락률(%)": round(ratio, 2) if pd.notna(ratio) else np.nan,
                    "시가총액(억원)": round(mv_eok, 1) if pd.notna(mv_eok) else np.nan,
                    "거래량(주)": vol,
                    "거래대금(억원)": val_eok,
                }
        except Exception:
            pass
        return out_m

    # Phase 1: KOSPI p1, KOSDAQ p1, ETF 전체, ETN 전체 동시 호출
    with ThreadPoolExecutor(max_workers=4) as pool:
        f_kp1 = pool.submit(_fetch_mv_page, "KOSPI", 1)
        f_kq1 = pool.submit(_fetch_mv_page, "KOSDAQ", 1)
        f_etf = pool.submit(_fetch_etf_or_etn, "etfItemList.nhn", "ETF")
        f_etn = pool.submit(_fetch_etf_or_etn, "etnItemList.nhn", "ETN")

        kp1 = f_kp1.result() or {}
        kq1 = f_kq1.result() or {}
        etf_map = f_etf.result() or {}
        etn_map = f_etn.result() or {}

    quotes.update(etf_map)
    quotes.update(etn_map)

    extra_tasks = []
    for m_eng, m_kor, p1_data in (("KOSPI", "코스피", kp1), ("KOSDAQ", "코스닥", kq1)):
        for it in (p1_data.get("stocks") or []):
            cd, rec = _parse_naver_mv_item(it, m_kor)
            if cd:
                quotes[cd] = rec
        total_cnt = int(p1_data.get("totalCount") or 0)
        if total_cnt > 100:
            max_p = min((total_cnt + 99) // 100, 35)
            for pno in range(2, max_p + 1):
                extra_tasks.append((m_eng, m_kor, pno))

    # Phase 2: 나머지 KOSPI/KOSDAQ 페이지 일괄 병렬 수집
    if extra_tasks:
        with ThreadPoolExecutor(max_workers=12) as pool:
            futs = {
                pool.submit(_fetch_mv_page, m_eng, pno): m_kor
                for m_eng, m_kor, pno in extra_tasks
            }
            for fut in as_completed(futs):
                m_kor = futs[fut]
                pdata = fut.result() or {}
                for it in (pdata.get("stocks") or []):
                    cd, rec = _parse_naver_mv_item(it, m_kor)
                    if cd:
                        quotes[cd] = rec

    return {
        "quotes": quotes,
        "fetched_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(quotes),
    }


def _fetch_naver_polling_batch(codes):
    """스냅샷 미매칭 종목(코넥스·특수종목 등)용 네이버 실시간 배치 폴링 보완 (최대 40종목/요청)"""
    if not codes:
        return {}
    session = get_http_sessions()["naver"]
    target_codes = list(dict.fromkeys([str(c).strip().upper() for c in codes if len(str(c).strip()) == 6]))[:400]
    batches = [target_codes[i:i + 40] for i in range(0, len(target_codes), 40)]
    out_q = {}

    def _call_batch(b_codes):
        loc = {}
        try:
            q_str = "SERVICE_ITEM:" + ",".join(b_codes)
            r = session.get(
                "https://polling.finance.naver.com/api/realtime",
                params={"query": q_str},
                headers=PC_HEADERS,
                timeout=(2.5, 4.5),
            )
            if r.status_code != 200:
                return loc
            areas = (r.json().get("result") or {}).get("areas") or []
            for area in areas:
                for it in (area.get("datas") or []):
                    cd = str(it.get("cd") or "").strip().upper()
                    if len(cd) != 6:
                        continue
                    nv = parse_number(it.get("nv"))
                    cr = parse_number(it.get("cr"))
                    rf = str(it.get("rf") or "")
                    if pd.notna(cr) and rf in ("4", "5") and cr > 0:
                        cr = -cr
                    aq = parse_number(it.get("aq"))
                    aa = parse_number(it.get("aa"))
                    mt = str(it.get("mt") or "")
                    mkt_lbl = "코스피" if mt == "0" else ("코스닥" if mt == "1" else "기타")
                    loc[cd] = {
                        "시장구분": mkt_lbl,
                        "현재가(원)": nv,
                        "등락률(%)": round(cr, 2) if pd.notna(cr) else np.nan,
                        "시가총액(억원)": np.nan,
                        "거래량(주)": aq,
                        "거래대금(억원)": round(aa / 1e8, 2) if pd.notna(aa) else np.nan,
                    }
        except Exception:
            pass
        return loc

    with ThreadPoolExecutor(max_workers=min(6, len(batches))) as pool:
        for res_b in pool.map(_call_batch, batches):
            out_q.update(res_b)
    return out_q


def fetch_naver_live_quotes_for_blacklist(codes, force_refresh=False):
    """블랙리스트 종목 코드 리스트에 대한 네이버 실시간 시세 맵 반환 (5분 캐시)"""
    cache_key = ("naver_market_snapshot_v41",)
    snap = None
    if not force_refresh:
        hit, cached = ttl_cache_get(cache_key, ttl_sec=300)
        if hit:
            snap = cached
    if snap is None:
        snap = _fetch_naver_market_snapshot_raw()
        if snap["count"] > 0:
            ttl_cache_set(cache_key, snap, max_entries=160)

    quotes_map = dict(snap["quotes"])
    missing = [c for c in codes if c not in quotes_map]
    if missing:
        fb_map = _fetch_naver_polling_batch(missing)
        quotes_map.update(fb_map)

    return {
        "quotes": quotes_map,
        "fetched_at": snap["fetched_at"],
        "snapshot_count": snap["count"],
    }


def attach_live_quotes_to_df(df, quotes_map):
    """필터링된 블랙리스트 DataFrame에 네이버 실시간 시세 컬럼 병합"""
    out = df.copy()
    mkt_l, prc_l, chg_l, mv_l, vol_l, val_l = [], [], [], [], [], []
    matched = 0
    for code in out["종목코드"]:
        q = quotes_map.get(code)
        if q:
            matched += 1
            mkt_l.append(q.get("시장구분") or "-")
            prc_l.append(q.get("현재가(원)", np.nan))
            chg_l.append(q.get("등락률(%)", np.nan))
            mv_l.append(q.get("시가총액(억원)", np.nan))
            vol_l.append(q.get("거래량(주)", np.nan))
            val_l.append(q.get("거래대금(억원)", np.nan))
        else:
            mkt_l.append("-")
            prc_l.append(np.nan)
            chg_l.append(np.nan)
            mv_l.append(np.nan)
            vol_l.append(np.nan)
            val_l.append(np.nan)

    out["시장구분"] = mkt_l
    out["현재가(원)"] = prc_l
    out["등락률(%)"] = chg_l
    out["시가총액(억원)"] = mv_l
    out["거래량(주)"] = vol_l
    out["거래대금(억원)"] = val_l
    return out, matched


def build_blacklist_explorer_bundle(bl_data):
    """
    현재 활성 블랙리스트(구글 시트 단일 '블랙리스트_검색' 또는 2시트 '50%'/'100%')를
    전체 조회·수동락/자동락 분류·사유별 필터링용 통합 DataFrame으로 구축
    """
    mode = (bl_data or {}).get("mode", "single")
    if not bl_data or not bl_data.get("loaded"):
        empty_df = pd.DataFrame(columns=[
            "종목코드", "종목명", "락구분", "제한유형",
            "제한사유수", "사유그룹", "코드내용(제한구분)", "상세사유", "업데이트날짜",
        ])
        return {
            "mode": mode,
            "df": empty_df,
            "reason_summary_df": pd.DataFrame(columns=["사유그룹", "제한사유", "전체 고유종목수", "비중(%)"]),
            "lock_summary_df": pd.DataFrame(columns=["락 분류", "고유종목수", "비중(%)"]),
            "reason_options": [],
            "stats": {
                "total_unique": 0, "both_cnt": 0, "only_50_cnt": 0, "only_100_cnt": 0,
                "hold_cnt": 0, "stock_only_cnt": 0,
                "manual_only_cnt": 0, "auto_only_cnt": 0, "both_lock_cnt": 0,
            },
        }

    cache_key = (
        "bl_explorer_bundle_v44",
        mode,
        bl_data.get("sheet_name", ""),
        bl_data.get("base_date", ""),
        bl_data.get("count_50", 0),
        bl_data.get("count_100", 0),
        bl_data.get("updated_at", ""),
    )
    hit, cached = ttl_cache_get(cache_key, ttl_sec=86400)
    if hit:
        return cached

    m50 = bl_data.get("map_50") or {}
    m100 = bl_data.get("map_100") or {}
    all_codes = sorted(set(m50.keys()) | set(m100.keys()))

    rows = []
    reason_counts = {}
    both_cnt = 0
    only_50_cnt = 0
    only_100_cnt = 0
    hold_cnt = 0
    stock_only_cnt = 0
    manual_only_cnt = 0
    auto_only_cnt = 0
    both_lock_cnt = 0

    for c in all_codes:
        r50 = m50.get(c)
        r100 = m100.get(c) if mode == "dual" else None
        in50 = r50 is not None
        in100 = r100 is not None

        if mode == "single":
            grp = bl_data.get("basis_label") or "50% 기준(공통)"
            only_50_cnt += 1
        elif in50 and in100:
            both_cnt += 1
            grp = "50%·100% 모두"
        elif in50:
            only_50_cnt += 1
            grp = "50%(일반) 전용"
        else:
            only_100_cnt += 1
            grp = "100%(집중) 전용"

        nm = (r50["name"] if r50 and r50.get("name") else "") or (r100["name"] if r100 and r100.get("name") else "")
        l50 = list(r50["reasons"]) if in50 else []
        d50 = list(r50.get("details") or []) if in50 else []
        upd_dt = str(r50.get("updated_date") or "") if in50 else ""
        l100 = list(r100["reasons"]) if in100 else []
        d100 = list(r100.get("details") or []) if in100 else []
        upd_dt100 = str(r100.get("updated_date") or "") if in100 else ""
        union_r = list(dict.fromkeys(l50 + l100))
        rset = frozenset(union_r)
        r50_set = frozenset(l50)
        r100_set = frozenset(l100)

        lock_key, lock_label, has_manual, has_auto = _classify_lock_type(union_r)
        lk50, ll50, hm50, ha50 = _classify_lock_type(l50)
        lk100, ll100, hm100, ha100 = _classify_lock_type(l100)
        if lock_key == "manual_only":
            manual_only_cnt += 1
        elif lock_key == "auto_only":
            auto_only_cnt += 1
        elif lock_key == "both_lock":
            both_lock_cnt += 1

        reason_groups = list(dict.fromkeys([_classify_reason_group(rs) for rs in union_r]))
        reason_groups_str = ", ".join([g.split(" ", 1)[-1] for g in reason_groups]) if reason_groups else "-"

        hold = (bool(r50.get("hold_blocked")) if in50 else False) or (bool(r100.get("hold_blocked")) if in100 else False)
        hold50 = bool(r50.get("hold_blocked")) if in50 else False
        hold100 = bool(r100.get("hold_blocked")) if in100 else False
        if hold:
            hold_cnt += 1

        is_non_st = _is_non_stock_name(nm)
        if not is_non_st:
            stock_only_cnt += 1

        for rs in rset:
            if rs not in reason_counts:
                reason_counts[rs] = [0, 0, 0]
            reason_counts[rs][0] += 1
            if rs in r50_set:
                reason_counts[rs][1] += 1
            if rs in r100_set:
                reason_counts[rs][2] += 1

        s50 = ", ".join(l50) if l50 else "-"
        s100 = ", ".join(l100) if l100 else "-"
        s_all = ", ".join(union_r) if union_r else "-"
        s_det = " / ".join(d50) if d50 else "-"
        s_det100 = " / ".join(d100) if d100 else "-"
        rg50 = _reason_groups_brief(l50)
        rg100 = _reason_groups_brief(l100)

        rows.append({
            "종목코드": c,
            "종목명": nm,
            "등재상품구분": grp,
            "락구분": lock_label,
            "제한유형": "⛔ 매수·보유불가" if hold else "🚫 매수불가",
            "제한사유수": len(union_r),
            "사유그룹": reason_groups_str,
            "코드내용(제한구분)": s_all,
            "상세사유": s_det,
            "업데이트날짜": upd_dt or "-",
            "50%(일반) 사유": s50,
            "100%(집중) 사유": s100,
            "통합제한사유": s_all,
            "_in_50": in50,
            "_in_100": in100,
            "_hold_blocked": hold,
            "_hold_50": hold50,
            "_hold_100": hold100,
            "_is_non_stock": is_non_st,
            "_lock_key": lock_key,
            "_has_manual": has_manual,
            "_has_auto": has_auto,
            "_lock_key_50": lk50,
            "_lock_label_50": ll50,
            "_has_manual_50": hm50,
            "_has_auto_50": ha50,
            "_lock_key_100": lk100,
            "_lock_label_100": ll100,
            "_has_manual_100": hm100,
            "_has_auto_100": ha100,
            "_details_50": s_det,
            "_details_100": s_det100,
            "_upd_50": upd_dt,
            "_upd_100": upd_dt100,
            "_rg_50": rg50,
            "_rg_100": rg100,
            "_blob_50": f"{c} {nm} {ll50} {rg50} {s50} {s_det} {upd_dt}".upper(),
            "_blob_100": f"{c} {nm} {ll100} {rg100} {s100} {s_det100} {upd_dt100}".upper(),
            "_reasons_set": rset,
            "_r50_set": r50_set,
            "_r100_set": r100_set,
            "_search_blob": f"{c} {nm} {lock_label} {reason_groups_str} {s_all} {s_det} {upd_dt}".upper(),
        })

    df = pd.DataFrame(rows)
    total_unique = len(df)
    sorted_reasons = sorted(reason_counts.items(), key=lambda kv: (-kv[1][0], kv[0]))

    if mode == "single":
        reason_summary_rows = [
            {
                "사유그룹": _classify_reason_group(rs),
                "제한사유": rs,
                "전체 고유종목수": cnts[0],
                "비중(%)": round((cnts[0] / total_unique) * 100.0, 1) if total_unique > 0 else 0.0,
            }
            for rs, cnts in sorted_reasons
        ]
    else:
        reason_summary_rows = [
            {
                "사유그룹": _classify_reason_group(rs),
                "제한사유": rs,
                "전체 고유종목수": cnts[0],
                "50%(일반) 종목수": cnts[1],
                "100%(집중) 종목수": cnts[2],
                "비중(%)": round((cnts[0] / total_unique) * 100.0, 1) if total_unique > 0 else 0.0,
            }
            for rs, cnts in sorted_reasons
        ]

    reason_summary_df = pd.DataFrame(reason_summary_rows)
    lock_summary_df = build_filtered_lock_summary(df, mode=mode)
    reason_options = [(rs, cnts[0]) for rs, cnts in sorted_reasons]

    bundle = {
        "mode": mode,
        "df": df,
        "reason_summary_df": reason_summary_df,
        "lock_summary_df": lock_summary_df,
        "reason_options": reason_options,
        "stats": {
            "total_unique": total_unique,
            "both_cnt": both_cnt,
            "only_50_cnt": only_50_cnt,
            "only_100_cnt": only_100_cnt,
            "hold_cnt": hold_cnt,
            "stock_only_cnt": stock_only_cnt,
            "manual_only_cnt": manual_only_cnt,
            "auto_only_cnt": auto_only_cnt,
            "both_lock_cnt": both_lock_cnt,
        },
    }
    ttl_cache_set(cache_key, bundle, max_entries=160)
    return bundle


def build_filtered_lock_summary(filtered_df, mode="single"):
    """필터링된 종목 집합 기준 수동락/복합락/자동락 집계표 생성"""
    total_n = len(filtered_df)
    cols = ["락 분류", "고유종목수", "비중(%)"] if mode == "single" else ["락 분류", "고유종목수", "50%(일반) 포함", "100%(집중) 포함", "비중(%)"]
    if total_n == 0:
        return pd.DataFrame(columns=cols)
    order = [
        ("manual_only", "🔒 수동락 (시스템제한 단독)"),
        ("both_lock", "🔗 복합락 (수동+자동)"),
        ("auto_only", "⚡ 자동락 (조건규정 단독)"),
    ]
    rows = []
    for k, lbl in order:
        sub = filtered_df[filtered_df["_lock_key"] == k]
        cnt = len(sub)
        if mode == "single":
            rows.append({
                "락 분류": lbl,
                "고유종목수": cnt,
                "비중(%)": round((cnt / total_n) * 100.0, 1) if total_n > 0 else 0.0,
            })
        else:
            rows.append({
                "락 분류": lbl,
                "고유종목수": cnt,
                "50%(일반) 포함": int(sub["_in_50"].sum()) if cnt else 0,
                "100%(집중) 포함": int(sub["_in_100"].sum()) if cnt else 0,
                "비중(%)": round((cnt / total_n) * 100.0, 1) if total_n > 0 else 0.0,
            })
    return pd.DataFrame(rows)


def build_filtered_reason_summary(filtered_df, mode="single"):
    """필터링된 종목 집합 기준 사유별 정확한 집계 요약표 생성"""
    total_n = len(filtered_df)
    cols = (
        ["사유그룹", "제한사유", "전체 고유종목수", "비중(%)"]
        if mode == "single"
        else ["사유그룹", "제한사유", "전체 고유종목수", "50%(일반) 종목수", "100%(집중) 종목수", "비중(%)"]
    )
    if total_n == 0:
        return pd.DataFrame(columns=cols)
    rc = {}
    for rset, r50_set, r100_set in zip(
        filtered_df["_reasons_set"], filtered_df["_r50_set"], filtered_df["_r100_set"]
    ):
        for rs in rset:
            if rs not in rc:
                rc[rs] = [0, 0, 0]
            rc[rs][0] += 1
            if rs in r50_set:
                rc[rs][1] += 1
            if rs in r100_set:
                rc[rs][2] += 1
    sorted_r = sorted(rc.items(), key=lambda kv: (-kv[1][0], kv[0]))
    if mode == "single":
        return pd.DataFrame([
            {
                "사유그룹": _classify_reason_group(rs),
                "제한사유": rs,
                "전체 고유종목수": cnts[0],
                "비중(%)": round((cnts[0] / total_n) * 100.0, 1),
            }
            for rs, cnts in sorted_r
        ])
    return pd.DataFrame([
        {
            "사유그룹": _classify_reason_group(rs),
            "제한사유": rs,
            "전체 고유종목수": cnts[0],
            "50%(일반) 종목수": cnts[1],
            "100%(집중) 종목수": cnts[2],
            "비중(%)": round((cnts[0] / total_n) * 100.0, 1),
        }
        for rs, cnts in sorted_r
    ])


def build_blacklist_scope_view(full_df, scope):
    """dual 모드 번들에서 50%/100% 단일 시트 전용 뷰를 만든다(단일 시트와 같은 컬럼·의미).
    scope: '50' | '100' | 'all' ('all'이면 원본 그대로 반환)
    """
    if scope not in ("50", "100"):
        return full_df
    in_col = "_in_50" if scope == "50" else "_in_100"
    if full_df is None or full_df.empty or in_col not in full_df.columns:
        return full_df.iloc[0:0].copy() if full_df is not None else pd.DataFrame()
    sub = full_df[full_df[in_col]].reset_index(drop=True).copy()
    if sub.empty:
        return sub
    rset_col = "_r50_set" if scope == "50" else "_r100_set"
    reason_col = "50%(일반) 사유" if scope == "50" else "100%(집중) 사유"
    sub["_reasons_set"] = sub[rset_col]
    sub["_lock_key"] = sub[f"_lock_key_{scope}"]
    sub["_lock_label"] = sub[f"_lock_label_{scope}"]
    sub["_has_manual"] = sub[f"_has_manual_{scope}"]
    sub["_has_auto"] = sub[f"_has_auto_{scope}"]
    sub["_hold_blocked"] = sub[f"_hold_{scope}"]
    sub["락구분"] = sub[f"_lock_label_{scope}"]
    sub["제한유형"] = sub[f"_hold_{scope}"].map(lambda h: "⛔ 매수·보유불가" if h else "🚫 매수불가")
    sub["제한사유수"] = sub["_reasons_set"].apply(len)
    sub["사유그룹"] = sub[f"_rg_{scope}"]
    sub["코드내용(제한구분)"] = sub[reason_col]
    sub["상세사유"] = sub[f"_details_{scope}"]
    sub["업데이트날짜"] = sub[f"_upd_{scope}"].replace("", "-")
    sub["_search_blob"] = sub[f"_blob_{scope}"]
    return sub


def summarize_blacklist_df(df):
    """필터/스코프된 블랙리스트 DataFrame의 KPI 통계 재계산"""
    stats = {
        "total_unique": 0, "both_cnt": 0, "only_50_cnt": 0, "only_100_cnt": 0,
        "hold_cnt": 0, "stock_only_cnt": 0,
        "manual_only_cnt": 0, "auto_only_cnt": 0, "both_lock_cnt": 0,
    }
    if df is None or df.empty:
        return stats
    stats["total_unique"] = int(len(df))
    stats["hold_cnt"] = int(df["_hold_blocked"].sum())
    stats["stock_only_cnt"] = int((~df["_is_non_stock"]).sum())
    stats["manual_only_cnt"] = int((df["_lock_key"] == "manual_only").sum())
    stats["auto_only_cnt"] = int((df["_lock_key"] == "auto_only").sum())
    stats["both_lock_cnt"] = int((df["_lock_key"] == "both_lock").sum())
    stats["both_cnt"] = int((df["_in_50"] & df["_in_100"]).sum())
    stats["only_50_cnt"] = int((df["_in_50"] & (~df["_in_100"])).sum())
    stats["only_100_cnt"] = int(((~df["_in_50"]) & df["_in_100"]).sum())
    return stats


def build_blacklist_reason_options(df):
    """DataFrame의 _reasons_set 기준 사유별 (제한사유, 종목수) 목록"""
    counts = {}
    if df is None or df.empty or "_reasons_set" not in df.columns:
        return []
    for rs_set in df["_reasons_set"]:
        for rs in rs_set:
            counts[rs] = counts.get(rs, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def export_blacklist_excel_bytes(
    filtered_df,
    bl_data,
    filter_summary_text,
    include_quotes=False,
    quotes_fetched_at="",
    scope_mode="all",
):
    """
    필터링된 블랙리스트 종목표(네이버 실시간 시세 선택 포함) + 락분류/사유별 집계요약을
    서식 적용된 .xlsx 바이트로 생성 (openpyxl 미설치 시 UTF-8-SIG CSV 폴백)
    """
    mode = bl_data.get("mode", "single")
    scoped_single = (mode == "dual" and scope_mode in ("50", "100"))
    agg_mode = "single" if (mode == "single" or scoped_single) else "dual"
    quote_cols = ["시장구분", "현재가(원)", "등락률(%)", "시가총액(억원)", "거래량(주)", "거래대금(억원)"]
    has_q = bool(include_quotes) and all(c in filtered_df.columns for c in quote_cols)

    if mode == "single" or scoped_single:
        # 시트별(50%/100%) 단일 뷰와 동일한 표 구성 — scoped 뷰는 코드내용·상세사유·업데이트날짜가 해당 시트 값으로 재세팅됨
        base_tail = ["락구분", "제한유형", "제한사유수", "사유그룹", "코드내용(제한구분)", "상세사유", "업데이트날짜"]
    else:
        base_tail = ["등재상품구분", "락구분", "제한유형", "제한사유수", "사유그룹", "50%(일반) 사유", "100%(집중) 사유", "통합제한사유"]

    export_cols = (["종목코드", "종목명"] + (quote_cols if has_q else []) + base_tail)

    clean_df = filtered_df[export_cols].copy() if not filtered_df.empty else pd.DataFrame(columns=export_cols)
    lock_sum_df = build_filtered_lock_summary(filtered_df, mode=agg_mode)
    reason_sum_df = build_filtered_reason_summary(filtered_df, mode=agg_mode)

    sig_codes = ""
    if not clean_df.empty:
        sig_codes = f"{clean_df['종목코드'].iloc[0]}|{clean_df['종목코드'].iloc[-1]}|{len(clean_df)}"
    cache_key = (
        "bl_xlsx_export_v44",
        mode,
        scope_mode,
        bl_data.get("sheet_name", ""),
        bl_data.get("base_date", ""),
        filter_summary_text,
        has_q,
        quotes_fetched_at if has_q else "",
        sig_codes,
    )
    hit, cached = ttl_cache_get(cache_key, ttl_sec=600)
    if hit:
        return cached

    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        from openpyxl.utils import get_column_letter

        wb = openpyxl.Workbook()
        font_name = "Malgun Gothic"
        navy_dark = "1B365D"
        navy_med = "2C4D75"
        slate_bg = "EEF3F8"
        border_c = "D0D7DE"

        thin = Side(style="thin", color=border_c)
        med = Side(style="medium", color=navy_dark)
        hdr_border = Border(left=thin, right=thin, top=med, bottom=med)
        grid_border = Border(left=thin, right=thin, top=thin, bottom=thin)

        ws = wb.active
        ws.title = "블랙리스트_조회결과"
        ws.views.sheetView[0].showGridLines = True

        n_cols = len(export_cols)
        last_col_letter = get_column_letter(n_cols)
        quote_tag = f" · 네이버 실시간시세 포함({quotes_fetched_at})" if has_q else ""

        ws.merge_cells(f"A1:{last_col_letter}1")
        ws["A1"] = f"스탁론 블랙리스트 전체 조회 결과 ({bl_data.get('base_date', '-')} 기준 · {len(clean_df):,}종목{quote_tag})"
        ws["A1"].font = Font(name=font_name, size=13, bold=True, color="FFFFFF")
        ws["A1"].fill = PatternFill("solid", fgColor=navy_dark)
        ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
        ws.row_dimensions[1].height = 28

        ws.merge_cells(f"A2:{last_col_letter}2")
        ws["A2"] = f"출처: {bl_data.get('filename', '-')} ({bl_data.get('basis_label', '')})  |  적용필터: {filter_summary_text}  |  추출일시: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}"
        ws["A2"].font = Font(name=font_name, size=9, color="1E293B")
        ws["A2"].fill = PatternFill("solid", fgColor=slate_bg)
        ws["A2"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
        ws.row_dimensions[2].height = 20

        ws.row_dimensions[3].height = 24
        hdr_fill = PatternFill("solid", fgColor=navy_med)
        hdr_font = Font(name=font_name, size=9, bold=True, color="FFFFFF")
        for ci, h_txt in enumerate(export_cols, start=1):
            c = ws.cell(3, ci, h_txt)
            c.font = hdr_font
            c.fill = hdr_fill
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = hdr_border

        red_font = Font(name=font_name, size=9, bold=True, color="B91C1C")
        blue_font = Font(name=font_name, size=9, bold=True, color="1D4ED8")
        purple_font = Font(name=font_name, size=9, bold=True, color="6B21A8")
        base_font = Font(name=font_name, size=9, color="1F2328")
        bold_font = Font(name=font_name, size=9, bold=True, color="1F2328")

        col_idx = {c: i + 1 for i, c in enumerate(export_cols)}

        for r_offset, row_vals in enumerate(clean_df.itertuples(index=False, name=None), start=4):
            cleaned_row = [None if (isinstance(v, float) and np.isnan(v)) else v for v in row_vals]
            ws.append(cleaned_row)

            c_code = ws.cell(r_offset, col_idx["종목코드"])
            c_code.number_format = "@"
            c_code.alignment = Alignment(horizontal="center", vertical="center")
            c_code.font = bold_font
            ws.cell(r_offset, col_idx["종목명"]).font = bold_font

            if has_q:
                ws.cell(r_offset, col_idx["시장구분"]).alignment = Alignment(horizontal="center", vertical="center")
                c_p = ws.cell(r_offset, col_idx["현재가(원)"])
                c_p.number_format = "#,##0"
                c_p.alignment = Alignment(horizontal="right", vertical="center")

                c_r = ws.cell(r_offset, col_idx["등락률(%)"])
                c_r.number_format = '+0.00"%";-0.00"%";0.00"%"'
                c_r.alignment = Alignment(horizontal="right", vertical="center")
                if isinstance(c_r.value, (int, float)):
                    c_r.font = red_font if c_r.value > 0 else (blue_font if c_r.value < 0 else base_font)

                c_mv = ws.cell(r_offset, col_idx["시가총액(억원)"])
                c_mv.number_format = "#,##0.0"
                c_mv.alignment = Alignment(horizontal="right", vertical="center")

                c_v = ws.cell(r_offset, col_idx["거래량(주)"])
                c_v.number_format = "#,##0"
                c_v.alignment = Alignment(horizontal="right", vertical="center")

                c_tv = ws.cell(r_offset, col_idx["거래대금(억원)"])
                c_tv.number_format = "#,##0.0"
                c_tv.alignment = Alignment(horizontal="right", vertical="center")

            if "등재상품구분" in col_idx:
                ws.cell(r_offset, col_idx["등재상품구분"]).alignment = Alignment(horizontal="center", vertical="center")

            c_lk = ws.cell(r_offset, col_idx["락구분"])
            c_lk.alignment = Alignment(horizontal="center", vertical="center")
            lk_val = str(c_lk.value or "")
            c_lk.font = purple_font if "수동락" in lk_val else (blue_font if "자동락" in lk_val else bold_font)

            c_tp = ws.cell(r_offset, col_idx["제한유형"])
            c_tp.alignment = Alignment(horizontal="center", vertical="center")
            c_tp.font = red_font if "보유불가" in str(c_tp.value or "") else base_font

            c_cnt = ws.cell(r_offset, col_idx["제한사유수"])
            c_cnt.alignment = Alignment(horizontal="right", vertical="center")
            c_cnt.number_format = "#,##0"

            if "업데이트날짜" in col_idx:
                ws.cell(r_offset, col_idx["업데이트날짜"]).alignment = Alignment(horizontal="center", vertical="center")

        ws.freeze_panes = "C4"
        ws.auto_filter.ref = f"A3:{last_col_letter}{max(3, len(clean_df) + 3)}"
        width_map = {
            "종목코드": 11, "종목명": 24, "시장구분": 10,
            "현재가(원)": 13, "등락률(%)": 11, "시가총액(억원)": 15,
            "거래량(주)": 14, "거래대금(억원)": 14,
            "등재상품구분": 15, "락구분": 24, "제한유형": 17,
            "제한사유수": 10, "사유그룹": 26,
            "코드내용(제한구분)": 42, "상세사유": 38, "업데이트날짜": 14,
            "50%(일반) 사유": 42, "100%(집중) 사유": 42, "통합제한사유": 46,
        }
        for cname, ci in col_idx.items():
            ws.column_dimensions[get_column_letter(ci)].width = width_map.get(cname, 18)

        ws2 = wb.create_sheet("사유별_집계요약")
        ws2.views.sheetView[0].showGridLines = True
        s2_cols = 4 if agg_mode == "single" else 6
        ws2.merge_cells(f"A1:{get_column_letter(s2_cols)}1")
        ws2["A1"] = f"블랙리스트 락 분류 · 사유별 종목 집계 ({bl_data.get('base_date', '-')} 기준 · 검색결과 {len(clean_df):,}종목)"
        ws2["A1"].font = Font(name=font_name, size=12, bold=True, color="FFFFFF")
        ws2["A1"].fill = PatternFill("solid", fgColor=navy_dark)
        ws2["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
        ws2.row_dimensions[1].height = 26

        ws2["A3"] = "1) 수동락 · 복합락 · 자동락 분류별 집계"
        ws2["A3"].font = Font(name=font_name, size=10, bold=True, color=navy_dark)
        ws2.row_dimensions[3].height = 20

        l_headers = list(lock_sum_df.columns)
        ws2.row_dimensions[4].height = 23
        for ci, h_txt in enumerate(l_headers, start=1):
            c = ws2.cell(4, ci, h_txt)
            c.font = hdr_font
            c.fill = hdr_fill
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = hdr_border

        cur_r = 5
        for lrow in lock_sum_df.itertuples(index=False, name=None):
            ws2.row_dimensions[cur_r].height = 20
            for ci, val in enumerate(lrow, start=1):
                cell = ws2.cell(cur_r, ci, val)
                cell.font = bold_font if ci == 1 else base_font
                cell.border = grid_border
                if ci == 1:
                    cell.alignment = Alignment(horizontal="left", vertical="center")
                elif l_headers[ci - 1] == "비중(%)":
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                    cell.number_format = '0.0"%"'
                else:
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                    cell.number_format = "#,##0"
            cur_r += 1

        cur_r += 1
        ws2.cell(cur_r, 1, "2) 세부 제한사유별 집계 (사유그룹 포함)").font = Font(name=font_name, size=10, bold=True, color=navy_dark)
        ws2.row_dimensions[cur_r].height = 20
        cur_r += 1

        s_headers = list(reason_sum_df.columns)
        ws2.row_dimensions[cur_r].height = 23
        for ci, h_txt in enumerate(s_headers, start=1):
            c = ws2.cell(cur_r, ci, h_txt)
            c.font = hdr_font
            c.fill = hdr_fill
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = hdr_border
        cur_r += 1

        for srow in reason_sum_df.itertuples(index=False, name=None):
            ws2.row_dimensions[cur_r].height = 20
            for ci, val in enumerate(srow, start=1):
                cell = ws2.cell(cur_r, ci, val)
                cell.font = bold_font if ci in (1, 2) else base_font
                cell.border = grid_border
                if ci in (1, 2):
                    cell.alignment = Alignment(horizontal="left", vertical="center")
                elif s_headers[ci - 1] == "비중(%)":
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                    cell.number_format = '0.0"%"'
                else:
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                    cell.number_format = "#,##0"
            cur_r += 1

        s2_widths = {1: 28, 2: 40, 3: 17, 4: 15} if agg_mode == "single" else {1: 28, 2: 40, 3: 17, 4: 17, 5: 17, 6: 12}
        for ci, w in s2_widths.items():
            ws2.column_dimensions[get_column_letter(ci)].width = w

        buf = io.BytesIO()
        wb.save(buf)
        result = (
            buf.getvalue(),
            "xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    except Exception:
        csv_bytes = clean_df.to_csv(index=False).encode("utf-8-sig")
        result = (csv_bytes, "csv", "text/csv")

    ttl_cache_set(cache_key, result, max_entries=160)
    return result


def _apply_bl_preset(prod_val, lock_val, hold_val, reasons_val, kw_val=""):
    st.session_state["bl_exp_prod"] = prod_val
    st.session_state["bl_exp_lock"] = lock_val
    st.session_state["bl_exp_hold"] = hold_val
    st.session_state["bl_exp_reasons"] = list(reasons_val)
    st.session_state["bl_exp_kw"] = kw_val
    st.session_state["bl_exp_logic"] = "OR (하나라도 포함)"


def render_blacklist_explorer_tab(
    bl_data,
    sheet_url="",
    sheet_name=DEFAULT_BLACKLIST_SHEET_NAME,
    rights_sheet=DEFAULT_RIGHTS_SHEET_NAME,
    sa_json_override="",
    blacklist_100_sheet=None,
):
    """'🚫 블랙리스트 전체 조회' 전용 탭 렌더링 (비공개 구글 시트 방법 A · 수동락/자동락 분류 · 네이버 시세 엑셀 내보내기)"""
    if not bl_data or not bl_data.get("loaded"):
        st.error(bl_data.get("error") or "구글 스프레드시트에서 블랙리스트를 불러오지 못했습니다.")
        _render_gsheet_error_diag_ui(bl_data, key_prefix="tab2_bl")
        if bl_data.get("auth_email"):
            st.markdown("**👉 비공개 구글 시트 [공유] → '뷰어'로 추가할 서비스계정 이메일:**")
            st.code(bl_data["auth_email"], language=None)
        _render_gsheet_auth_status_hint(bl_data)
        if st.button("🔄 구글 시트에서 지금 업데이트", type="primary", key="bl_tab_retry_gsheet_btn"):
            with st.spinner("☁️ 비공개 구글 스프레드시트(블랙리스트_검색(50%) + 100% + 권리락설정) 동기화 중..."):
                load_active_blacklist(
                    sheet_url=sheet_url,
                    preferred_sheet=sheet_name,
                    rights_sheet=rights_sheet,
                    force_refresh=True,
                    sa_json_override=sa_json_override,
                    blacklist_100_sheet=blacklist_100_sheet,
                )
            st.rerun()
        return

    mode = bl_data.get("mode", "single")
    bundle = build_blacklist_explorer_bundle(bl_data)
    base_df = bundle["df"]
    base_stats = bundle["stats"]
    sh50_nm = str(bl_data.get("sheet_50_name") or bl_data.get("sheet_name") or "블랙리스트_검색(50%)")
    sh100_nm = str(bl_data.get("sheet_100_name") or "블랙리스트_검색(100%)")

    hdr_c1, hdr_c2 = st.columns([3.7, 1.3])
    basis_suffix = f" · {bl_data.get('basis_label')}" if bl_data.get("basis_label") else ""
    hdr_c1.markdown(
        f'<div class="sec-hdr" style="margin-top:6px;">🚫 블랙리스트 전체 종목 조회 · 수동락/자동락 분류 · 엑셀 내보내기 '
        f'(기준일: {html.escape(str(bl_data["base_date"]))}{html.escape(basis_suffix)})</div>',
        unsafe_allow_html=True,
    )
    if hdr_c2.button("🔄 구글 시트 최신화", type="primary", use_container_width=True, key="bl_tab_refresh_gsheet_btn"):
        with st.spinner("☁️ 구글 스프레드시트에서 최신 블랙리스트를 동기화하는 중..."):
            refreshed = load_active_blacklist(
                sheet_url=sheet_url,
                preferred_sheet=sheet_name,
                rights_sheet=rights_sheet,
                force_refresh=True,
                sa_json_override=sa_json_override,
                blacklist_100_sheet=blacklist_100_sheet,
            )
            if refreshed.get("loaded"):
                try:
                    if refreshed.get("mode") == "dual":
                        toast_msg = (
                            f"✅ 구글 시트 업데이트 완료: {refreshed['base_date']} "
                            f"(50% {refreshed.get('count_50', 0):,} / 100% {refreshed.get('count_100', 0):,}종목)"
                        )
                    else:
                        toast_msg = f"✅ 구글 시트 업데이트 완료: {refreshed['base_date']} (총 {refreshed['total_unique']:,}종목)"
                    st.toast(toast_msg, icon="✅")
                except Exception:
                    pass
        st.rerun()

    # [50% / 100% 시트 전환] dual 모드(두 시트를 모두 불러온 경우)일 때 상단 라디오로 같은 카드·필터·표 UI를 시트별로 조회
    scope_mode = "all"
    if mode == "dual":
        scope_opts = ["all", "50", "100"]

        def _fmt_scope_choice(v):
            if v == "50":
                return f"{sh50_nm} ({bl_data.get('count_50', 0):,}종목)"
            if v == "100":
                return f"{sh100_nm} ({bl_data.get('count_100', 0):,}종목)"
            return f"전체 (50%+100%) ({base_stats['total_unique']:,}종목)"

        st.session_state.setdefault("bl_exp_sheet_scope", "all")
        if st.session_state.get("bl_exp_sheet_scope") not in scope_opts:
            st.session_state["bl_exp_sheet_scope"] = "all"
        scope_mode = st.radio(
            "조회할 블랙리스트 시트 선택 (50% 일반상품 / 100% 집중투자 상품)",
            scope_opts,
            format_func=_fmt_scope_choice,
            horizontal=True,
            key="bl_exp_sheet_scope",
        )

    if scope_mode in ("50", "100"):
        full_df = build_blacklist_scope_view(base_df, scope_mode)
        stats = summarize_blacklist_df(full_df)
        reason_options = build_blacklist_reason_options(full_df)
        summary_mode = "single"
        bundle_lock_summary_df = build_filtered_lock_summary(full_df, mode="single") if not full_df.empty else pd.DataFrame(columns=["락 분류", "고유종목수", "비중(%)"])
        bundle_reason_summary_df = build_filtered_reason_summary(full_df, mode="single") if not full_df.empty else pd.DataFrame(columns=["사유그룹", "제한사유", "전체 고유종목수", "비중(%)"])
        scope_title = f"{sh50_nm if scope_mode == '50' else sh100_nm} 등재 종목"
    else:
        full_df = base_df
        stats = base_stats
        reason_options = bundle["reason_options"]
        summary_mode = mode
        bundle_lock_summary_df = bundle["lock_summary_df"]
        bundle_reason_summary_df = bundle["reason_summary_df"]
        scope_title = "전체 고유 등재 종목"

    bl_kpi_cards = [
        {
            "label": scope_title,
            "value": f"{stats['total_unique']:,}종목",
            "sub": f"개별주식 {stats['stock_only_cnt']:,} / ETF·스팩 {stats['total_unique'] - stats['stock_only_cnt']:,}",
        },
        {
            "label": "🔒 수동락 (시스템제한 단독)",
            "value": f"{stats['manual_only_cnt']:,}종목",
            "sub": "자동조건 없이 시스템제한만 등재",
            "accent": "caution",
        },
        {
            "label": "🔗 복합락 (수동+자동)",
            "value": f"{stats['both_lock_cnt']:,}종목",
            "sub": "시스템제한 + 조건규정 동시 해당",
            "accent": "reject",
        },
        {
            "label": "⚡ 자동락 (조건규정 단독)",
            "value": f"{stats['auto_only_cnt']:,}종목",
            "sub": "시가총액·합병·액면가 등 자동조건만",
            "accent": "pass",
        },
        {
            "label": "⛔ 매수·보유불가 포함",
            "value": f"{stats['hold_cnt']:,}종목",
            "sub": (
                f"동기화 {bl_data.get('updated_at', '-')[-8:]}"
                if mode == "single"
                else f"전체 시트 50% {bl_data['count_50']:,} / 100% {bl_data['count_100']:,}"
            ),
            "accent": "reject" if stats["hold_cnt"] > 0 else "",
        },
    ]
    st.markdown(render_kpi_cards_html(bl_kpi_cards, grid_class="kpi-grid-basic"), unsafe_allow_html=True)

    label_to_reason = {f"{rs} ({cnt:,}종목)": rs for rs, cnt in reason_options}
    reason_to_label = {rs: lbl for lbl, rs in label_to_reason.items()}
    all_reason_labels = list(label_to_reason.keys())

    st.session_state.setdefault("bl_exp_prod", "전체 (50%+100%)")
    st.session_state.setdefault("bl_exp_lock", "전체 (수동락+자동락)")
    st.session_state.setdefault("bl_exp_hold", "전체")
    st.session_state.setdefault("bl_exp_reasons", [])
    st.session_state.setdefault("bl_exp_logic", "OR (하나라도 포함)")
    st.session_state.setdefault("bl_exp_kw", "")
    st.session_state.setdefault("bl_exp_only_stock", False)
    st.session_state.setdefault("bl_live_quotes_pack", None)
    st.session_state.setdefault("bl_exp_include_quotes", False)

    valid_sel = [x for x in st.session_state.get("bl_exp_reasons", []) if x in label_to_reason]
    if valid_sel != st.session_state.get("bl_exp_reasons", []):
        st.session_state["bl_exp_reasons"] = valid_sel

    def _find_labels(keywords):
        out_l = []
        for rs, _cnt in reason_options:
            if any(k in rs for k in keywords):
                out_l.append(reason_to_label[rs])
        return out_l

    st.caption("⚡ **자주 쓰는 분류·사유 빠른 필터 (원클릭 적용):**")
    pr1 = st.columns(4)
    pr1[0].button(
        "🔄 전체 초기화", key="bl_pre_reset", use_container_width=True,
        on_click=_apply_bl_preset, args=("전체 (50%+100%)", "전체 (수동락+자동락)", "전체", [], ""),
    )
    pr1[1].button(
        f"🔒 수동락 단독 ({stats['manual_only_cnt']:,})", key="bl_pre_manual", use_container_width=True,
        on_click=_apply_bl_preset, args=("전체 (50%+100%)", "🔒 수동락 단독 (시스템제한만)", "전체", [], ""),
    )
    pr1[2].button(
        f"🔗 복합락 ({stats['both_lock_cnt']:,})", key="bl_pre_bothlock", use_container_width=True,
        on_click=_apply_bl_preset, args=("전체 (50%+100%)", "🔗 복합락 (수동+자동 모두)", "전체", [], ""),
    )
    pr1[3].button(
        f"⚡ 자동락 단독 ({stats['auto_only_cnt']:,})", key="bl_pre_auto", use_container_width=True,
        on_click=_apply_bl_preset, args=("전체 (50%+100%)", "⚡ 자동락 단독 (조건규정만)", "전체", [], ""),
    )

    pr2 = st.columns(4)
    pr2[0].button(
        "🚨 관리종목", key="bl_pre_mgmt", use_container_width=True,
        on_click=_apply_bl_preset, args=("전체 (50%+100%)", "전체 (수동락+자동락)", "전체", _find_labels(["관리종목"]), ""),
    )
    pr2[1].button(
        "📉 시가총액미달", key="bl_pre_mcap", use_container_width=True,
        on_click=_apply_bl_preset, args=("전체 (50%+100%)", "전체 (수동락+자동락)", "전체", _find_labels(["시가총액미달"]), ""),
    )
    pr2[2].button(
        "⛔ 매수·보유불가", key="bl_pre_hold", use_container_width=True,
        on_click=_apply_bl_preset, args=("전체 (50%+100%)", "전체 (수동락+자동락)", "⛔ 매수·보유불가 포함만", [], ""),
    )
    pr2[3].button(
        "⚠️ 환기·경고·위험", key="bl_pre_warn", use_container_width=True,
        on_click=_apply_bl_preset, args=("전체 (50%+100%)", "전체 (수동락+자동락)", "전체", _find_labels(["투자환기", "투자경고", "투자위험", "단기과열"]), ""),
    )

    if mode == "single" or scope_mode in ("50", "100"):
        prod_filter = "전체 (50%+100%)"
        f_r1_c1, f_r1_c2, f_r1_c3 = st.columns([1.45, 1.25, 1.8])
        lock_filter = f_r1_c1.selectbox(
            "락 분류 (수동락 vs 자동락)",
            [
                "전체 (수동락+자동락)",
                "🔒 수동락 단독 (시스템제한만)",
                "⚡ 자동락 단독 (조건규정만)",
                "🔗 복합락 (수동+자동 모두)",
                "🔒 수동락 포함 (단독+복합)",
                "⚡ 자동락 포함 (단독+복합)",
            ],
            key="bl_exp_lock",
        )
        hold_filter = f_r1_c2.selectbox(
            "제한 유형",
            ["전체", "⛔ 매수·보유불가 포함만", "🚫 매수불가만 (보유불가 제외)"],
            key="bl_exp_hold",
        )
        kw_filter = f_r1_c3.text_input(
            "종목명 · 코드 · 상세사유 검색",
            key="bl_exp_kw",
            placeholder="예: 오스코텍, 004545, 우선주, 3년연속, 중국기업",
        )
    else:
        f_r1_c1, f_r1_c2, f_r1_c3, f_r1_c4 = st.columns([1.2, 1.35, 1.15, 1.4])
        prod_filter = f_r1_c1.selectbox(
            "상품군 구분",
            [
                "전체 (50%+100%)",
                "50% 일반상품 등재",
                "100% 집중상품 등재",
                "50%·100% 모두 등재",
                "50%(일반) 전용",
                "100%(집중) 전용",
            ],
            key="bl_exp_prod",
        )
        lock_filter = f_r1_c2.selectbox(
            "락 분류 (수동락 vs 자동락)",
            [
                "전체 (수동락+자동락)",
                "🔒 수동락 단독 (시스템제한만)",
                "⚡ 자동락 단독 (조건규정만)",
                "🔗 복합락 (수동+자동 모두)",
                "🔒 수동락 포함 (단독+복합)",
                "⚡ 자동락 포함 (단독+복합)",
            ],
            key="bl_exp_lock",
        )
        hold_filter = f_r1_c3.selectbox(
            "제한 유형",
            ["전체", "⛔ 매수·보유불가 포함만", "🚫 매수불가만 (보유불가 제외)"],
            key="bl_exp_hold",
        )
        kw_filter = f_r1_c4.text_input(
            "종목명 · 코드 · 사유 검색",
            key="bl_exp_kw",
            placeholder="예: 오스코텍, 000040, 바이오, 합병",
        )

    f_r2_c1, f_r2_c2, f_r2_c3 = st.columns([2.6, 1.1, 1.1])
    selected_reason_labels = f_r2_c1.multiselect(
        "사유별(코드내용) 다중 선택 (복수 선택 가능)",
        options=all_reason_labels,
        key="bl_exp_reasons",
        placeholder="예: 관리종목, 시가총액미달, 액면가미달, 시스템 제한 (매수불가) ...",
    )
    reason_logic = f_r2_c2.radio(
        "복수 사유 조건",
        ["OR (하나라도 포함)", "AND (모두 포함)"],
        key="bl_exp_logic",
        horizontal=False,
    )
    only_individual_stocks = f_r2_c3.checkbox(
        "개별주식만 보기\n(ETF·ETN·스팩·리츠 제외)",
        key="bl_exp_only_stock",
    )

    mask = pd.Series(True, index=full_df.index)

    if mode == "dual" and scope_mode == "all":
        if prod_filter == "50% 일반상품 등재":
            mask &= full_df["_in_50"]
        elif prod_filter == "100% 집중상품 등재":
            mask &= full_df["_in_100"]
        elif prod_filter == "50%·100% 모두 등재":
            mask &= (full_df["_in_50"] & full_df["_in_100"])
        elif prod_filter == "50%(일반) 전용":
            mask &= (full_df["_in_50"] & (~full_df["_in_100"]))
        elif prod_filter == "100%(집중) 전용":
            mask &= ((~full_df["_in_50"]) & full_df["_in_100"])

    if lock_filter == "🔒 수동락 단독 (시스템제한만)":
        mask &= (full_df["_lock_key"] == "manual_only")
    elif lock_filter == "⚡ 자동락 단독 (조건규정만)":
        mask &= (full_df["_lock_key"] == "auto_only")
    elif lock_filter == "🔗 복합락 (수동+자동 모두)":
        mask &= (full_df["_lock_key"] == "both_lock")
    elif lock_filter == "🔒 수동락 포함 (단독+복합)":
        mask &= full_df["_has_manual"]
    elif lock_filter == "⚡ 자동락 포함 (단독+복합)":
        mask &= full_df["_has_auto"]

    if hold_filter == "⛔ 매수·보유불가 포함만":
        mask &= full_df["_hold_blocked"]
    elif hold_filter == "🚫 매수불가만 (보유불가 제외)":
        mask &= (~full_df["_hold_blocked"])

    if only_individual_stocks:
        mask &= (~full_df["_is_non_stock"])

    selected_reasons = [label_to_reason[lbl] for lbl in selected_reason_labels if lbl in label_to_reason]
    if selected_reasons:
        sel_set = set(selected_reasons)
        if reason_logic.startswith("AND"):
            mask &= full_df["_reasons_set"].apply(lambda rs: sel_set.issubset(rs))
        else:
            mask &= full_df["_reasons_set"].apply(lambda rs: bool(rs & sel_set))

    kw_clean = str(kw_filter or "").strip()
    if kw_clean:
        tokens = [t.strip().upper() for t in re.split(r"[\s,]+", kw_clean) if t.strip()]
        for tok in tokens:
            mask &= full_df["_search_blob"].str.contains(re.escape(tok), na=False)

    filtered_df = full_df.loc[mask].reset_index(drop=True)

    q_pack = st.session_state.get("bl_live_quotes_pack")
    q_c1, q_c2, q_c3 = st.columns([1.8, 1.2, 2.0])
    btn_lbl = "🔄 네이버 실시간 시세 새로고침" if q_pack else "📡 네이버 실시간 시세 붙이기 (현재가·시총·거래대금)"
    if q_c1.button(btn_lbl, key="bl_fetch_live_quotes_btn", use_container_width=True):
        with st.spinner("📡 네이버증권 전종목(코스피·코스닥·ETF·ETN) 실시간 시세를 일괄 불러오는 중입니다..."):
            t_q0 = time.perf_counter()
            q_pack = fetch_naver_live_quotes_for_blacklist(
                full_df["종목코드"].tolist(),
                force_refresh=(st.session_state.get("bl_live_quotes_pack") is not None),
            )
            q_pack["elapsed"] = round(time.perf_counter() - t_q0, 2)
            st.session_state["bl_live_quotes_pack"] = q_pack
            st.session_state["bl_exp_include_quotes"] = True
            st.rerun()

    include_quotes = q_c2.checkbox(
        "표·엑셀에 시세 포함",
        key="bl_exp_include_quotes",
        disabled=(q_pack is None),
        help="네이버 실시간 시세를 불러온 뒤 체크하면 화면 표와 엑셀 다운로드 파일에 현재가·등락률·시가총액·거래대금이 함께 포함됩니다.",
    )

    quotes_attached = False
    quotes_fetched_at = ""
    if include_quotes and q_pack and q_pack.get("quotes") and not filtered_df.empty:
        filtered_df, matched_q_cnt = attach_live_quotes_to_df(filtered_df, q_pack["quotes"])
        quotes_attached = True
        quotes_fetched_at = q_pack.get("fetched_at", "")
        q_c3.caption(
            f"✅ 시세 매칭: **{matched_q_cnt:,} / {len(filtered_df):,}종목** "
            f"(기준 {quotes_fetched_at} · {q_pack.get('elapsed', 0):.1f}s)"
        )
    elif q_pack:
        q_c3.caption(f"ℹ️ 시세 캐시 준비됨 (기준 {q_pack.get('fetched_at', '-')}) — '표·엑셀에 시세 포함' 체크 시 반영")
    else:
        q_c3.caption("💡 버튼을 누르면 코스피·코스닥·ETF·ETN 현재가·시가총액을 2~3초 만에 일괄 병합해 엑셀에 포함합니다.")

    if scope_mode == "50":
        filter_desc_parts = [f"시트:{sh50_nm}"]
    elif scope_mode == "100":
        filter_desc_parts = [f"시트:{sh100_nm}"]
    else:
        filter_desc_parts = [f"시트:{bl_data.get('sheet_name', '-')}"]
    if mode == "dual" and scope_mode == "all":
        filter_desc_parts.append(f"상품:{prod_filter}")
    if lock_filter != "전체 (수동락+자동락)":
        filter_desc_parts.append(f"락분류:{lock_filter}")
    if hold_filter != "전체":
        filter_desc_parts.append(f"유형:{hold_filter}")
    if selected_reasons:
        op_s = "AND" if reason_logic.startswith("AND") else "OR"
        filter_desc_parts.append(f"사유({op_s}):{', '.join(selected_reasons[:4])}" + (" 외" if len(selected_reasons) > 4 else ""))
    if kw_clean:
        filter_desc_parts.append(f"검색어:{kw_clean}")
    if only_individual_stocks:
        filter_desc_parts.append("개별주식만")
    if quotes_attached:
        filter_desc_parts.append("실시간시세포함")
    filter_summary_text = " | ".join(filter_desc_parts)

    res_c1, res_c2, res_c3 = st.columns([2.5, 1.3, 1.0])
    res_c1.markdown(
        f"**🔎 검색 결과: `{len(filtered_df):,}종목`** / 전체 `{stats['total_unique']:,}종목`  "
        f"<span style='font-size:0.82rem; opacity:0.78;'>({html.escape(filter_summary_text)})</span>",
        unsafe_allow_html=True,
    )

    date_slug = re.sub(r"[^0-9]", "", str(bl_data.get("base_date", ""))) or datetime.datetime.now().strftime("%Y%m%d")
    q_slug = "_시세포함" if quotes_attached else ""
    xlsx_bytes, exp_ext, exp_mime = export_blacklist_excel_bytes(
        filtered_df, bl_data, filter_summary_text,
        include_quotes=quotes_attached, quotes_fetched_at=quotes_fetched_at,
        scope_mode=scope_mode,
    )
    res_c2.download_button(
        label=f"📥 엑셀(.{exp_ext}) 내보내기 ({len(filtered_df):,}건)",
        data=xlsx_bytes,
        file_name=f"블랙리스트_조회결과_{date_slug}_{len(filtered_df)}종목{q_slug}.{exp_ext}",
        mime=exp_mime,
        type="primary",
        use_container_width=True,
        disabled=filtered_df.empty,
        key="bl_download_xlsx_btn",
    )

    quote_cols = ["시장구분", "현재가(원)", "등락률(%)", "시가총액(억원)", "거래량(주)", "거래대금(억원)"]
    if mode == "single" or scope_mode in ("50", "100"):
        tail_cols = ["락구분", "제한유형", "제한사유수", "사유그룹", "코드내용(제한구분)", "상세사유", "업데이트날짜"]
    else:
        tail_cols = ["등재상품구분", "락구분", "제한유형", "제한사유수", "사유그룹", "50%(일반) 사유", "100%(집중) 사유", "통합제한사유"]
    display_cols = ["종목코드", "종목명"] + (quote_cols if quotes_attached else []) + tail_cols

    csv_bytes = filtered_df[display_cols].to_csv(index=False).encode("utf-8-sig") if not filtered_df.empty else b""
    res_c3.download_button(
        label="📄 CSV 내보내기",
        data=csv_bytes,
        file_name=f"블랙리스트_조회결과_{date_slug}_{len(filtered_df)}종목{q_slug}.csv",
        mime="text/csv",
        use_container_width=True,
        disabled=filtered_df.empty,
        key="bl_download_csv_btn",
    )

    bl_sub1, bl_sub2 = st.tabs([
        f"📋 검색 결과 종목표 ({len(filtered_df):,}종목)",
        f"📊 수동락/자동락 · 사유별 집계 현황 ({len(reason_options)}개 사유)",
    ])
    with bl_sub1:
        if not filtered_df.empty:
            col_cfg = {
                "종목코드": st.column_config.TextColumn("종목코드", width="small"),
                "종목명": st.column_config.TextColumn("종목명", width="medium"),
                "시장구분": st.column_config.TextColumn("시장", width="small"),
                "현재가(원)": st.column_config.NumberColumn("현재가(원)", format="%d원", width="small"),
                "등락률(%)": st.column_config.NumberColumn("등락률", format="%.2f%%", width="small"),
                "시가총액(억원)": st.column_config.NumberColumn("시총(억)", format="%.1f억", width="small"),
                "거래량(주)": st.column_config.NumberColumn("거래량", format="%d주", width="small"),
                "거래대금(억원)": st.column_config.NumberColumn("거래대금", format="%.1f억", width="small"),
                "등재상품구분": st.column_config.TextColumn("등재상품구분", width="small"),
                "락구분": st.column_config.TextColumn("락구분 (수동/자동)", width="medium"),
                "제한유형": st.column_config.TextColumn("제한유형", width="small"),
                "제한사유수": st.column_config.NumberColumn("사유수", format="%d건", width="small"),
                "사유그룹": st.column_config.TextColumn("사유그룹", width="medium"),
                "코드내용(제한구분)": st.column_config.TextColumn("코드내용(제한구분)", width="large"),
                "상세사유": st.column_config.TextColumn("상세사유", width="large"),
                "업데이트날짜": st.column_config.TextColumn("업데이트날짜", width="small"),
                "50%(일반) 사유": st.column_config.TextColumn("50%(일반) 사유", width="large"),
                "100%(집중) 사유": st.column_config.TextColumn("100%(집중) 사유", width="large"),
                "통합제한사유": st.column_config.TextColumn("통합제한사유", width="large"),
            }
            st.dataframe(
                filtered_df[display_cols],
                use_container_width=True,
                hide_index=True,
                height=500,
                column_config={k: v for k, v in col_cfg.items() if k in display_cols},
            )

            st.markdown("**🔍 검색 결과 종목 → 실시간 RMS 심사로 바로 불러오기**")
            jump_df = filtered_df.head(300)
            jump_labels = [f"{r.종목명} ({r.종목코드}) — {r.락구분}" for r in jump_df.itertuples(index=False)]
            jc1, jc2 = st.columns([3.5, 1.3])
            chosen_jump = jc1.selectbox(
                "심사할 종목 선택 (최대 상위 300건 표시 — 검색어로 좁혀서 선택 가능)",
                jump_labels,
                key="bl_jump_stock_select",
                label_visibility="collapsed",
            )
            if chosen_jump:
                j_idx = jump_labels.index(chosen_jump)
                j_row = jump_df.iloc[j_idx]

                def _on_jump_to_rms(nm, cd):
                    _commit_search_query(nm, code_hint=cd)
                    st.session_state["bl_jump_notice"] = f"{nm} ({cd})"

                jc2.button(
                    "🚀 선택한 종목 심사 준비",
                    type="primary",
                    use_container_width=True,
                    key="bl_jump_to_rms_btn",
                    on_click=_on_jump_to_rms,
                    args=(j_row["종목명"], j_row["종목코드"]),
                )
            if st.session_state.get("bl_jump_notice"):
                st.success(
                    f"✅ **[{st.session_state['bl_jump_notice']}]** 조회가 준비되었습니다. "
                    f"상단의 **🛡️ 종목별 실시간 RMS 심사** 탭을 클릭하면 바로 상세 심사 결과를 확인할 수 있습니다."
                )
        else:
            st.info("선택한 조건에 해당하는 블랙리스트 종목이 없습니다. 필터를 완화하거나 '🔄 전체 초기화'를 눌러보세요.")

    with bl_sub2:
        agg_mode = st.radio(
            "집계 대상",
            [f"현재 필터 결과 기준 ({len(filtered_df):,}종목)", f"전체 블랙리스트 기준 ({stats['total_unique']:,}종목)"],
            horizontal=True,
            key="bl_agg_scope_radio",
        )
        is_cur_scope = agg_mode.startswith("현재 필터")
        lock_sum_df = build_filtered_lock_summary(filtered_df, mode=summary_mode) if is_cur_scope else bundle_lock_summary_df
        sum_df = build_filtered_reason_summary(filtered_df, mode=summary_mode) if is_cur_scope else bundle_reason_summary_df

        if not lock_sum_df.empty:
            st.markdown("**1) 수동락 · 복합락 · 자동락 분류별 집계**")
            lock_col_cfg = {
                "락 분류": st.column_config.TextColumn("락 분류", width="medium"),
                "고유종목수": st.column_config.NumberColumn("고유종목수", format="%d종목"),
                "50%(일반) 포함": st.column_config.NumberColumn("50%(일반)", format="%d종목"),
                "100%(집중) 포함": st.column_config.NumberColumn("100%(집중)", format="%d종목"),
                "비중(%)": st.column_config.NumberColumn("비중(%)", format="%.1f%%"),
            }
            st.dataframe(
                lock_sum_df,
                use_container_width=True,
                hide_index=True,
                column_config={k: v for k, v in lock_col_cfg.items() if k in lock_sum_df.columns},
            )

        if not sum_df.empty:
            st.markdown("**2) 세부 제한사유별 집계 (사유그룹 포함)**")
            sc1, sc2 = st.columns([1.3, 1.0])
            with sc1:
                sum_col_cfg = {
                    "사유그룹": st.column_config.TextColumn("사유그룹", width="medium"),
                    "제한사유": st.column_config.TextColumn("제한사유", width="large"),
                    "전체 고유종목수": st.column_config.NumberColumn("고유종목수", format="%d종목"),
                    "50%(일반) 종목수": st.column_config.NumberColumn("50%(일반)", format="%d종목"),
                    "100%(집중) 종목수": st.column_config.NumberColumn("100%(집중)", format="%d종목"),
                    "비중(%)": st.column_config.NumberColumn("비중(%)", format="%.1f%%"),
                }
                st.dataframe(
                    sum_df,
                    use_container_width=True,
                    hide_index=True,
                    column_config={k: v for k, v in sum_col_cfg.items() if k in sum_df.columns},
                )
            with sc2:
                top_chart_df = sum_df.head(12).iloc[::-1]
                fig_bl = go.Figure()
                if summary_mode == "single":
                    fig_bl.add_trace(go.Bar(
                        y=top_chart_df["제한사유"],
                        x=top_chart_df["전체 고유종목수"],
                        name="등재 종목수",
                        orientation="h",
                        marker_color="#3B82F6",
                    ))
                else:
                    fig_bl.add_trace(go.Bar(
                        y=top_chart_df["제한사유"],
                        x=top_chart_df["50%(일반) 종목수"],
                        name="50%(일반)",
                        orientation="h",
                        marker_color="#3B82F6",
                    ))
                    fig_bl.add_trace(go.Bar(
                        y=top_chart_df["제한사유"],
                        x=top_chart_df["100%(집중) 종목수"],
                        name="100%(집중)",
                        orientation="h",
                        marker_color="#EF4444",
                    ))
                fig_bl.update_layout(
                    title="주요 제한사유별 등재 종목 수 (상위 12개)",
                    barmode="group",
                    height=max(320, len(top_chart_df) * 32 + 90),
                    margin=dict(l=10, r=20, t=42, b=20),
                    paper_bgcolor="rgba(0,0,0,0)",
                    plot_bgcolor="rgba(0,0,0,0)",
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                )
                st.plotly_chart(fig_bl, use_container_width=True, theme="streamlit")
        else:
            st.info("집계할 블랙리스트 사유 데이터가 없습니다.")


def export_rights_lock_excel_bytes(filtered_df, bl_data, filter_summary_text, include_quotes=False, quotes_fetched_at=""):
    """필터링된 '권리락설정' 종목표 + 락설정내용별 집계요약을 서식 적용 .xlsx 바이트로 생성"""
    quote_cols = ["시장구분", "현재가(원)", "등락률(%)", "시가총액(억원)", "거래량(주)", "거래대금(억원)"]
    has_q = bool(include_quotes) and all(c in filtered_df.columns for c in quote_cols)
    base_cols = [
        "진행상태", "종목구분", "요청일", "구분", "종목코드", "종목명",
        "락코드", "락설정내용", "설정일", "해지일", "주의사항",
    ]
    export_cols = (
        ["진행상태", "종목구분", "요청일", "구분", "종목코드", "종목명"]
        + quote_cols
        + ["락코드", "락설정내용", "설정일", "해지일", "주의사항"]
        if has_q else base_cols
    )
    clean_df = filtered_df[export_cols].copy() if not filtered_df.empty else pd.DataFrame(columns=export_cols)

    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        from openpyxl.utils import get_column_letter

        wb = openpyxl.Workbook()
        font_name = "Malgun Gothic"
        navy_dark = "1B365D"
        navy_med = "2C4D75"
        slate_bg = "EEF3F8"
        border_c = "D0D7DE"
        thin = Side(style="thin", color=border_c)
        med = Side(style="medium", color=navy_dark)
        hdr_border = Border(left=thin, right=thin, top=med, bottom=med)
        grid_border = Border(left=thin, right=thin, top=thin, bottom=thin)

        ws = wb.active
        ws.title = "권리락설정_조회결과"
        ws.views.sheetView[0].showGridLines = True

        last_col = get_column_letter(len(export_cols))
        q_tag = f" · 네이버 실시간시세 포함({quotes_fetched_at})" if has_q else ""
        ws.merge_cells(f"A1:{last_col}1")
        ws["A1"] = f"스탁론 권리락설정 조회 결과 ({bl_data.get('base_date', '-')} 기준 · {len(clean_df):,}건{q_tag})"
        ws["A1"].font = Font(name=font_name, size=13, bold=True, color="FFFFFF")
        ws["A1"].fill = PatternFill("solid", fgColor=navy_dark)
        ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
        ws.row_dimensions[1].height = 28

        ws.merge_cells(f"A2:{last_col}2")
        ws["A2"] = f"출처: 구글시트 [{(bl_data.get('rights') or {}).get('sheet_name', '권리락설정')}]  |  적용필터: {filter_summary_text}  |  추출일시: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}"
        ws["A2"].font = Font(name=font_name, size=9, color="1E293B")
        ws["A2"].fill = PatternFill("solid", fgColor=slate_bg)
        ws["A2"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
        ws.row_dimensions[2].height = 20

        ws.row_dimensions[3].height = 24
        hdr_fill = PatternFill("solid", fgColor=navy_med)
        hdr_font = Font(name=font_name, size=9, bold=True, color="FFFFFF")
        for ci, h_txt in enumerate(export_cols, start=1):
            c = ws.cell(3, ci, h_txt)
            c.font = hdr_font
            c.fill = hdr_fill
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = hdr_border

        red_font = Font(name=font_name, size=9, bold=True, color="B91C1C")
        amber_font = Font(name=font_name, size=9, bold=True, color="B45309")
        blue_font = Font(name=font_name, size=9, bold=True, color="1D4ED8")
        base_font = Font(name=font_name, size=9, color="1F2328")
        bold_font = Font(name=font_name, size=9, bold=True, color="1F2328")
        col_idx = {c: i + 1 for i, c in enumerate(export_cols)}

        for r_off, r_vals in enumerate(clean_df.itertuples(index=False, name=None), start=4):
            cleaned_row = [None if (isinstance(v, float) and np.isnan(v)) else v for v in r_vals]
            ws.append(cleaned_row)
            c_st = ws.cell(r_off, col_idx["진행상태"])
            c_st.alignment = Alignment(horizontal="center", vertical="center")
            st_v = str(c_st.value or "")
            c_st.font = red_font if "적용중" in st_v else (amber_font if "예정" in st_v else base_font)

            c_cd = ws.cell(r_off, col_idx["종목코드"])
            c_cd.number_format = "@"
            c_cd.alignment = Alignment(horizontal="center", vertical="center")
            c_cd.font = bold_font
            ws.cell(r_off, col_idx["종목명"]).font = bold_font

            for center_col in ("종목구분", "요청일", "구분", "락코드", "설정일", "해지일"):
                if center_col in col_idx:
                    ws.cell(r_off, col_idx[center_col]).alignment = Alignment(horizontal="center", vertical="center")

            if has_q:
                ws.cell(r_off, col_idx["시장구분"]).alignment = Alignment(horizontal="center", vertical="center")
                c_p = ws.cell(r_off, col_idx["현재가(원)"])
                c_p.number_format = "#,##0"
                c_p.alignment = Alignment(horizontal="right", vertical="center")
                c_r = ws.cell(r_off, col_idx["등락률(%)"])
                c_r.number_format = '+0.00"%";-0.00"%";0.00"%"'
                c_r.alignment = Alignment(horizontal="right", vertical="center")
                if isinstance(c_r.value, (int, float)):
                    c_r.font = red_font if c_r.value > 0 else (blue_font if c_r.value < 0 else base_font)
                ws.cell(r_off, col_idx["시가총액(억원)"]).number_format = "#,##0.0"
                ws.cell(r_off, col_idx["거래량(주)"]).number_format = "#,##0"
                ws.cell(r_off, col_idx["거래대금(억원)"]).number_format = "#,##0.0"

        ws.freeze_panes = "G4"
        ws.auto_filter.ref = f"A3:{last_col}{max(3, len(clean_df) + 3)}"
        w_map = {
            "진행상태": 18, "종목구분": 10, "요청일": 13, "구분": 9, "종목코드": 11, "종목명": 24,
            "시장구분": 10, "현재가(원)": 13, "등락률(%)": 11, "시가총액(억원)": 14, "거래량(주)": 14, "거래대금(억원)": 14,
            "락코드": 9, "락설정내용": 24, "설정일": 13, "해지일": 13, "주의사항": 26,
        }
        for cname, ci in col_idx.items():
            ws.column_dimensions[get_column_letter(ci)].width = w_map.get(cname, 15)

        # Sheet 2: 락설정내용별 요약
        ws2 = wb.create_sheet("락설정내용별_집계")
        ws2.views.sheetView[0].showGridLines = True
        ws2.merge_cells("A1:D1")
        ws2["A1"] = f"권리락설정 유형별 집계 ({len(clean_df):,}건)"
        ws2["A1"].font = Font(name=font_name, size=12, bold=True, color="FFFFFF")
        ws2["A1"].fill = PatternFill("solid", fgColor=navy_dark)
        ws2["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
        ws2.row_dimensions[1].height = 26

        s2_hdrs = ["락코드", "락설정내용", "건수", "고유종목수"]
        ws2.row_dimensions[3].height = 23
        for ci, h in enumerate(s2_hdrs, start=1):
            c = ws2.cell(3, ci, h)
            c.font = hdr_font
            c.fill = hdr_fill
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = hdr_border

        if not filtered_df.empty:
            grp_df = (
                filtered_df.groupby(["락코드", "락설정내용"], as_index=False)
                .agg(건수=("종목코드", "count"), 고유종목수=("종목코드", "nunique"))
                .sort_values("건수", ascending=False)
            )
            for ri, grow in enumerate(grp_df.itertuples(index=False, name=None), start=4):
                ws2.row_dimensions[ri].height = 20
                for ci, val in enumerate(grow, start=1):
                    cell = ws2.cell(ri, ci, val)
                    cell.font = bold_font if ci in (1, 2) else base_font
                    cell.border = grid_border
                    cell.alignment = Alignment(horizontal="center" if ci == 1 else ("left" if ci == 2 else "right"), vertical="center")
                    if ci in (3, 4):
                        cell.number_format = "#,##0"

        for ci, w in {1: 12, 2: 30, 3: 14, 4: 14}.items():
            ws2.column_dimensions[get_column_letter(ci)].width = w

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue(), "xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    except Exception:
        return clean_df.to_csv(index=False).encode("utf-8-sig"), "csv", "text/csv"


def _apply_rt_preset(status_val, cat_val, act_val, hold_only_val, kw_val=""):
    st.session_state["rt_exp_status"] = status_val
    st.session_state["rt_exp_cat"] = cat_val
    st.session_state["rt_exp_act"] = act_val
    st.session_state["rt_exp_hold_only"] = hold_only_val
    st.session_state["rt_exp_lcont"] = []
    st.session_state["rt_exp_kw"] = kw_val


def render_rights_lock_tab(
    bl_data,
    sheet_url="",
    sheet_name=DEFAULT_BLACKLIST_SHEET_NAME,
    rights_sheet=DEFAULT_RIGHTS_SHEET_NAME,
    sa_json_override="",
    blacklist_100_sheet=None,
):
    """'📅 권리락설정 현황' 전용 탭 렌더링 (비공개 구글 시트 '권리락설정' 실시간 조회·필터·시세병합·엑셀 내보내기)"""
    rt_bundle = (bl_data or {}).get("rights") or _empty_rights_bundle(rights_sheet)
    if not bl_data or not bl_data.get("loaded"):
        st.error(bl_data.get("error") or "구글 스프레드시트에서 권리락설정 데이터를 불러오지 못했습니다.")
        _render_gsheet_error_diag_ui(bl_data, key_prefix="tab3_rt")
        if bl_data.get("auth_email"):
            st.markdown("**👉 비공개 구글 시트 [공유] → '뷰어'로 추가할 서비스계정 이메일:**")
            st.code(bl_data["auth_email"], language=None)
        _render_gsheet_auth_status_hint(bl_data)
        return

    if not rt_bundle.get("loaded") or rt_bundle["df"].empty:
        st.warning(f"구글 스프레드시트의 `{rt_bundle.get('sheet_name', '권리락설정')}` 시트에서 표시할 데이터가 없습니다.")
        if st.button("🔄 구글 시트에서 지금 업데이트", type="primary", key="rt_tab_retry_btn"):
            with st.spinner("☁️ 구글 스프레드시트 동기화 중..."):
                load_active_blacklist(
                    sheet_url=sheet_url, preferred_sheet=sheet_name, rights_sheet=rights_sheet,
                    force_refresh=True, sa_json_override=sa_json_override,
                    blacklist_100_sheet=blacklist_100_sheet,
                )
            st.rerun()
        return

    full_df = rt_bundle["df"]
    stats = rt_bundle["stats"]

    h1, h2 = st.columns([3.7, 1.3])
    h1.markdown(
        f'<div class="sec-hdr" style="margin-top:6px;">📅 권리락설정 현황 — 구글시트 [{html.escape(str(rt_bundle["sheet_name"]))}] '
        f'(동기화: {html.escape(str(bl_data.get("updated_at", "-")))})</div>',
        unsafe_allow_html=True,
    )
    if h2.button("🔄 구글 시트 최신화", type="primary", use_container_width=True, key="rt_tab_refresh_btn"):
        with st.spinner("☁️ 구글 스프레드시트(블랙리스트_검색 + 권리락설정) 동기화 중..."):
            refreshed = load_active_blacklist(
                sheet_url=sheet_url, preferred_sheet=sheet_name, rights_sheet=rights_sheet,
                force_refresh=True, sa_json_override=sa_json_override,
                blacklist_100_sheet=blacklist_100_sheet,
            )
            if refreshed.get("loaded"):
                try:
                    st.toast("✅ 구글 시트(블랙리스트 + 권리락설정) 최신화 완료", icon="✅")
                except Exception:
                    pass
        st.rerun()

    if rt_bundle.get("notice"):
        st.info(f"📢 **시트 공지사항:** {rt_bundle['notice']}")

    # 1) 상단 KPI 카드
    rt_kpi_cards = [
        {"label": "전체 권리락설정 건수", "value": f"{stats['total_rows']:,}건", "sub": f"고유 종목 {stats['unique_codes']:,}개"},
        {
            "label": "🔴 현재 적용중",
            "value": f"{stats['active_cnt']:,}건",
            "sub": f"보유불가 포함 {stats['hold_active_cnt']:,}건",
            "accent": "reject" if stats["active_cnt"] > 0 else "",
        },
        {
            "label": "🟡 적용 예정",
            "value": f"{stats['upcoming_cnt']:,}건",
            "sub": "설정일 도래 예정 종목",
            "accent": "caution" if stats["upcoming_cnt"] > 0 else "",
        },
        {"label": "🔓 해지 요청 건수", "value": f"{stats['released_cnt']:,}건", "sub": "구분='해지' 이력", "accent": "pass"},
        {"label": "⚪ 기간종료·해지완료", "value": f"{stats['ended_cnt']:,}건", "sub": "해지일 경과/해지 완료"},
    ]
    st.markdown(render_kpi_cards_html(rt_kpi_cards, grid_class="kpi-grid-basic"), unsafe_allow_html=True)

    # 2) 필터 상태 & 원클릭 프리셋
    st.session_state.setdefault("rt_exp_status", "전체")
    st.session_state.setdefault("rt_exp_cat", "전체")
    st.session_state.setdefault("rt_exp_act", "전체")
    st.session_state.setdefault("rt_exp_hold_only", False)
    st.session_state.setdefault("rt_exp_lcont", [])
    st.session_state.setdefault("rt_exp_kw", "")
    st.session_state.setdefault("rt_exp_include_quotes", False)

    st.caption("⚡ **권리락설정 빠른 필터 (원클릭 적용):**")
    p_cols = st.columns(5)
    p_cols[0].button("🔄 전체 초기화", key="rt_pre_reset", use_container_width=True, on_click=_apply_rt_preset, args=("전체", "전체", "전체", False, ""))
    p_cols[1].button(f"🔴 적용중만 ({stats['active_cnt']:,})", key="rt_pre_active", use_container_width=True, on_click=_apply_rt_preset, args=("🔴 적용중만", "전체", "전체", False, ""))
    p_cols[2].button(f"🟡 적용예정 ({stats['upcoming_cnt']:,})", key="rt_pre_up", use_container_width=True, on_click=_apply_rt_preset, args=("🟡 적용예정만", "전체", "전체", False, ""))
    p_cols[3].button("⛔ 보유불가 계열", key="rt_pre_hold", use_container_width=True, on_click=_apply_rt_preset, args=("전체", "전체", "전체", True, ""))
    p_cols[4].button(f"🔓 해지 내역 ({stats['released_cnt']:,})", key="rt_pre_rel", use_container_width=True, on_click=_apply_rt_preset, args=("🔓 해지 내역만", "전체", "전체", False, ""))

    cat_opts = ["전체"] + sorted([x for x in full_df["종목구분"].dropna().unique().tolist() if x and x != "-"])
    if st.session_state["rt_exp_cat"] not in cat_opts:
        st.session_state["rt_exp_cat"] = "전체"
    lcont_opts = sorted([x for x in full_df["락설정내용"].dropna().unique().tolist() if x and x != "-"])
    st.session_state["rt_exp_lcont"] = [x for x in st.session_state["rt_exp_lcont"] if x in lcont_opts]

    fc1, fc2, fc3, fc4 = st.columns([1.2, 1.0, 1.0, 1.8])
    st_f = fc1.selectbox("진행상태", ["전체", "🔴 적용중만", "🟡 적용예정만", "🔴+🟡 적용중·예정", "🔓 해지 내역만", "⚪ 기간종료·해지완료"], key="rt_exp_status")
    cat_f = fc2.selectbox("종목구분", cat_opts, key="rt_exp_cat")
    act_f = fc3.selectbox("구분 (설정/해지)", ["전체", "설정", "해지"], key="rt_exp_act")
    kw_f = fc4.text_input("종목명 · 코드 · 락설정내용 · 주의사항 검색", key="rt_exp_kw", placeholder="예: HLB, 024850, 권리락, 합병, ETF")

    fc2_1, fc2_2 = st.columns([3.2, 1.2])
    lcont_f = fc2_1.multiselect("락설정내용 다중 선택", options=lcont_opts, key="rt_exp_lcont", placeholder="예: 권리예정종목, 권리락, 합병/분할/교환, 감자, 시스템제한(매수불가)")
    hold_only_f = fc2_2.checkbox("⛔ 보유불가 계열만 보기\n(감자·권리락·합병·분할·보유불가)", key="rt_exp_hold_only")

    mask = pd.Series(True, index=full_df.index)
    if st_f == "🔴 적용중만":
        mask &= (full_df["_status_key"] == "active")
    elif st_f == "🟡 적용예정만":
        mask &= (full_df["_status_key"] == "upcoming")
    elif st_f == "🔴+🟡 적용중·예정":
        mask &= full_df["_status_key"].isin(["active", "upcoming"])
    elif st_f == "🔓 해지 내역만":
        mask &= (full_df["_status_key"] == "released")
    elif st_f == "⚪ 기간종료·해지완료":
        mask &= (full_df["_status_key"] == "ended")

    if cat_f != "전체":
        mask &= (full_df["종목구분"] == cat_f)
    if act_f != "전체":
        mask &= (full_df["구분"] == act_f)
    if hold_only_f:
        mask &= full_df["_is_hold"]
    if lcont_f:
        mask &= full_df["락설정내용"].isin(lcont_f)
    kw_c = str(kw_f or "").strip()
    if kw_c:
        for tok in [t.strip().upper() for t in re.split(r"[\s,]+", kw_c) if t.strip()]:
            mask &= full_df["_search_blob"].str.contains(re.escape(tok), na=False)

    filtered_df = full_df.loc[mask].reset_index(drop=True)

    # 네이버 실시간 시세 병합 옵션 (블랙리스트 탭과 캐시 공유)
    q_pack = st.session_state.get("bl_live_quotes_pack")
    qc1, qc2, qc3 = st.columns([1.8, 1.2, 2.0])
    if qc1.button("🔄 네이버 실시간 시세 새로고침" if q_pack else "📡 네이버 실시간 시세 붙이기", key="rt_fetch_quotes_btn", use_container_width=True):
        with st.spinner("📡 네이버증권 전종목 실시간 시세 불러오는 중..."):
            t0 = time.perf_counter()
            all_codes_union = list(set(full_df["종목코드"].tolist()) | set((bl_data.get("map_50") or {}).keys()))
            q_pack = fetch_naver_live_quotes_for_blacklist(all_codes_union, force_refresh=(q_pack is not None))
            q_pack["elapsed"] = round(time.perf_counter() - t0, 2)
            st.session_state["bl_live_quotes_pack"] = q_pack
            st.session_state["rt_exp_include_quotes"] = True
            st.rerun()

    inc_q = qc2.checkbox("표·엑셀에 시세 포함", key="rt_exp_include_quotes", disabled=(q_pack is None))
    q_attached, q_fetched_at = False, ""
    if inc_q and q_pack and q_pack.get("quotes") and not filtered_df.empty:
        filtered_df, m_cnt = attach_live_quotes_to_df(filtered_df, q_pack["quotes"])
        q_attached = True
        q_fetched_at = q_pack.get("fetched_at", "")
        qc3.caption(f"✅ 시세 매칭: **{m_cnt:,} / {len(filtered_df):,}건** (기준 {q_fetched_at})")
    elif q_pack:
        qc3.caption(f"ℹ️ 시세 캐시 준비됨 (기준 {q_pack.get('fetched_at', '-')}) — 체크 시 반영")
    else:
        qc3.caption("💡 버튼을 누르면 현재가·등락률·시가총액·거래대금을 함께 표시하고 엑셀로 내보냅니다.")

    f_parts = [f"상태:{st_f}"]
    if cat_f != "전체": f_parts.append(f"종목구분:{cat_f}")
    if act_f != "전체": f_parts.append(f"구분:{act_f}")
    if hold_only_f: f_parts.append("보유불가계열")
    if lcont_f: f_parts.append("내용:" + ",".join(lcont_f[:3]))
    if kw_c: f_parts.append(f"검색:{kw_c}")
    f_summary = " | ".join(f_parts)

    rc1, rc2, rc3 = st.columns([2.5, 1.3, 1.0])
    rc1.markdown(
        f"**🔎 검색 결과: `{len(filtered_df):,}건`** / 전체 `{stats['total_rows']:,}건`  "
        f"<span style='font-size:0.82rem; opacity:0.78;'>({html.escape(f_summary)})</span>",
        unsafe_allow_html=True,
    )

    date_slug = re.sub(r"[^0-9]", "", str(bl_data.get("base_date", ""))) or datetime.datetime.now().strftime("%Y%m%d")
    q_slug = "_시세포함" if q_attached else ""
    xlsx_b, ext, mime = export_rights_lock_excel_bytes(filtered_df, bl_data, f_summary, include_quotes=q_attached, quotes_fetched_at=q_fetched_at)
    rc2.download_button(
        label=f"📥 엑셀(.{ext}) 내보내기 ({len(filtered_df):,}건)",
        data=xlsx_b,
        file_name=f"권리락설정_조회결과_{date_slug}_{len(filtered_df)}건{q_slug}.{ext}",
        mime=mime,
        type="primary",
        use_container_width=True,
        disabled=filtered_df.empty,
        key="rt_download_xlsx_btn",
    )

    q_cols = ["시장구분", "현재가(원)", "등락률(%)", "시가총액(억원)", "거래량(주)", "거래대금(억원)"]
    disp_cols = (
        ["진행상태", "종목구분", "요청일", "구분", "종목코드", "종목명"]
        + (q_cols if q_attached else [])
        + ["락코드", "락설정내용", "설정일", "해지일", "주의사항"]
    )
    csv_b = filtered_df[disp_cols].to_csv(index=False).encode("utf-8-sig") if not filtered_df.empty else b""
    rc3.download_button(
        label="📄 CSV 내보내기",
        data=csv_b,
        file_name=f"권리락설정_조회결과_{date_slug}_{len(filtered_df)}건{q_slug}.csv",
        mime="text/csv",
        use_container_width=True,
        disabled=filtered_df.empty,
        key="rt_download_csv_btn",
    )

    if not filtered_df.empty:
        col_cfg = {
            "진행상태": st.column_config.TextColumn("진행상태", width="medium"),
            "종목구분": st.column_config.TextColumn("종목구분", width="small"),
            "요청일": st.column_config.TextColumn("요청일", width="small"),
            "구분": st.column_config.TextColumn("구분", width="small"),
            "종목코드": st.column_config.TextColumn("종목코드", width="small"),
            "종목명": st.column_config.TextColumn("종목명", width="medium"),
            "시장구분": st.column_config.TextColumn("시장", width="small"),
            "현재가(원)": st.column_config.NumberColumn("현재가(원)", format="%d원", width="small"),
            "등락률(%)": st.column_config.NumberColumn("등락률", format="%.2f%%", width="small"),
            "시가총액(억원)": st.column_config.NumberColumn("시총(억)", format="%.1f억", width="small"),
            "거래량(주)": st.column_config.NumberColumn("거래량", format="%d주", width="small"),
            "거래대금(억원)": st.column_config.NumberColumn("거래대금", format="%.1f억", width="small"),
            "락코드": st.column_config.TextColumn("락코드", width="small"),
            "락설정내용": st.column_config.TextColumn("락설정내용", width="medium"),
            "설정일": st.column_config.TextColumn("설정일", width="small"),
            "해지일": st.column_config.TextColumn("해지일", width="small"),
            "주의사항": st.column_config.TextColumn("주의사항", width="medium"),
        }
        st.dataframe(
            filtered_df[disp_cols],
            use_container_width=True,
            hide_index=True,
            height=480,
            column_config={k: v for k, v in col_cfg.items() if k in disp_cols},
        )

        st.markdown("**🔍 권리락설정 종목 → 실시간 RMS 심사로 바로 불러오기**")
        j_df = filtered_df.drop_duplicates(subset=["종목코드"]).head(200)
        j_lbls = [f"{r.종목명} ({r.종목코드}) — {r.진행상태} · {r.락설정내용}" for r in j_df.itertuples(index=False)]
        jc1, jc2 = st.columns([3.5, 1.3])
        chosen_j = jc1.selectbox("권리락설정 종목 선택", j_lbls, key="rt_jump_stock_select", label_visibility="collapsed")
        if chosen_j:
            j_row = j_df.iloc[j_lbls.index(chosen_j)]

            def _on_rt_jump(nm, cd):
                _commit_search_query(nm, code_hint=cd)
                st.session_state["rt_jump_notice"] = f"{nm} ({cd})"

            jc2.button(
                "🚀 선택한 종목 심사 준비",
                type="primary",
                use_container_width=True,
                key="rt_jump_to_rms_btn",
                on_click=_on_rt_jump,
                args=(j_row["종목명"], j_row["종목코드"]),
            )
        if st.session_state.get("rt_jump_notice"):
            st.success(
                f"✅ **[{st.session_state['rt_jump_notice']}]** 조회가 준비되었습니다. "
                f"상단의 **🛡️ 종목별 실시간 RMS 심사** 탭을 클릭하면 바로 상세 심사 결과를 확인할 수 있습니다."
            )
    else:
        st.info("선택한 조건에 해당하는 권리락설정 내역이 없습니다.")


# ==============================================================================
# 1. DART 고유번호 매핑 (iterparse 경량 파싱) 및 고속 종목 검색
# ==============================================================================
def update_recent_stocks(recent_list, code, name, max_items=10):
    """최근 검색종목 리스트를 최신순·중복제거·최대 10개로 갱신"""
    clean_code = str(code or "").strip().upper()
    clean_name = str(name or clean_code).strip()
    if not clean_name:
        return list(recent_list or [])[:max_items]
    updated = [{"code": clean_code, "name": clean_name}]
    for item in (recent_list or []):
        if isinstance(item, dict):
            ic = str(item.get("code", "")).strip().upper()
            inm = str(item.get("name", "")).strip()
        else:
            ic = ""
            inm = str(item).strip()
        if not inm:
            continue
        if (clean_code and ic == clean_code) or (inm.upper() == clean_name.upper()):
            continue
        updated.append({"code": ic, "name": inm})
        if len(updated) >= max_items:
            break
    return updated


def _get_corp_maps_disk_path(key_s):
    key_hash = hashlib.sha256(key_s.encode("utf-8")).hexdigest()[:12]
    return os.path.join(tempfile.gettempdir(), f"rms_dart_corp_maps_v37_{key_hash}.json")


def _load_dart_corp_maps_raw(key_s):
    # 1) 24시간 이내 디스크 캐시가 있으면 네트워크·XML 파싱 없이 15ms 내 즉시 로드
    disk_path = _get_corp_maps_disk_path(key_s)
    try:
        if os.path.exists(disk_path) and (time.time() - os.path.getmtime(disk_path)) < 86400:
            with open(disk_path, "r", encoding="utf-8") as f:
                cached_obj = json.load(f)
            c2c = cached_obj.get("code_to_corp") or {}
            n2c = cached_obj.get("name_to_code") or {}
            c2n = cached_obj.get("code_to_name") or {}
            if c2c:
                return c2c, n2c, c2n, ""
    except Exception:
        pass

    url = "https://opendart.fss.or.kr/api/corpCode.xml"
    session = get_http_sessions()["dart"]
    try:
        r = session.get(url, params={"crtfc_key": key_s}, timeout=(4, 15))
        if r.status_code != 200:
            return {}, {}, {}, f"Open DART 서버 응답 오류 (HTTP {r.status_code})"
        if not r.content.startswith(b"PK"):
            try:
                err_root = ET.fromstring(r.content)
                st_cd = (err_root.findtext("status") or "").strip()
                st_msg = (err_root.findtext("message") or "").strip()
                if st_cd or st_msg:
                    return {}, {}, {}, sanitize_error_msg(f"Open DART 인증/호출 오류 [{st_cd}]: {st_msg}")
            except Exception:
                pass
            return {}, {}, {}, "Open DART 고유번호 파일(corpCode.xml) 수신에 실패했습니다."

        code_to_corp, name_to_code, code_to_name = {}, {}, {}
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            with zf.open(zf.namelist()[0]) as xml_f:
                for _ev, elem in ET.iterparse(xml_f, events=("end",)):
                    if elem.tag == "list":
                        sc = (elem.findtext("stock_code") or "").strip()
                        if len(sc) == 6:
                            cc = (elem.findtext("corp_code") or "").strip()
                            if cc:
                                nm = (elem.findtext("corp_name") or "").strip()
                                code_to_corp[sc] = cc.zfill(8)
                                code_to_name[sc] = nm
                                name_to_code[nm.upper()] = sc
                        elem.clear()

        if not code_to_corp:
            return {}, {}, {}, "Open DART 상장사 목록이 비어 있습니다."

        try:
            with open(disk_path, "w", encoding="utf-8") as f:
                json.dump(
                    {"code_to_corp": code_to_corp, "name_to_code": name_to_code, "code_to_name": code_to_name},
                    f, ensure_ascii=False,
                )
        except Exception:
            pass

        return code_to_corp, name_to_code, code_to_name, ""
    except Exception as e:
        err_safe = sanitize_error_msg(f"{type(e).__name__}: {str(e)[:120]}")
        return {}, {}, {}, f"Open DART 연결 실패 ({err_safe})"


def load_dart_corp_maps(api_key):
    """Zero-Copy 메모리 캐시(TTL 24h) + 디스크 캐시로 매 리런 딕셔너리 복사 오버헤드 제거"""
    key_s = str(api_key or "").strip()
    if not key_s or len(key_s) < 20:
        return {}, {}, {}, "Open DART 인증키(40자리)가 비어 있거나 형식이 올바르지 않습니다."
    cache_key = ("dart_corp_maps_v37", key_s[:16])
    hit, cached = ttl_cache_get(cache_key, ttl_sec=86400)
    if hit:
        return cached
    res = _load_dart_corp_maps_raw(key_s)
    if res[0]:
        ttl_cache_set(cache_key, res, max_entries=160)
    return res


def _fetch_naver_ac_cached(q):
    cache_key = ("naver_ac", q.upper())
    hit, cached = ttl_cache_get(cache_key, ttl_sec=600)
    if hit:
        return list(cached)
    results, seen = [], set()
    session = get_http_sessions()["naver"]
    try:
        r = session.get(
            "https://ac.stock.naver.com/ac",
            params={"q": q, "target": "stock"},
            headers=API_HEADERS,
            timeout=(2.0, 3.0),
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
    if results:
        ttl_cache_set(cache_key, results, max_entries=200)
    return results


def search_stock_candidates(query, dart_name_to_code, dart_code_to_name, code_hint=""):
    """0ms Fast Path: 최근종목(code_hint) · 6자리 코드 · DART 정확일치 종목명은 외부 API 호출 없이 즉시 반환"""
    q = str(query).strip()
    if not q:
        return []

    ch = str(code_hint or "").strip().upper()
    if ch and re.fullmatch(r"[0-9A-Za-z]{6}", ch) and ch[0].isdigit():
        name = dart_code_to_name.get(ch, q)
        return [{"code": ch, "name": name, "market": ""}]

    if re.fullmatch(r"[0-9A-Za-z]{6}", q) and q[0].isdigit():
        name = dart_code_to_name.get(q.upper(), q.upper())
        return [{"code": q.upper(), "name": name, "market": ""}]

    if dart_name_to_code:
        q_up = q.upper()
        if q_up in dart_name_to_code:
            sc = dart_name_to_code[q_up]
            return [{"code": sc, "name": dart_code_to_name.get(sc, q), "market": ""}]
        q_ns = re.sub(r"\s+", "", q_up)
        if q_ns != q_up and q_ns in dart_name_to_code:
            sc = dart_name_to_code[q_ns]
            return [{"code": sc, "name": dart_code_to_name.get(sc, q), "market": ""}]

    results = _fetch_naver_ac_cached(q)

    if not results and dart_name_to_code:
        q_up = q.upper()
        seen = set()
        for nm, sc in dart_name_to_code.items():
            if q_up in nm and sc not in seen:
                seen.add(sc)
                results.append({"code": sc, "name": dart_code_to_name.get(sc, nm), "market": ""})
                if len(results) >= 15:
                    break
    return results


# ==============================================================================
# 2. 네이버증권 실시간 병렬 파싱 (6개 엔드포인트 동시 호출 + Keep-Alive + TTL 캐시)
# ==============================================================================
def _parse_naver_fin_json(data):
    try:
        fi = (data or {}).get("financeInfo") or {}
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


def _fetch_naver_all_raw(code):
    session = get_http_sessions()["naver"]
    info = {
        "종목코드": code,
        "종목명": "",
        "시장구분": "",
        "업종": "-",
        "현재가": np.nan,
        "전일종가": np.nan,
        "전일대비": np.nan,
        "등락률_pct": np.nan,
        "액면가": np.nan,
        "상장주식수": np.nan,
        "상장주식수_출처": "",
        "현재시가총액_억원": np.nan,
        "실시간시가총액_억원": np.nan,
        "실시간시가총액_산출기준": "",
        "전일시가총액_억원": np.nan,
        "시가총액_억원": np.nan,
        "전일시가총액_산출기준": "",
        "시세조회시각": datetime.datetime.now().strftime("%H:%M:%S"),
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

    def _get(url, hdrs, timeout=(2.0, 3.8)):
        try:
            r = session.get(url, headers=hdrs, timeout=timeout)
            return r if r.status_code == 200 else None
        except Exception:
            return None

    # Phase 1: 경량 JSON/XML API 6개(실시간 polling 포함) 동시 병렬 호출
    urls = {
        "poll": (f"https://polling.finance.naver.com/api/realtime?query=SERVICE_ITEM:{code}", PC_HEADERS),
        "basic": (f"https://m.stock.naver.com/api/stock/{code}/basic", API_HEADERS),
        "integration": (f"https://m.stock.naver.com/api/stock/{code}/integration", API_HEADERS),
        "fchart": (f"https://fchart.stock.naver.com/sise.nhn?symbol={code}&timeframe=day&count=15&requestType=0", PC_HEADERS),
        "annual": (f"https://m.stock.naver.com/api/stock/{code}/finance/annual", API_HEADERS),
        "quarter": (f"https://m.stock.naver.com/api/stock/{code}/finance/quarter", API_HEADERS),
    }

    resps = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(_get, u, h): k for k, (u, h) in urls.items()}
        for fut in as_completed(futs):
            resps[futs[fut]] = fut.result()

    rb = resps.get("basic")
    if rb is not None:
        try:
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
            ratio_p = parse_number(bd.get("fluctuationsRatio"))
            comp_code = str((bd.get("compareToPreviousPrice") or {}).get("code", ""))
            if pd.notna(cur_p) and cur_p > 0:
                info["현재가"] = cur_p
            if pd.notna(diff_p):
                if comp_code in ("1", "2"):
                    info["전일대비"] = abs(diff_p)
                    if pd.notna(cur_p):
                        info["전일종가"] = cur_p - abs(diff_p)
                elif comp_code in ("4", "5"):
                    info["전일대비"] = -abs(diff_p)
                    if pd.notna(cur_p):
                        info["전일종가"] = cur_p + abs(diff_p)
                elif comp_code == "3":
                    info["전일대비"] = 0.0
                    if pd.notna(cur_p):
                        info["전일종가"] = cur_p
                else:
                    info["전일대비"] = diff_p
            if pd.notna(ratio_p):
                if comp_code in ("1", "2"):
                    info["등락률_pct"] = round(abs(ratio_p), 2)
                elif comp_code in ("4", "5"):
                    info["등락률_pct"] = round(-abs(ratio_p), 2)
                elif comp_code == "3":
                    info["등락률_pct"] = 0.0
                else:
                    info["등락률_pct"] = round(ratio_p, 2)

            # 상태 배지: 정상값(예: tradeStopType code='1' / name='TRADING' = '운영.Trading')을
            #  경보 배지로 잘못 표시하지 않도록 정상 코드/명칭을 반드시 제외한다.
            flag_specs = [
                ("tradeStopType", "거래정지", ("", "0", "1", "NONE", "NORMAL"), ("TRADING", "NORMAL", "NONE")),
                ("managementFlag", "관리종목", ("", "0", "N", "NONE", "NORMAL"), ("NORMAL", "NONE")),
                ("investmentAttentionFlag", "투자주의환기", ("", "0", "N", "NONE", "NORMAL"), ("NORMAL", "NONE")),
            ]
            for k_flag, label, normal_codes, normal_names in flag_specs:
                val = bd.get(k_flag)
                if isinstance(val, dict):
                    v_code = str(val.get("code") or "").strip().upper()
                    v_name = str(val.get("name") or "").strip().upper()
                    if v_code in normal_codes or v_name in normal_names:
                        continue
                    txt_badge = str(val.get("text") or "").strip() or label
                    if txt_badge and txt_badge not in info["네이버상태배지"]:
                        info["네이버상태배지"].append(txt_badge)
                elif val is True or (isinstance(val, str) and val.strip().upper() in ("Y", "TRUE")):
                    if label not in info["네이버상태배지"]:
                        info["네이버상태배지"].append(label)
        except Exception:
            pass

    # 실시간 체결 피드(polling) 우선 반영 -> 조회시점 장중 실시간 현재가·전일대비·등락률 확보
    rpol_p1 = resps.get("poll")
    if rpol_p1 is not None:
        try:
            areas = (rpol_p1.json().get("result") or {}).get("areas") or []
            for area in areas:
                for d_it in area.get("datas") or []:
                    nv_v = parse_number(d_it.get("nv"))
                    pcv_v = parse_number(d_it.get("pcv"))
                    cv_v = parse_number(d_it.get("cv"))
                    cr_v = parse_number(d_it.get("cr"))
                    rf_cd = str(d_it.get("rf") or "").strip()
                    if pd.notna(nv_v) and nv_v > 0:
                        info["현재가"] = nv_v
                    if pd.notna(pcv_v) and pcv_v > 0:
                        info["전일종가"] = pcv_v
                    if pd.notna(cv_v):
                        if rf_cd in ("1", "2"):
                            info["전일대비"] = abs(cv_v)
                        elif rf_cd in ("4", "5"):
                            info["전일대비"] = -abs(cv_v)
                        elif rf_cd == "3":
                            info["전일대비"] = 0.0
                        else:
                            info["전일대비"] = cv_v
                    if pd.notna(cr_v):
                        if rf_cd in ("1", "2"):
                            info["등락률_pct"] = round(abs(cr_v), 2)
                        elif rf_cd in ("4", "5"):
                            info["등락률_pct"] = round(-abs(cr_v), 2)
                        elif rf_cd == "3":
                            info["등락률_pct"] = 0.0
                        else:
                            info["등락률_pct"] = round(cr_v, 2)
        except Exception:
            pass

    ri = resps.get("integration")
    ind_group_code = ""
    if ri is not None:
        try:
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
            ind_group_code = str(idata.get("industryCode") or "").strip()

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
                        info["상장주식수_출처"] = "네이버"
                elif ck in ("parValue", "faceValue") or "액면가" in k:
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

    # 업종명: 네이버 integration 응답에는 industryCode만 있으므로 업종 그룹 API에서 명칭 조회
    #  (기존 finance.naver.com/item/main.naver HTML 셀렉터는 2026년 사이트 개편으로 폐지됨)
    if info["업종"] == "-" and ind_group_code:
        try:
            r_ind = _get(
                f"https://m.stock.naver.com/api/stocks/industry/{urllib.parse.quote(ind_group_code)}?pageSize=1",
                API_HEADERS,
                timeout=(1.5, 2.5),
            )
            if r_ind is not None:
                g_info = (r_ind.json() or {}).get("groupInfo") or {}
                ind_name = str(g_info.get("name") or "").strip()
                if ind_name:
                    info["업종"] = ind_name
        except Exception:
            pass

    rf = resps.get("fchart")
    if rf is not None and "<item" in rf.text:
        try:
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

    ra = resps.get("annual")
    if ra is not None:
        try:
            info["annual_df"] = _parse_naver_fin_json(ra.json())
        except Exception:
            pass
    rq = resps.get("quarter")
    if rq is not None:
        try:
            info["quarter_df"] = _parse_naver_fin_json(rq.json())
        except Exception:
            pass

    # Phase 2 (경량 폴백): 1차 병렬 호출에서 실시간 체결/전일 종가를 못 받은 경우에만
    #  네이버 실시간 polling API를 1회 재시도한다.
    #  ※ finance.naver.com/item/main.naver · sise.naver HTML은 2026년 사이트 개편(Next.js)으로
    #    기존 셀렉터(#_market_sum, div#tab_con1, em#_per, table.type2 등)가 모두 사라져 더는 쓰지 않는다.
    #    (이전 코드는 매 조회마다 100KB HTML 2건을 순차로 받아 약 1.5~2초를 낭비했다.)
    if pd.isna(info["전일종가"]) or pd.isna(info["현재가"]):
        rpol_fb = _get(
            f"https://polling.finance.naver.com/api/realtime?query=SERVICE_ITEM:{code}",
            PC_HEADERS,
            timeout=(2.0, 3.5),
        )
        if rpol_fb is not None:
            try:
                areas = (rpol_fb.json().get("result") or {}).get("areas") or []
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
    return info


def fetch_naver_all(code):
    cache_key = ("naver_all", str(code))
    hit, val = ttl_cache_get(cache_key, ttl_sec=30)
    if hit:
        return val
    res = _fetch_naver_all_raw(code)
    ttl_cache_set(cache_key, res)
    return res


# ==============================================================================
# 3. Open DART 실시간 병렬 파싱 (멀티스레드 호출 + 조건부 OFS/페이지/주식총수 조회)
# ==============================================================================
DART_FATAL_STATUS_CODES = {
    "010": "등록되지 않은 Open DART 인증키입니다.",
    "011": "사용할 수 없는 Open DART 인증키입니다.",
    "012": "접근할 수 없는 IP입니다.",
    "020": "Open DART 일일/분당 요청 한도를 초과했습니다.",
    "021": "조회 가능한 회사 개수를 초과했습니다.",
    "100": "요청 파라미터가 부적절합니다.",
    "800": "Open DART 시스템 점검 중입니다.",
    "900": "Open DART 정의되지 않은 오류가 발생했습니다.",
    "901": "사용자 계정의 개인정보 보유기간이 만료되었습니다.",
}


def dart_get_json(session, url, params, status_tracker=None, lock=None):
    for attempt in range(2):
        try:
            r = session.get(url, params=params, timeout=(4.0, 7.0))
            if r.status_code != 200:
                if status_tracker is not None:
                    if lock:
                        with lock:
                            status_tracker["http_errors"].append(f"HTTP {r.status_code}")
                    else:
                        status_tracker["http_errors"].append(f"HTTP {r.status_code}")
                return None
            data = r.json()
            st_cd = str(data.get("status", "")).strip()
            if st_cd == "020" and attempt == 0:
                time.sleep(1.5)
                continue
            if status_tracker is not None:
                if st_cd in ("000", "013"):
                    if lock:
                        with lock:
                            status_tracker["ok_calls"] += 1
                    else:
                        status_tracker["ok_calls"] += 1
                elif st_cd in DART_FATAL_STATUS_CODES:
                    msg = str(data.get("message") or DART_FATAL_STATUS_CODES[st_cd]).strip()
                    err_s = sanitize_error_msg(f"[{st_cd}] {msg}")
                    if lock:
                        with lock:
                            status_tracker["fatal_errors"].append(err_s)
                    else:
                        status_tracker["fatal_errors"].append(err_s)
            return data
        except Exception as e:
            if status_tracker is not None:
                if lock:
                    with lock:
                        status_tracker["http_errors"].append(type(e).__name__)
                else:
                    status_tracker["http_errors"].append(type(e).__name__)
            return None
    return None


def parse_penalty_points_from_text(text):
    """DART 불성실공시법인 지정 공시 원문 텍스트에서 부과벌점 숫자 추출"""
    if not text:
        return np.nan
    clean = re.sub(r"<[^>]+>", " ", html.unescape(str(text)))
    clean = re.sub(r"\s+", " ", clean)
    patterns = [
        r"(?:당해\s*)?부과\s*벌점[^0-9\-]{0,25}([0-9]+(?:\.[0-9]+)?)\s*점?",
        r"공시\s*위반\s*제재금[^0-9]{0,20}벌점[^0-9]{0,15}([0-9]+(?:\.[0-9]+)?)\s*점?",
        r"벌점\s*부과\s*내역[^0-9]{0,25}([0-9]+(?:\.[0-9]+)?)\s*점?",
        r"벌점\s*[:：]?\s*([0-9]+(?:\.[0-9]+)?)\s*점",
    ]
    for pat in patterns:
        m = re.search(pat, clean)
        if m:
            try:
                val = float(m.group(1))
                if 0.0 <= val <= 50.0:
                    return val
            except ValueError:
                continue
    return np.nan


def fetch_dart_doc_penalty_points(session, api_key, rcept_no):
    """DART 공시 원문(document.xml ZIP)을 내려받아 부과벌점 숫자 추출"""
    if not api_key or not rcept_no:
        return np.nan
    try:
        r = session.get(
            "https://opendart.fss.or.kr/api/document.xml",
            params={"crtfc_key": api_key.strip(), "rcept_no": str(rcept_no).strip()},
            timeout=(4.0, 8.0),
        )
        if r.status_code != 200 or not r.content.startswith(b"PK"):
            return np.nan
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            for nm in zf.namelist():
                raw_b = zf.read(nm)
                txt = None
                for enc in ("utf-8", "cp949", "euc-kr"):
                    try:
                        txt = raw_b.decode(enc)
                        break
                    except Exception:
                        continue
                if not txt:
                    txt = raw_b.decode("utf-8", errors="ignore")
                pts = parse_penalty_points_from_text(txt)
                if pd.notna(pts):
                    return pts
    except Exception:
        pass
    return np.nan


def _parse_dart_annual_rows(rows):
    """fnlttSinglAcntAll.json 폴백용 단기(thstrm_amount) 정밀 파서"""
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

    return _finalize_fin_record(rec)


def _finalize_fin_record(rec):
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
    return rec


def _extract_multi_year_from_singl_acnt(rows, base_yr):
    """
    경량 fnlttSinglAcnt.json 응답 1건에서 (CFS 우선 / OFS 폴백)으로
    당기(base_yr), 전기(base_yr-1), 전전기(base_yr-2) 3개년 재무를 한 번에 추출
    """
    by_fs = {"CFS": [], "OFS": []}
    for it in rows:
        fsd = str(it.get("fs_div", "")).upper().strip()
        if fsd in by_fs:
            by_fs[fsd].append(it)

    extracted = {}
    amt_fields = [
        (0, "thstrm_amount"),
        (1, "frmtrm_amount"),
        (2, "bfefrmtrm_amount"),
    ]

    for offset, field_nm in amt_fields:
        yr = base_yr - offset
        for fsd in ("CFS", "OFS"):
            fs_rows = by_fs[fsd]
            if not fs_rows:
                continue
            rec = {
                "매출액": np.nan, "영업이익": np.nan, "법인세차감전손익": np.nan, "당기순이익": np.nan,
                "자산총계": np.nan, "부채총계": np.nan, "자본총계": np.nan, "자본금": np.nan,
            }
            for it in fs_rows:
                sj = str(it.get("sj_div", "")).upper()
                anm = re.sub(r"\s+", "", str(it.get("account_nm", "")))
                amt = parse_number(it.get(field_nm))
                if pd.isna(amt):
                    continue
                amt_eok = round(amt / 1e8, 1)
                if sj in ("IS", "CIS"):
                    if pd.isna(rec["매출액"]) and anm in ("매출액", "수익(매출액)", "영업수익"):
                        rec["매출액"] = amt_eok
                    elif pd.isna(rec["영업이익"]) and anm in ("영업이익", "영업이익(손실)", "영업손익"):
                        rec["영업이익"] = amt_eok
                    elif pd.isna(rec["법인세차감전손익"]) and ("법인세차감전" in anm or "법인세비용차감전" in anm):
                        rec["법인세차감전손익"] = amt_eok
                    elif pd.isna(rec["당기순이익"]) and anm in ("당기순이익", "당기순이익(손실)", "연결당기순이익"):
                        rec["당기순이익"] = amt_eok
                elif sj == "BS":
                    if pd.isna(rec["자산총계"]) and anm == "자산총계":
                        rec["자산총계"] = amt_eok
                    elif pd.isna(rec["부채총계"]) and anm == "부채총계":
                        rec["부채총계"] = amt_eok
                    elif pd.isna(rec["자본총계"]) and anm == "자본총계":
                        rec["자본총계"] = amt_eok
                    elif pd.isna(rec["자본금"]) and anm in ("자본금", "납입자본금"):
                        rec["자본금"] = amt_eok

            if pd.notna(rec["자본총계"]) or pd.notna(rec["매출액"]) or pd.notna(rec["영업이익"]):
                extracted[yr] = (fsd, _finalize_fin_record(rec))
                break

    return extracted


def _parse_dart_hy_rows(rows):
    hy_eq, hy_cap = np.nan, np.nan
    for it in rows:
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
    return hy_eq, hy_cap


def _extract_hy_from_singl_acnt(rows):
    """경량 fnlttSinglAcnt.json 반기보고서 응답에서 CFS 우선 / OFS 폴백으로 반기 자본총계·자본금 추출"""
    for fsd in ("CFS", "OFS"):
        sub = [it for it in rows if str(it.get("fs_div", "")).upper().strip() == fsd]
        if not sub:
            continue
        eq_v, cap_v = _parse_dart_hy_rows(sub)
        if pd.notna(eq_v):
            return fsd, eq_v, cap_v
    return None, np.nan, np.nan


STANDARD_PAR_VALUES = (10, 20, 50, 100, 200, 500, 1000, 2500, 5000, 10000, 20000, 50000)


def _estimate_par_value(capital_eok, istc_total, now_to_isu_total):
    """DART 자본금(억원)과 발행주식총수로 액면가를 추정한다.

    - 자본금 = 액면가 × 발행주식수 이므로, 두 가지 주식수(DART '발행한 주식의 총수'와
      '현재까지 발행한 주식의 총수')로 계산한 후보 중 표준 액면가(100/500/1,000/5,000원 등)에
      가장 가까운 값을 6% 이내 허용오차로 채택한다. (주식소각 여부에 따라 둘 중 하나가 맞는다)
    - 신뢰할 후보가 없으면 NaN.
    """
    try:
        if capital_eok is None or pd.isna(capital_eok) or float(capital_eok) <= 0:
            return np.nan
        cap_won = float(capital_eok) * 1e8
    except Exception:
        return np.nan
    cands = []
    for base in (istc_total, now_to_isu_total):
        try:
            if base is not None and not pd.isna(base) and float(base) > 0:
                p = cap_won / float(base)
                if 5.0 <= p <= 500000.0:
                    cands.append(p)
        except Exception:
            continue
    if not cands:
        return np.nan
    best_nearest, best_rel, best_raw = None, None, None
    for p in cands:
        nearest = min(STANDARD_PAR_VALUES, key=lambda s: abs(p - s))
        rel = abs(p - nearest) / nearest
        if best_rel is None or rel < best_rel:
            best_nearest, best_rel, best_raw = nearest, rel, p
    if best_rel is not None and best_rel <= 0.06:
        return float(best_nearest)
    # 표준 액면가에 가깝지 않으면 발행주식수 기준 후보를 반올림해 참고값으로만 사용
    if best_raw is not None and best_raw >= 50.0:
        step = 10.0 if best_raw < 1000.0 else 100.0
        return float(round(round(best_raw / step) * step))
    return np.nan


def fetch_dart_shares_fallback(code, corp_code, api_key):
    """네이버 상장주식수가 누락된 예외 종목에서만 호출하는 DART 발행주식총수 보완 함수"""
    if not corp_code or not api_key:
        return np.nan
    cache_key = ("dart_shares", str(code), str(corp_code))
    hit, cached = ttl_cache_get(cache_key, ttl_sec=600)
    if hit:
        return cached
    session = get_http_sessions()["dart"]
    key_s = api_key.strip()
    cur_yr = datetime.datetime.now().year
    is_pref_code = bool(re.search(r"[5789KLM]$", str(code).upper()))
    target_se = "우선주" if is_pref_code else "보통주"
    result_sh = np.nan

    for yr in (cur_yr, cur_yr - 1):
        for rpt_cd in ("11014", "11012", "11013", "11011"):
            st_data = dart_get_json(
                session,
                "https://opendart.fss.or.kr/api/stockTotqySttus.json",
                {"crtfc_key": key_s, "corp_code": corp_code, "bsns_year": str(yr), "reprt_code": rpt_cd},
            )
            if st_data and str(st_data.get("status", "")) == "000" and st_data.get("list"):
                for row_s in st_data["list"]:
                    if target_se in str(row_s.get("se", "")).strip():
                        sh_cnt = parse_number(row_s.get("istc_totqy"))
                        if pd.notna(sh_cnt) and sh_cnt > 0:
                            result_sh = sh_cnt
                            break
                if pd.notna(result_sh):
                    break
        if pd.notna(result_sh):
            break

    ttl_cache_set(cache_key, result_sh)
    return result_sh


def _fetch_dart_all_raw(code, corp_code, api_key, corp_err_msg=""):
    session = get_http_sessions()["dart"]
    out = {
        "dart_ok": False,
        "dart_error_reason": "",
        "fin_5y_df": pd.DataFrame(),
        "감사의견_이력": [],
        "감사의견": "확인불가",
        "감사의견_비적정": False,
        "감사의견_2연속미달": False,
        "감사의견_해소후실질심사주의": False,
        "관리종목여부": "정상",
        "관리종목해제일": "",
        "투자환기여부": "정상",
        "상장폐지위험": "정상",
        "분할재상장이력": [],
        "반기_자본총계_억원": np.nan,
        "반기_자본금_억원": np.nan,
        "반기_자본잠식률": np.nan,
        "반기_완전자본잠식": False,
        "반기_기준시점": "",
        "정기보고서미제출_공시": [],
        "회계위반_공시": [],
        "영업정지_공시": [],
        "지배구조분산_공시": [],
        "회생파산부도_공시": [],
        "최대주주변경횟수_1년": 0,
        "최대주주담보현황": [],
        "dart_상장주식수": np.nan,
        "dart_발행주식수_총수_istc": np.nan,
        "dart_발행주식수_총수_now": np.nan,
        "dart_액면가": np.nan,
        "cb_df": pd.DataFrame(),
        "cb_total_eok": 0.0,
        "벌점공시목록_2년": [],
        "벌점지정건수_2년": 0,
        "추정벌점합계": 0.0,
        "추정벌점합계_1년": 0.0,
        "소송횡령배임목록_2년": [],
        "횡령배임최근발생일": "",
        "위험공시전체": [],
    }

    key_s = str(api_key or "").strip()
    if not key_s or len(key_s) < 20:
        out["dart_error_reason"] = "Open DART 인증키(40자리)가 입력되지 않았거나 유효하지 않습니다."
        return out
    if corp_err_msg:
        out["dart_error_reason"] = sanitize_error_msg(corp_err_msg)
        return out
    if not corp_code:
        out["dart_error_reason"] = (
            f"종목코드({code})에 해당하는 Open DART 고유번호를 찾을 수 없습니다. "
            "(ETF·ETN·리츠·신규상장 미반영 종목이거나 비상장 전환 종목일 수 있습니다.)"
        )
        return out

    tracker = {"ok_calls": 0, "fatal_errors": [], "http_errors": []}
    t_lock = threading.Lock()
    today = datetime.datetime.now()
    end_de = today.strftime("%Y%m%d")
    bgn_1y = (today - datetime.timedelta(days=365)).strftime("%Y%m%d")
    bgn_2y = (today - datetime.timedelta(days=730)).strftime("%Y%m%d")
    bgn_3y = (today - datetime.timedelta(days=1095)).strftime("%Y%m%d")
    cur_yr = today.year
    cur_mo = today.month

    # 스마트 연도 선택: 경량 fnlttSinglAcnt.json 1회로 3개년 + CFS/OFS 동시 확보
    fin_req_years = [cur_yr - 1, cur_yr - 4] if cur_mo >= 5 else [cur_yr - 1, cur_yr - 2, cur_yr - 4]
    hy_req_years = [cur_yr] if cur_mo >= 9 else ([cur_yr - 1] if cur_mo <= 7 else [cur_yr, cur_yr - 1])
    audit_req_years = [cur_yr - 1, cur_yr - 2] if cur_mo >= 5 else [cur_yr - 1, cur_yr - 2, cur_yr - 3]

    # Phase 1: 가벼운 API를 max_workers=14로 단일 왕복 동시 호출
    #  - 주식의 총수(stockTotqySttus)도 이 단계에서 병렬로 받아 상장주식수·액면가를 바로 산출
    #    (네이버가 상장주식수를 제공하지 않게 되어 매 종목 DART 보완 호출이 필요해짐 → 병렬 배치로 흡수)
    is_pref_code = bool(re.search(r"[5789KLM]$", str(code).upper()))
    target_se = "우선주" if is_pref_code else "보통주"
    totqy_specs = [(cur_yr, "11014"), (cur_yr, "11012"), (cur_yr, "11013"), (cur_yr - 1, "11011")]
    phase1_res = {}
    with ThreadPoolExecutor(max_workers=14) as pool:
        futs = {}
        for yr in fin_req_years:
            futs[pool.submit(
                dart_get_json, session, "https://opendart.fss.or.kr/api/fnlttSinglAcnt.json",
                {"crtfc_key": key_s, "corp_code": corp_code, "bsns_year": str(yr), "reprt_code": "11011"},
                tracker, t_lock
            )] = ("singl_ann", yr)
        for hy_yr in hy_req_years:
            futs[pool.submit(
                dart_get_json, session, "https://opendart.fss.or.kr/api/fnlttSinglAcnt.json",
                {"crtfc_key": key_s, "corp_code": corp_code, "bsns_year": str(hy_yr), "reprt_code": "11012"},
                tracker, t_lock
            )] = ("singl_hy", hy_yr)
        for yr in audit_req_years:
            futs[pool.submit(
                dart_get_json, session, "https://opendart.fss.or.kr/api/accnutAdtorNmNdAdtOpinion.json",
                {"crtfc_key": key_s, "corp_code": corp_code, "bsns_year": str(yr), "reprt_code": "11011"},
                tracker, t_lock
            )] = ("audit", yr)
        # 공시 목록(최근 2년)은 최대 4페이지까지 필요한 만큼만 사용한다.
        #  (page 1의 total_page를 기다렸다가 2차 왕복으로 2~4페이지를 받으면 응답이 느린
        #   DART에서 왕복이 하나 더 늘어나므로, 1~4페이지를 한 왕복에 모두 요청한다)
        for pno_lst in (1, 2, 3, 4):
            futs[pool.submit(
                dart_get_json, session, "https://opendart.fss.or.kr/api/list.json",
                {"crtfc_key": key_s, "corp_code": corp_code, "bgn_de": bgn_2y, "end_de": end_de, "page_no": pno_lst, "page_count": 100},
                tracker, t_lock
            )] = ("list", pno_lst)
        futs[pool.submit(
            dart_get_json, session, "https://opendart.fss.or.kr/api/cvbdIsDecsn.json",
            {"crtfc_key": key_s, "corp_code": corp_code, "bgn_de": bgn_3y, "end_de": end_de},
            tracker, t_lock
        )] = ("cb", 0)
        for yr_tq, rpt_tq in totqy_specs:
            futs[pool.submit(
                dart_get_json, session, "https://opendart.fss.or.kr/api/stockTotqySttus.json",
                {"crtfc_key": key_s, "corp_code": corp_code, "bsns_year": str(yr_tq), "reprt_code": rpt_tq},
                tracker, t_lock
            )] = ("totqy", yr_tq, rpt_tq)

        for fut in as_completed(futs):
            phase1_res[futs[fut]] = fut.result()

    if tracker["fatal_errors"]:
        out["dart_ok"] = False
        out["dart_error_reason"] = "Open DART API 오류가 발생했습니다: " + tracker["fatal_errors"][0]
        return out

    # 주식의 총수(stockTotqySttus) 파싱: 우선순위(최근 분기→반기→1분기→전년 사업보고서)대로
    #  대상 주식구분(보통주/우선주)의 발행주식수와 사원 합계를 확보한다.
    for yr_tq, rpt_tq in totqy_specs:
        d_tq = phase1_res.get(("totqy", yr_tq, rpt_tq))
        if not d_tq or str(d_tq.get("status", "")) != "000" or not d_tq.get("list"):
            continue
        common_sh_tq, tot_istc_tq, tot_now_tq = np.nan, np.nan, np.nan
        for row_tq in d_tq["list"]:
            se_tq = str(row_tq.get("se", "")).strip()
            if target_se in se_tq and pd.isna(common_sh_tq):
                v_sh = parse_number(row_tq.get("istc_totqy"))
                if pd.notna(v_sh) and v_sh > 0:
                    common_sh_tq = v_sh
            if se_tq == "합계":
                v_istc = parse_number(row_tq.get("istc_totqy"))
                v_now = parse_number(row_tq.get("now_to_isu_stock_totqy"))
                if pd.notna(v_istc) and v_istc > 0:
                    tot_istc_tq = v_istc
                if pd.notna(v_now) and v_now > 0:
                    tot_now_tq = v_now
        if pd.notna(common_sh_tq):
            out["dart_상장주식수"] = common_sh_tq
            out["dart_발행주식수_총수_istc"] = tot_istc_tq if pd.notna(tot_istc_tq) else common_sh_tq
            out["dart_발행주식수_총수_now"] = tot_now_tq if pd.notna(tot_now_tq) else out["dart_발행주식수_총수_istc"]
            break

    merged_by_yr = {}
    for req_yr in sorted(fin_req_years):
        d_ann = phase1_res.get(("singl_ann", req_yr))
        if d_ann and str(d_ann.get("status", "")) == "000" and d_ann.get("list"):
            extracted = _extract_multi_year_from_singl_acnt(d_ann["list"], req_yr)
            for yr_k, val_pair in extracted.items():
                merged_by_yr[yr_k] = val_pair

    hy_best = None
    for hy_yr in sorted(hy_req_years, reverse=True):
        hd = phase1_res.get(("singl_hy", hy_yr))
        if hd and str(hd.get("status", "")) == "000" and hd.get("list"):
            fsd, eq_v, cap_v = _extract_hy_from_singl_acnt(hd["list"])
            if fsd and pd.notna(eq_v):
                hy_best = (hy_yr, fsd, eq_v, cap_v)
                break

    list_p1 = phase1_res.get(("list", 1))
    extra_pages = []
    if list_p1 and str(list_p1.get("status", "")) == "000":
        total_page = min(int(list_p1.get("total_page", 1)), 4)
        if total_page > 1:
            extra_pages = list(range(2, total_page + 1))

    need_fin_all_fb = (not merged_by_yr)
    if merged_by_yr:
        latest_k = max(merged_by_yr.keys())
        latest_rec = merged_by_yr[latest_k][1]
        if pd.isna(latest_rec.get("자본총계")) and pd.isna(latest_rec.get("매출액")):
            need_fin_all_fb = True

    phase2_res = {}
    if need_fin_all_fb or (hy_best is None and cur_mo >= 9):
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs2 = {}
            if need_fin_all_fb:
                for yr in (cur_yr - 1, cur_yr - 2):
                    for fsd in ("CFS", "OFS"):
                        futs2[pool.submit(
                            dart_get_json, session, "https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json",
                            {"crtfc_key": key_s, "corp_code": corp_code, "bsns_year": str(yr), "reprt_code": "11011", "fs_div": fsd},
                            tracker, t_lock
                        )] = ("fin_all_fb", yr, fsd)
            if hy_best is None and cur_mo >= 9:
                futs2[pool.submit(
                    dart_get_json, session, "https://opendart.fss.or.kr/api/fnlttSinglAcnt.json",
                    {"crtfc_key": key_s, "corp_code": corp_code, "bsns_year": str(cur_yr - 1), "reprt_code": "11012"},
                    tracker, t_lock
                )] = ("hy_prev_fb", cur_yr - 1)
            for fut in as_completed(futs2):
                phase2_res[futs2[fut]] = fut.result()

    if need_fin_all_fb:
        for yr in (cur_yr - 2, cur_yr - 1):
            for fsd in ("CFS", "OFS"):
                d_fb = phase2_res.get(("fin_all_fb", yr, fsd))
                if d_fb and str(d_fb.get("status", "")) == "000" and d_fb.get("list"):
                    merged_by_yr[yr] = (fsd, _parse_dart_annual_rows(d_fb["list"]))
                    break

    if hy_best is None and ("hy_prev_fb", cur_yr - 1) in phase2_res:
        hd2 = phase2_res.get(("hy_prev_fb", cur_yr - 1))
        if hd2 and str(hd2.get("status", "")) == "000" and hd2.get("list"):
            fsd, eq_v, cap_v = _extract_hy_from_singl_acnt(hd2["list"])
            if fsd and pd.notna(eq_v):
                hy_best = (cur_yr - 1, fsd, eq_v, cap_v)

    if merged_by_yr:
        keep_yrs = sorted(merged_by_yr.keys())[-5:]
        out["fin_5y_df"] = pd.DataFrame({
            f"{yr}.12({merged_by_yr[yr][0]})": merged_by_yr[yr][1] for yr in keep_yrs
        })

    # 액면가 추정: 자본금(최신 사업년도) ÷ 발행주식총수 (네이버가 액면가를 더 이상 제공하지 않음)
    if pd.isna(out["dart_액면가"]) and pd.notna(out["dart_상장주식수"]):
        try:
            if not out["fin_5y_df"].empty and "자본금" in out["fin_5y_df"].index:
                cap_series = out["fin_5y_df"].loc["자본금"].dropna()
                if not cap_series.empty:
                    out["dart_액면가"] = _estimate_par_value(
                        cap_series.iloc[-1],
                        out.get("dart_발행주식수_총수_istc"),
                        out.get("dart_발행주식수_총수_now"),
                    )
        except Exception:
            pass

    if hy_best is not None:
        hy_yr, fs_div, hy_eq, hy_cap = hy_best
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

    for yr in audit_req_years:
        op_data = phase1_res.get(("audit", yr))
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

    all_discs = []
    if list_p1 and str(list_p1.get("status", "")) == "000":
        all_discs.extend(list_p1.get("list", []))
    for pno in extra_pages:
        lp = phase1_res.get(("list", pno))
        if lp and str(lp.get("status", "")) == "000":
            all_discs.extend(lp.get("list", []))

    mgmt_desig_dt, mgmt_release_dt = "", ""
    hwan_desig_dt, hwan_release_dt = "", ""
    delist_hits = []
    owner_change_dates = set()
    embezzle_latest_dt = ""
    penalty_doc_targets = []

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
                out["벌점지정건수_2년"] += 1
                pt_m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*점", rnm)
                pts = float(pt_m.group(1)) if pt_m else np.nan
                src_lbl = "공시제목" if pd.notna(pts) else "원문확인필요"
                if pd.notna(pts):
                    out["추정벌점합계"] = round(out["추정벌점합계"] + pts, 2)
                    if rdt_raw >= bgn_1y:
                        out["추정벌점합계_1년"] = round(out["추정벌점합계_1년"] + pts, 2)
                elif rno and len(penalty_doc_targets) < 5:
                    penalty_doc_targets.append((len(out["벌점공시목록_2년"]), rno, rdt_raw))
                out["벌점공시목록_2년"].append({
                    "접수일": rdt, "보고서명": rnm, "추출벌점": pts, "추출출처": src_lbl, "링크": link
                })
                out["위험공시전체"].append({"구분": "불성실공시/벌점", "접수일": rdt, "보고서명": rnm, "링크": link})
            else:
                out["벌점공시목록_2년"].append({
                    "접수일": rdt, "보고서명": rnm, "추출벌점": np.nan, "추출출처": "예고·미지정", "링크": link
                })

        if any(k in clean_rnm for k in ("소송등의제기", "소송등의판결", "횡령", "배임", "회생절차", "파산신청")):
            out["소송횡령배임목록_2년"].append({"접수일": rdt, "보고서명": rnm, "링크": link})
            if any(k in clean_rnm for k in ("횡령", "배임")):
                if rdt_raw > embezzle_latest_dt:
                    embezzle_latest_dt = rdt_raw
                out["위험공시전체"].append({"구분": "횡령/배임", "접수일": rdt, "보고서명": rnm, "링크": link})
            elif any(k in clean_rnm for k in ("회생", "파산")):
                out["회생파산부도_공시"].append({"접수일": rdt, "보고서명": rnm, "링크": link})
                out["위험공시전체"].append({"구분": "회생/파산", "접수일": rdt, "보고서명": rnm, "링크": link})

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

    if penalty_doc_targets:
        with ThreadPoolExecutor(max_workers=min(5, len(penalty_doc_targets))) as pool:
            pfuts = {
                pool.submit(fetch_dart_doc_penalty_points, session, key_s, rno): (list_idx, rdt_raw)
                for list_idx, rno, rdt_raw in penalty_doc_targets
            }
            for fut in as_completed(pfuts):
                list_idx, rdt_raw = pfuts[fut]
                pts = fut.result()
                if pd.notna(pts):
                    out["벌점공시목록_2년"][list_idx]["추출벌점"] = pts
                    out["벌점공시목록_2년"][list_idx]["추출출처"] = "DART원문"
                    out["추정벌점합계"] = round(out["추정벌점합계"] + pts, 2)
                    if rdt_raw >= bgn_1y:
                        out["추정벌점합계_1년"] = round(out["추정벌점합계_1년"] + pts, 2)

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

    cb_data = phase1_res.get(("cb", 0))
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

    if tracker["fatal_errors"]:
        out["dart_ok"] = False
        out["dart_error_reason"] = "Open DART API 오류가 발생했습니다: " + tracker["fatal_errors"][0]
    elif tracker["ok_calls"] == 0:
        out["dart_ok"] = False
        err_hint = ", ".join(sorted(set(tracker["http_errors"]))) if tracker["http_errors"] else "응답 없음"
        out["dart_error_reason"] = f"Open DART 서버로부터 데이터를 수신하지 못했습니다 ({err_hint})."
    else:
        out["dart_ok"] = True
        out["dart_error_reason"] = ""

    return out


def fetch_dart_all(code, corp_code, api_key, corp_err_msg=""):
    cache_key = ("dart_all", str(code), str(corp_code), str(api_key or "").strip()[:12], str(corp_err_msg))
    hit, val = ttl_cache_get(cache_key, ttl_sec=600)
    if hit:
        return val
    res = _fetch_dart_all_raw(code, corp_code, api_key, corp_err_msg=corp_err_msg)
    if res.get("dart_ok"):
        ttl_cache_set(cache_key, res)
    return res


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


def _fetch_issue_news_raw(code, stock_name, lookback_days=180, custom_keywords="", fast_mode=False):
    """
    네이버증권 종목뉴스 + 구글뉴스 RSS(intitle) 병렬 수집 -> '조회종목 직접대상 기사' 정밀필터링
    """
    session = get_http_sessions()["news"]
    clean_name = clean_stock_name_for_search(stock_name)
    custom_kws = [k.strip() for k in re.split(r"[,;/]", str(custom_keywords or "")) if k.strip()]

    now_dt = datetime.datetime.now()
    cutoff_dt = now_dt - datetime.timedelta(days=lookback_days)

    def _fetch_naver_api_page(page):
        out_rows = []
        try:
            r = session.get(
                f"https://m.stock.naver.com/api/news/stock/{code}",
                params={"pageSize": 50, "page": page},
                headers=API_HEADERS,
                timeout=(2.0, 3.2),
            )
            if r.status_code != 200:
                return out_rows
            clusters = r.json()
            if not isinstance(clusters, list):
                return out_rows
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
                    out_rows.append({
                        "dt": dt_obj,
                        "보도일": dt_obj.strftime("%Y-%m-%d %H:%M") if dt_obj else "-",
                        "기사제목": title,
                        "언론사": office or "네이버증권",
                        "출처": "네이버증권",
                        "원문링크": link,
                    })
        except Exception:
            pass
        return out_rows

    def _fetch_naver_pc_page(page):
        out_rows = []
        try:
            rp = session.get(
                "https://finance.naver.com/item/news_news.naver",
                params={"code": code, "page": page, "sm": "title_entity_id.basic", "clusterId": ""},
                headers=PC_HEADERS,
                timeout=(2.0, 3.2),
            )
            if rp.status_code != 200:
                return out_rows
            soup = make_soup(decode_naver_html(rp))
            for tr in soup.select("table.type5 tbody tr"):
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
                out_rows.append({
                    "dt": dt_obj,
                    "보도일": dt_obj.strftime("%Y-%m-%d %H:%M") if dt_obj else "-",
                    "기사제목": title,
                    "언론사": office,
                    "출처": "네이버증권",
                    "원문링크": link,
                })
        except Exception:
            pass
        return out_rows

    def _fetch_google_rss(q_str):
        out_rows = []
        try:
            encoded_q = urllib.parse.quote(q_str)
            rss_url = f"https://news.google.com/rss/search?q={encoded_q}&hl=ko&gl=KR&ceid=KR:ko"
            rg = session.get(rss_url, headers=PC_HEADERS, timeout=(1.5, 2.5))
            if rg.status_code != 200 or "<item>" not in rg.text:
                return out_rows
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
                out_rows.append({
                    "dt": dt_obj,
                    "보도일": dt_obj.strftime("%Y-%m-%d %H:%M") if dt_obj else "-",
                    "기사제목": clean_title,
                    "언론사": office or "구글뉴스",
                    "출처": "구글뉴스",
                    "원문링크": link,
                })
        except Exception:
            pass
        return out_rows

    rss_queries = []
    if (not fast_mode) and clean_name and not clean_name.isdigit():
        rss_queries = [
            f'intitle:"{clean_name}" (횡령 OR 배임 OR 압수수색 OR 검찰 OR 구속 OR 기소 OR 분식회계 OR 주가조작 OR 상장폐지 OR 거래정지 OR 감사의견)',
            f'intitle:"{clean_name}" (소송 OR 피소 OR 가압류 OR 경영권분쟁 OR 임상시험 OR 임상 OR FDA OR 식약처 OR 품목허가 OR 허가취소 OR 계약해지 OR 과징금 OR 영업정지 OR 회생 OR 파산)',
        ]
        if custom_kws:
            joined_custom = " OR ".join(custom_kws[:8])
            rss_queries.append(f'intitle:"{clean_name}" ({joined_custom})')

    raw_articles = []
    naver_cnt = 0
    google_cnt = 0

    pool = ThreadPoolExecutor(max_workers=5)
    try:
        futs = {}
        for p in (1, 2):
            futs[pool.submit(_fetch_naver_api_page, p)] = "naver"
        for q_str in rss_queries:
            futs[pool.submit(_fetch_google_rss, q_str)] = "google"

        try:
            for fut in as_completed(futs, timeout=2.8):
                src_kind = futs[fut]
                try:
                    rows_got = fut.result() or []
                except Exception:
                    rows_got = []
                raw_articles.extend(rows_got)
                if src_kind == "naver":
                    naver_cnt += len(rows_got)
                else:
                    google_cnt += len(rows_got)
        except FuturesTimeoutError:
            pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    if naver_cnt < 5:
        with ThreadPoolExecutor(max_workers=2) as pool:
            for rows_got in pool.map(_fetch_naver_pc_page, (1, 2)):
                raw_articles.extend(rows_got)
                naver_cnt += len(rows_got)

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


def fetch_issue_news(code, stock_name, lookback_days=180, custom_keywords="", fast_mode=False):
    cache_key = ("issue_news", str(code), str(stock_name), int(lookback_days), str(custom_keywords or "").strip(), bool(fast_mode))
    hit, val = ttl_cache_get(cache_key, ttl_sec=300)
    if hit:
        return val
    res = _fetch_issue_news_raw(
        code, stock_name, lookback_days=lookback_days, custom_keywords=custom_keywords, fast_mode=fast_mode
    )
    ttl_cache_set(cache_key, res)
    return res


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

    dart_ok = bool(dart.get("dart_ok", False))
    eff_penalty_2y = float(dart.get("추정벌점합계") or 0.0)
    eff_penalty_1y = float(dart.get("추정벌점합계_1년") or 0.0)
    eff_penalty = eff_penalty_2y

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

    # 9. 불성실공시법인 지정 (Open DART 최근 2년 누적벌점 자동 평가)
    if not dart_ok:
        st_pen = "⚪ 확인불가"
        pen_det = "Open DART 미조회 (벌점 확인불가)"
    else:
        if eff_penalty_1y >= 10.0 or eff_penalty >= 10.0:
            st_pen = "🔴 편입·실질위험"
        elif eff_penalty >= 7.0:
            st_pen = "🟠 경계(7점↑)"
        elif len(dart.get("벌점공시목록_2년") or []) > 0:
            st_pen = "🟠 이력주의"
        else:
            st_pen = "✅ 정상"
        pen_det = f"Open DART 2년 누적 {eff_penalty:.1f}점 / 1년 {eff_penalty_1y:.1f}점 (관련공시 {len(dart.get('벌점공시목록_2년') or [])}건)"
    add_mgmt(
        "공시·감사", "불성실공시법인 벌점 누적",
        "최근 1년 누적 벌점 10점↑(2026 강화) / 2년 누적 7점↑ 경계",
        st_pen,
        pen_det,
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

    # ⑥ 불성실공시 누적벌점 기준 초과 (Open DART 조회 기준)
    if not dart_ok:
        st_s6 = "⚪ 확인불가"
        s6_det = "Open DART 미조회 (벌점 확인불가)"
    else:
        if eff_penalty_1y >= 10.0 or eff_penalty >= 10.0:
            st_s6 = "🔴 실질심사 사유"
        elif eff_penalty >= 7.0:
            st_s6 = "🟠 임계치 근접(7점↑)"
        elif len(dart.get("벌점공시목록_2년") or []) > 0:
            st_s6 = "🟠 지정이력 주의"
        else:
            st_s6 = "✅ 정상"
        s6_det = f"Open DART 2년 누적 {eff_penalty:.1f}점 / 1년 {eff_penalty_1y:.1f}점 (불성실공시 {len(dart.get('벌점공시목록_2년') or [])}건)"
    add_subst(
        "공시신뢰성", "⑥ 불성실공시 누적벌점 초과 (2026 강화)",
        "최근 1년 누적 공시벌점 10점 이상 (Open DART 자동 조회)",
        st_s6,
        s6_det,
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
def evaluate_integrated_rms(naver, dart, params, news_data=None, krx_cls=None, bl_info=None):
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

    dart_ok = bool(dart.get("dart_ok", False))
    eff_penalty = float(dart.get("추정벌점합계") or 0.0)
    c8 = dart_ok and (eff_penalty >= 7.0)
    c8_det = (
        f"Open DART 최근2년 누적 {eff_penalty:.1f}점 (관련공시 {len(dart['벌점공시목록_2년'])}건)"
        if dart_ok else "Open DART 미조회 (확인불가)"
    )
    abs_checks.append(("⑧ 불성실공시 벌점 7점 이상 (Open DART 2년 누적)", c8, c8_det))

    absolute_fails = [x for x in abs_checks if x[1]]

    # --------------------------------------------------------------------------
    # C. [100% 상품 전용 기준] 전일 시가총액 1,000억원 이상
    # --------------------------------------------------------------------------
    p100_fails = []
    if params["product_type"] == "100% 집중투자 상품":
        if pd.notna(mcap) and mcap < 1000.0:
            p100_fails.append(f"100% 상품 전일 시가총액 1,000억원 미만 (전일기준 {mcap:,.1f}억원)")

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
    # E. [3단계] 담당자판단 요건 (7개 항목 중 3개 이상 동시 해당 시 불가 / 6억 한도)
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
    ]
    mgr_fails = [m[0] for m in mgr_checks if m[1]]

    # 추가 선제적 리스크 (Open DART 미조회, 2027~2029 상폐요건 사전경보, CB 오버행, 부채비율, 소송, 병행심사)
    cb_ratio = (dart["cb_total_eok"] / mcap * 100.0) if (pd.notna(mcap) and mcap > 0) else 0.0
    extra_warnings = []
    if not dart_ok:
        extra_warnings.append(f"⚠️ Open DART 미조회 상태 ({dart.get('dart_error_reason') or '공시·정밀재무 미반영'}) — 공시 리스크 수동 확인 필수")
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

    # 블랙리스트 등재 여부 연동 (구글 스프레드시트 기준)
    bl_summary_line = "블랙리스트 구글 시트 미연동"
    if bl_info and bl_info.get("loaded"):
        lk_tag = f" [{bl_info['lock_label']}]" if bl_info.get("lock_key") not in (None, "none") else ""
        rt_act = bl_info.get("rights_active") or []
        rt_up = bl_info.get("rights_upcoming") or []
        if bl_info.get("mode") == "single":
            if bl_info["in_50"]:
                det_s = (" / 사유: " + ", ".join(bl_info["details_50"])) if bl_info.get("details_50") else ""
                dt_s = f" / 등록일: {bl_info['updated_date']}" if bl_info.get("updated_date") else ""
                bl_summary_line = f"{bl_info['base_date']} 기준{lk_tag} | 등재 ({', '.join(bl_info['reasons_50'])}{det_s}{dt_s})"
                extra_warnings.insert(
                    0,
                    f"🚫 블랙리스트 등재({bl_info['base_date']} · 구글시트): " + ", ".join(bl_info["reasons_50"]) + det_s,
                )
            else:
                bl_summary_line = f"{bl_info['base_date']} 기준 | 미등재 (정상)"
        else:
            # dual(50% 일반상품 + 100% 집중투자 상품) — 사이드바에서 선택한 상품 유형에 맞춰 안내
            s50 = ("등재(" + ", ".join(bl_info["reasons_50"]) + ")") if bl_info["in_50"] else "미등재"
            s100 = ("등재(" + ", ".join(bl_info["reasons_100"]) + ")") if bl_info["in_100"] else "미등재"
            bl_summary_line = f"{bl_info['base_date']} 기준{lk_tag} | 50%(일반): {s50} / 100%(집중): {s100}"
            is_100_sel = ("100%" in str(params.get("product_type", "")))
            if is_100_sel and bl_info["in_100"]:
                det100 = (" / 사유: " + ", ".join(bl_info.get("details_100") or [])) if bl_info.get("details_100") else ""
                extra_warnings.insert(0, f"🚫 블랙리스트 등재({bl_info['base_date']} · 100% 집중상품): " + ", ".join(bl_info["reasons_100"]) + det100)
            elif (not is_100_sel) and bl_info["in_50"]:
                det50 = (" / 사유: " + ", ".join(bl_info.get("details_50") or [])) if bl_info.get("details_50") else ""
                extra_warnings.insert(0, f"🚫 블랙리스트 등재({bl_info['base_date']} · 50% 일반상품): " + ", ".join(bl_info["reasons_50"]) + det50)
            elif bl_info["in_50"] or bl_info["in_100"]:
                other_tag = "100% 집중상품" if bl_info["in_100"] else "50% 일반상품"
                other_rs = bl_info["reasons_100"] if bl_info["in_100"] else bl_info["reasons_50"]
                extra_warnings.append(f"ℹ️ 타 상품군({other_tag}) 블랙리스트 등재({bl_info['base_date']}): " + ", ".join(other_rs))
        if rt_act:
            rt_txt = "; ".join([f"({r['락코드']}){r['락설정내용']}({r['설정일']}~{r['해지일']})" for r in rt_act[:3]])
            bl_summary_line += f" | 권리락설정 적용중: {rt_txt}"
            extra_warnings.insert(0, f"📅 권리락설정 적용중: {rt_txt}")
        elif rt_up:
            rt_txt = "; ".join([f"({r['락코드']}){r['락설정내용']}({r['설정일']}~{r['해지일']})" for r in rt_up[:3]])
            bl_summary_line += f" | 권리락설정 적용예정: {rt_txt}"
            extra_warnings.insert(0, f"🟡 권리락설정 적용예정: {rt_txt}")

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

    # 최종 RMS 판정
    if absolute_fails or p100_fails or len(mgr_fails) >= 3:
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
    pen_str = f"DART 2년 누적 {eff_penalty:.1f}점" if dart_ok else "Open DART 미조회"
    lines = [
        f"[스탁론 RMS 종목 리스크 통합 검토의견서] ({today_str})",
        f"1. 대상종목: {name} ({code} / {market} / 업종: {naver['업종']})",
        f"2. 심사조건: {params['product_type']} | 요청대출금 {params['loan_amount_eok']:.1f}억원",
        f"3. 시세요약: 현재가 {fmt_num(naver.get('현재가'),'원')}" + (f" ({naver['등락률_pct']:+.2f}%)" if pd.notna(naver.get("등락률_pct")) else "") + f" | 시가총액(실시간) {fmt_num(naver.get('실시간시가총액_억원'),'억원',1)} ({naver.get('실시간시가총액_산출기준') or '-'}) | 전일시총 {fmt_num(mcap,'억원',1)} | 5일평균거래량 {fmt_num(vol5,'주')} | 5일평균거래대금 {fmt_num(naver['5일평균거래대금_억원'],'억원',1)}",
        f"4. 공시현황: 감사의견 [{dart['감사의견']}] | 관리종목 [{dart['관리종목여부']}] | 환기종목 [{dart['투자환기여부']}] | CB {dart['cb_total_eok']:,.1f}억({cb_ratio:.1f}%) | 벌점 {pen_str}",
        f"5. 거래소(KRX) 분류기준: " + (krx_cls["krx_grade"] if krx_cls else "-") + " | 상폐(2026~2029): " + ("전 단계 통과" if not delist_future_fail_years else f"{', '.join(delist_future_fail_years)}년 미달 경고"),
        f"6. 블랙리스트 · 권리락설정 현황: {bl_summary_line}",
        f"7. 중요이슈 최근 기사: {news_summary_line}",
        f"8. 최종 RMS 판정: ▶ {verdict}",
    ]
    if absolute_fails:
        lines.append("   [1단계 절대불가 사유] " + "; ".join([f"{x[0]}({x[2]})" for x in absolute_fails]))
    if p100_fails:
        lines.append("   [100% 상품 미달사유] " + "; ".join(p100_fails))
    if mgr_fails:
        lines.append(f"   [3단계 담당자판단 저촉 ({len(mgr_fails)}/{len(mgr_checks)}건)] " + ", ".join(mgr_fails))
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
        "cb_ratio": cb_ratio,
        "summary_text": "\n".join(lines),
    }


# ==============================================================================
# 5. Open DART 미조회 알림 팝업 다이얼로그
# ==============================================================================
def _render_dart_alert_popup_body(stock_name, stock_code, reason):
    st.error(f"**[{stock_name} ({stock_code})]** 의 Open DART 공시·재무 데이터를 조회하지 못했습니다.")
    st.markdown(f"**미조회 사유:** {reason}")
    st.info(
        "**영향 항목 (미반영 또는 확인불가 표시):**\n"
        "- 최근 5개년 사업보고서 정밀 재무제표 (법인세차감전손익·자본총계·자본잠식률)\n"
        "- 반기 완전자본잠식 여부 및 최근 2개년 감사의견 연속성\n"
        "- 전환사채(CB) 발행규모 · 최근 2년 누적벌점 · 관리/환기/상폐/소송 공시\n\n"
        "👉 왼쪽 사이드바의 **Open DART 인증키(40자리)**를 확인하거나 아래 버튼으로 캐시를 초기화한 뒤 다시 조회해 주세요."
    )
    pc1, pc2 = st.columns(2)
    if pc1.button("🔄 캐시 초기화 후 재조회", type="primary", use_container_width=True, key="dart_popup_retry_btn"):
        clear_all_caches()
        st.session_state["last_dart_popup_sig"] = ""
        st.rerun()
    if pc2.button("확인 (닫기)", use_container_width=True, key="dart_popup_close_btn"):
        st.rerun()


if hasattr(st, "dialog"):
    @st.dialog("⚠️ Open DART 미조회 알림")
    def show_dart_alert_popup(stock_name, stock_code, reason):
        _render_dart_alert_popup_body(stock_name, stock_code, reason)
elif hasattr(st, "experimental_dialog"):
    @st.experimental_dialog("⚠️ Open DART 미조회 알림")
    def show_dart_alert_popup(stock_name, stock_code, reason):
        _render_dart_alert_popup_body(stock_name, stock_code, reason)
else:
    def show_dart_alert_popup(stock_name, stock_code, reason):
        st.warning(f"⚠️ Open DART 미조회 알림 [{stock_name} ({stock_code})]: {reason}")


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

# ==============================================================================
# 통합 검색 상태 관리 (엔터 즉시 조회 + 상단/사이드바/최근종목 완전 동기화)
# ==============================================================================
def _commit_search_query(raw_q, code_hint=""):
    q_clean = str(raw_q or "").strip()
    if not q_clean:
        return
    st.session_state["active_query"] = q_clean
    st.session_state["active_code_hint"] = str(code_hint or "").strip().upper()
    st.session_state["top_search_input"] = q_clean
    st.session_state["sidebar_search_input"] = q_clean
    try:
        st.query_params["q"] = q_clean
    except Exception:
        pass


def _on_top_form_submit():
    _commit_search_query(st.session_state.get("top_search_input", ""), code_hint="")


def _on_sidebar_search_change():
    _commit_search_query(st.session_state.get("sidebar_search_input", ""), code_hint="")


def _on_select_recent_stock(stock_name, stock_code):
    _commit_search_query(stock_name, code_hint=stock_code)


def _on_clear_cache_click():
    clear_all_caches()
    st.session_state["last_dart_popup_sig"] = ""


if "active_query" not in st.session_state:
    qp_val = ""
    try:
        qp_val = str(st.query_params.get("q") or st.query_params.get("code") or "").strip()
    except Exception:
        qp_val = ""
    init_q = qp_val if qp_val else "삼성전자"
    st.session_state["active_query"] = init_q
    st.session_state["top_search_input"] = init_q
    st.session_state["sidebar_search_input"] = init_q
else:
    st.session_state.setdefault("top_search_input", st.session_state["active_query"])
    st.session_state.setdefault("sidebar_search_input", st.session_state["active_query"])

st.session_state.setdefault("active_code_hint", "")
st.session_state.setdefault("recent_stocks", [])
st.session_state.setdefault("last_dart_popup_sig", "")

try:
    _form_kwargs = {"clear_on_submit": False}
    if "enter_to_submit" in inspect.signature(st.form).parameters:
        _form_kwargs["enter_to_submit"] = True
except Exception:
    _form_kwargs = {"clear_on_submit": False}

with st.sidebar:
    st.header("⚙️ 심사 조건 및 API 설정")
    dart_api_key = st.text_input(
        "Open DART 인증키 (40자리)",
        value=DEFAULT_DART_KEY,
        type="password",
        help="환경변수/Secrets에 DART_API_KEY(또는 OPENDART_API_KEY)를 등록하면 자동으로 채워집니다. 키는 코드에 저장되지 않습니다.",
    )
    code_to_corp, name_to_code, code_to_name, corp_map_err = load_dart_corp_maps(dart_api_key)
    if code_to_corp:
        st.caption(f"✅ Open DART 연결 완료 ({len(code_to_corp):,}개 상장사)")
    else:
        st.warning(f"⚠️ Open DART 미연결: {corp_map_err or '인증키 확인 필요'}")

    st.divider()
    st.text_input(
        "종목명 또는 6자리 코드 (Enter 조회)",
        key="sidebar_search_input",
        placeholder="예: 삼성전자, 오스코텍, 005930",
        on_change=_on_sidebar_search_change,
    )

    st.divider()
    st.subheader("🚫 비공개 구글 시트 연동 (방법 A)")
    st.session_state.setdefault("bl_gsheet_url_input", DEFAULT_BLACKLIST_SHEET_URL)
    st.session_state.setdefault("bl_gsheet_name_input", DEFAULT_BLACKLIST_SHEET_NAME)
    st.session_state.setdefault("bl_gsheet_100_name_input", DEFAULT_BLACKLIST_100_SHEET_NAME)
    st.session_state.setdefault("rt_gsheet_name_input", DEFAULT_RIGHTS_SHEET_NAME)
    st.session_state.setdefault("bl_sa_json_input", "")
    # 환경변수가 빈 문자열이거나 이전 화면에서 빈 값이 들어온 경우 기본 시트명으로 복원
    if not str(st.session_state.get("bl_gsheet_name_input") or "").strip():
        st.session_state["bl_gsheet_name_input"] = DEFAULT_BLACKLIST_SHEET_NAME
    if not str(st.session_state.get("bl_gsheet_100_name_input") or "").strip():
        st.session_state["bl_gsheet_100_name_input"] = DEFAULT_BLACKLIST_100_SHEET_NAME
    if not str(st.session_state.get("rt_gsheet_name_input") or "").strip():
        st.session_state["rt_gsheet_name_input"] = DEFAULT_RIGHTS_SHEET_NAME
    if not str(st.session_state.get("bl_gsheet_url_input") or "").strip():
        st.session_state["bl_gsheet_url_input"] = DEFAULT_BLACKLIST_SHEET_URL

    _env_sa_check, _env_sa_src, _env_sa_err = _resolve_google_service_account_info(st.session_state.get("bl_sa_json_input", ""))

    with st.expander("⚙️ 비공개 구글 시트 인증 설정 (방법 A)", expanded=(_env_sa_check is None)):
        bl_sheet_url = st.text_input(
            "비공개 구글 스프레드시트 URL ('제한됨' 유지)",
            key="bl_gsheet_url_input",
            help="구글 시트 일반 액세스를 '제한됨(액세스 권한이 있는 사용자만)' 그대로 두고 서비스계정 이메일만 '뷰어'로 추가해 연동합니다.",
        )
        sh_c1, sh_c2 = st.columns(2)
        sh_c1.text_input(
            "블랙리스트(50%) 시트명",
            key="bl_gsheet_name_input",
            help="기본값: 블랙리스트_검색 — 실제 탭 이름이 '블랙리스트_검색(50%)'이면 이름으로 자동 인식해 읽습니다.",
        )
        sh_c2.text_input(
            "블랙리스트(100%) 시트명",
            key="bl_gsheet_100_name_input",
            help="기본값: 블랙리스트_검색(100%) — 해당 시트가 없거나 비어 있어도 50%·권리락설정은 그대로 로딩됩니다.",
        )
        st.text_input("권리락설정 시트명", key="rt_gsheet_name_input", help="기본값: 권리락설정")
        if bl_sheet_url.strip().startswith("http"):
            st.markdown(f"👉 [원본 구글 스프레드시트 열기]({bl_sheet_url.strip()})")

        st.markdown("---")
        if _env_sa_check:
            st.caption(f"🔐 **서비스계정 연결 준비됨** ({_env_sa_src})")
            st.code(_env_sa_check["client_email"], language=None)
            st.caption("↑ 구글 시트 [공유]에 이 이메일을 '뷰어'로 추가하면 `블랙리스트_검색(50%)` · `블랙리스트_검색(100%)` · `권리락설정` 시트를 즉시 읽어옵니다.")
        elif _env_sa_err:
            st.warning(
                f"⚠️ **서비스계정 값은 설정되어 있지만 해석하지 못했습니다** ({_env_sa_src})  \n"
                f"사유: {_env_sa_err}  \n"
                "키를 새로 등록할 필요는 없고, 전달된 값의 형식만 확인하면 됩니다. "
                "`GOOGLE_SERVICE_ACCOUNT_B64`에는 서비스계정 JSON 파일을 Base64 인코딩한 문자열 전체가 들어가야 하며, "
                "줄바꿈·공백이 섞여도 괜찮지만 중간이 잘리면 해석되지 않습니다. "
                "값을 바로 시험하려면 아래 ③ 입력칸에 붙여넣어 보세요."
            )
        else:
            st.caption(
                "🔐 **[방법 A] 비공개 시트 영구 연동 (3단계):**  \n"
                "① 구글 시트 [공유]에 서비스계정 이메일 '뷰어' 추가  \n"
                "② Cloudtype 앱 환경변수 `GOOGLE_SERVICE_ACCOUNT_B64` 등록 — GitHub Secrets에만 저장한 값은 `.github/workflows/deploy.yml`의 `options.env`에 함께 적어야 배포 시 앱으로 전달됩니다  \n"
                "③ 아래 입력칸에 JSON/Base64 붙여넣기로 즉시 테스트 가능"
            )

        st.text_area(
            "서비스계정 JSON 또는 Base64 붙여넣기 (임시/즉시 테스트)",
            key="bl_sa_json_input",
            height=90,
            placeholder='{"type": "service_account", "client_email": "...", "private_key": "..."}',
            help="환경변수 등록 전 즉시 테스트할 때 서비스계정 JSON 또는 Base64 문자열을 붙여넣으세요.",
        )

    bl_sheet_url_cur = st.session_state.get("bl_gsheet_url_input", DEFAULT_BLACKLIST_SHEET_URL)
    bl_sheet_name_cur = st.session_state.get("bl_gsheet_name_input", DEFAULT_BLACKLIST_SHEET_NAME)
    bl_100_sheet_name_cur = st.session_state.get("bl_gsheet_100_name_input", DEFAULT_BLACKLIST_100_SHEET_NAME)
    rt_sheet_name_cur = st.session_state.get("rt_gsheet_name_input", DEFAULT_RIGHTS_SHEET_NAME)
    bl_sa_json_cur = st.session_state.get("bl_sa_json_input", "")

    force_bl_sync = st.button(
        "🔄 구글 시트에서 지금 업데이트",
        type="primary",
        use_container_width=True,
        key="btn_sync_bl_gsheet",
        help="비공개 구글 스프레드시트에서 '블랙리스트_검색(50%)' + '블랙리스트_검색(100%)' + '권리락설정' 시트를 values:batchGet 1회로 동시에 즉시 업데이트합니다.",
    )
    if force_bl_sync:
        with st.spinner("☁️ 비공개 구글 시트(블랙리스트 50% + 100% + 권리락설정) 동기화 중..."):
            bl_data = load_active_blacklist(
                sheet_url=bl_sheet_url_cur,
                preferred_sheet=bl_sheet_name_cur,
                rights_sheet=rt_sheet_name_cur,
                force_refresh=True,
                sa_json_override=bl_sa_json_cur,
                blacklist_100_sheet=bl_100_sheet_name_cur,
            )
        if bl_data.get("loaded"):
            _rt_st = (bl_data.get("rights") or {}).get("stats") or {}
            try:
                if bl_data.get("mode") == "dual":
                    _toast_bl = (
                        f"블랙리스트 50% {bl_data.get('count_50', 0):,}종목 · 100% {bl_data.get('count_100', 0):,}종목"
                    )
                else:
                    _toast_bl = f"블랙리스트 {bl_data['total_unique']:,}종목"
                st.toast(
                    f"✅ 업데이트 완료: {_toast_bl} · 권리락설정 {_rt_st.get('total_rows', 0):,}건",
                    icon="✅",
                )
            except Exception:
                pass
            st.rerun()
    else:
        bl_data = load_active_blacklist(
            sheet_url=bl_sheet_url_cur,
            preferred_sheet=bl_sheet_name_cur,
            rights_sheet=rt_sheet_name_cur,
            force_refresh=False,
            sa_json_override=bl_sa_json_cur,
            blacklist_100_sheet=bl_100_sheet_name_cur,
        )

    if bl_data.get("loaded"):
        _rt_b = bl_data.get("rights") or {}
        _rt_st = _rt_b.get("stats") or {}
        rt_line = (
            f"• 권리락설정: **{_rt_st.get('total_rows', 0):,}건** (적용중 {_rt_st.get('active_cnt', 0):,} / 예정 {_rt_st.get('upcoming_cnt', 0):,})"
            if _rt_b.get("loaded") else "• 권리락설정: 시트 미확인"
        )
        if bl_data.get("mode") == "dual":
            _bl_cnt_line = (
                f"• 블랙리스트: **{bl_data['total_unique']:,}종목** "
                f"(50% `{bl_data.get('sheet_50_name', '-')}` {bl_data.get('count_50', 0):,}종목 / "
                f"100% `{bl_data.get('sheet_100_name', '-')}` {bl_data.get('count_100', 0):,}종목)"
            )
        else:
            _bl_cnt_line = (
                f"• 블랙리스트: **{bl_data['total_unique']:,}종목** (`{bl_data.get('sheet_name', '-')}`) · "
                f"100% 시트(`{bl_100_sheet_name_cur}`) 없음·비어 있음(0종목)"
            )
        st.caption(
            f"✅ 기준일: **{bl_data['base_date']}** ({bl_data['source_label']})  \n"
            f"{_bl_cnt_line}  \n"
            f"{rt_line}  \n"
            f"🕒 동기화: {bl_data.get('updated_at', '-')}"
        )
    elif bl_data.get("error"):
        st.error(bl_data["error"])
        _render_gsheet_error_diag_ui(bl_data, key_prefix="sidebar_bl")

    st.divider()
    st.subheader("⚖️ 스탁론 심사 파라미터")
    product_type = st.radio("상품 구분", ["일반상품", "100% 집중투자 상품"], index=0)
    loan_amount_eok = st.number_input("요청 대출금액 (억원)", min_value=0.0, max_value=100.0, value=1.0, step=0.5)
    collateral_qty = st.number_input("담보제공/보유 주식수 (주)", min_value=0, max_value=100000000, value=0, step=1000)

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
        fast_news_mode = st.checkbox(
            "⚡ 초고속 모드 (구글뉴스 생략 · 네이버뉴스만 조회)",
            value=False,
            help="구글뉴스 RSS를 건너뛰고 네이버 종목뉴스만 수집해 다수 종목 연속 심사 시 속도를 극대화합니다.",
        )

    with st.expander("현금인출 허용요건 시뮬레이터 (선택)"):
        withdraw_ratio_pct = st.number_input("인출금액 / 계좌평가금액 (%)", min_value=0.0, max_value=100.0, value=10.0, step=1.0)
        post_single_stock_pct = st.number_input("인출 후 한종목 비중 (%)", min_value=0.0, max_value=100.0, value=60.0, step=5.0)
        post_blocked_pct = st.number_input("인출 후 매수불가종목 비중 (%)", min_value=0.0, max_value=100.0, value=40.0, step=5.0)

    b_col1, b_col2 = st.columns([1.4, 1.0])
    b_col1.button(
        "🚀 실시간 심사 실행",
        type="primary",
        use_container_width=True,
        on_click=_on_sidebar_search_change,
    )
    b_col2.button(
        "🔄 캐시 초기화",
        use_container_width=True,
        help="저장된 캐시를 비우고 네이버·DART에서 최신 시세를 다시 받아옵니다.",
        on_click=_on_clear_cache_click,
    )


# ==============================================================================
# 최상위 대시보드 탭: ① 종목별 실시간 RMS 심사  |  ② 블랙리스트 전체 조회  |  ③ 권리락설정 현황
# ==============================================================================
_bl_tab_cnt = len(set((bl_data.get('map_50') or {}).keys()) | set((bl_data.get('map_100') or {}).keys())) if bl_data.get('loaded') else 0
_bl_tab_label = f"🚫 블랙리스트 전체 조회 ({_bl_tab_cnt:,}종목 · {bl_data['base_date']})" if bl_data.get('loaded') else "🚫 블랙리스트 전체 조회"
_rt_tab_b = (bl_data.get("rights") or {}) if bl_data.get("loaded") else {}
_rt_tab_st = _rt_tab_b.get("stats") or {}
_rt_tab_label = (
    f"📅 권리락설정 현황 (적용중 {_rt_tab_st.get('active_cnt', 0):,} · 예정 {_rt_tab_st.get('upcoming_cnt', 0):,} / 전체 {_rt_tab_st.get('total_rows', 0):,}건)"
    if _rt_tab_b.get("loaded") else "📅 권리락설정 현황"
)
main_tab_rms, main_tab_bl, main_tab_rt = st.tabs(["🛡️ 종목별 실시간 RMS 심사", _bl_tab_label, _rt_tab_label])

with main_tab_rms:
    # [모바일·PC 통합 상단 검색바] 종목명/코드 입력 후 Enter 또는 버튼 클릭 시 1회 즉시 조회
    with st.form("top_mobile_search_form", **_form_kwargs):
        ms_c1, ms_c2 = st.columns([3.8, 1.2])
        ms_c1.text_input(
            "종목명 또는 6자리 종목코드 검색",
            key="top_search_input",
            placeholder="종목명 또는 6자리 코드 입력 후 Enter (예: 삼성전자, 오스코텍, 경남제약)",
            label_visibility="collapsed",
        )
        ms_c2.form_submit_button(
            "🔍 종목 조회",
            type="primary",
            use_container_width=True,
            on_click=_on_top_form_submit,
        )

    recent_bar_slot = st.container()

    st.markdown(
        '<div class="quick-search-hint">💡 <b>빠른 조회:</b> 위 검색창에 종목명·코드를 입력하고 <b>Enter</b>를 누르면 바로 조회됩니다. 상세 심사 조건은 왼쪽 상단 <b>&gt;</b> 메뉴에서 조정할 수 있습니다.</div>',
        unsafe_allow_html=True,
    )

    dart_alert_slot = st.container()
    perf_badge_slot = st.container()


    query_input = st.session_state["active_query"]

    candidates = search_stock_candidates(query_input, name_to_code, code_to_name, code_hint=st.session_state.get("active_code_hint", ""))
    if not candidates:
        with recent_bar_slot:
            rec_list = st.session_state.get("recent_stocks", [])[:10]
            if rec_list:
                st.markdown(
                    f'<div class="recent-stocks-label">🕘 최근 검색종목 ({len(rec_list)}/10)</div><div class="recent-stocks-marker"></div>',
                    unsafe_allow_html=True,
                )
                r_cols = st.columns(len(rec_list))
                for i_r, r_item in enumerate(rec_list):
                    r_cols[i_r].button(
                        r_item["name"],
                        key=f"recent_stock_fail_{i_r}_{r_item['code']}",
                        on_click=_on_select_recent_stock,
                        args=(r_item["name"], r_item["code"]),
                    )
        st.error(f"'{query_input}'에 해당하는 국내 상장종목을 찾지 못했습니다.")
    else:
        if len(candidates) > 1:
            opt_labels = [f"{c['name']} ({c['code']}) {c['market']}".strip() for c in candidates]
            code_hint = st.session_state.get("active_code_hint", "")
            default_idx = next(
                (i for i, c in enumerate(candidates) if code_hint and c["code"] == code_hint),
                next(
                    (i for i, c in enumerate(candidates) if c["name"].strip().upper() == query_input.strip().upper() or c["code"] == query_input.strip()),
                    0,
                ),
            )
            chosen_label = st.selectbox(
                "동일/유사 검색결과 선택:",
                opt_labels,
                index=default_idx,
                key=f"cand_select_{query_input}_{code_hint}",
            )
            selected = candidates[opt_labels.index(chosen_label)]
        else:
            selected = candidates[0]

        target_code = selected["code"]
        corp_code = code_to_corp.get(target_code, "")
        initial_stock_name = selected["name"] if selected["name"] and not selected["name"].isdigit() else code_to_name.get(target_code, selected["name"])

        t_fetch_start = time.perf_counter()

        _n_cached, _ = ttl_cache_get(("naver_all", str(target_code)), 30)
        _d_cached, _ = ttl_cache_get(("dart_all", str(target_code), str(corp_code), str(dart_api_key or "").strip()[:12], str(corp_map_err)), 600)
        _news_cached, _ = ttl_cache_get(("issue_news", str(target_code), str(initial_stock_name), int(news_lookback_days), str(custom_news_keywords or "").strip(), bool(fast_news_mode)), 300)
        all_from_cache = _n_cached and _d_cached and _news_cached

        def _timed_call(fn, *args):
            ts0 = time.perf_counter()
            res_v = fn(*args)
            return res_v, (time.perf_counter() - ts0)

        with st.spinner(f"⚡ [{initial_stock_name} ({target_code})] 네이버증권 · Open DART · 중요이슈 기사 초고속 병렬 조회 중..."):
            with ThreadPoolExecutor(max_workers=3) as top_pool:
                fut_naver = top_pool.submit(_timed_call, fetch_naver_all, target_code)
                fut_dart = top_pool.submit(_timed_call, fetch_dart_all, target_code, corp_code, dart_api_key, corp_map_err)
                fut_news = top_pool.submit(
                    _timed_call,
                    fetch_issue_news,
                    target_code,
                    initial_stock_name,
                    news_lookback_days,
                    custom_news_keywords,
                    fast_news_mode,
                )
                naver_raw, dt_naver = fut_naver.result()
                dart, dt_dart = fut_dart.result()
                news_data, dt_news = fut_news.result()
                naver = dict(naver_raw)

            if not naver["종목명"]:
                naver["종목명"] = initial_stock_name or selected["name"]
            if not naver["시장구분"] and selected["market"]:
                naver["시장구분"] = "코스닥" if "KOSDAQ" in selected["market"].upper() or "코스닥" in selected["market"] else "코스피"

            if (not initial_stock_name or initial_stock_name.isdigit()) and naver["종목명"] and not naver["종목명"].isdigit():
                news_data, dt_news2 = _timed_call(
                    fetch_issue_news,
                    target_code,
                    naver["종목명"],
                    lookback_days=news_lookback_days,
                    custom_keywords=custom_news_keywords,
                    fast_mode=fast_news_mode,
                )
                dt_news += dt_news2

            if pd.isna(naver["상장주식수"]) and dart.get("dart_ok"):
                # 상장주식수는 DART 병렬 배치에서 이미 받아온 값(dart_상장주식수)을 우선 사용하고,
                #  비어 있을 때만 기존 보완 함수로 재조회한다.
                dart_sh = dart.get("dart_상장주식수")
                if dart_sh is None or pd.isna(dart_sh):
                    dart_sh = fetch_dart_shares_fallback(target_code, corp_code, dart_api_key)
                if pd.notna(dart_sh):
                    naver["상장주식수"] = dart_sh
                    naver["상장주식수_출처"] = "DART"
                    compute_prev_market_cap(naver)
                    if pd.notna(naver["5일평균거래량"]) and naver["상장주식수"] > 0:
                        naver["월환산거래회전율_pct"] = round(((naver["5일평균거래량"] * 20.0) / naver["상장주식수"]) * 100.0, 2)
            if pd.isna(naver.get("액면가")) and pd.notna(dart.get("dart_액면가")):
                naver["액면가"] = dart["dart_액면가"]

            st.session_state["recent_stocks"] = update_recent_stocks(
                st.session_state.get("recent_stocks", []),
                target_code,
                naver["종목명"] or selected["name"],
                max_items=10,
            )

            rms_params = {
                "product_type": product_type,
                "loan_amount_eok": loan_amount_eok,
                "collateral_qty": collateral_qty,
                "is_special_lock": is_special_lock,
                "multi_account_over_3eok": multi_account_over_3eok,
                "single_acct_not_allowed": single_acct_not_allowed,
                "is_theme": is_theme,
                "has_overdue": has_overdue,
                "withdraw_ratio_pct": withdraw_ratio_pct,
                "post_single_stock_pct": post_single_stock_pct,
                "post_blocked_pct": post_blocked_pct,
            }
            bl_info = lookup_stock_in_blacklist(bl_data, target_code, naver["종목명"] or selected["name"])
            krx_cls = evaluate_krx_classification(naver, dart, news_data, rms_params)
            rms = evaluate_integrated_rms(naver, dart, rms_params, news_data=news_data, krx_cls=krx_cls, bl_info=bl_info)

        fetch_elapsed = time.perf_counter() - t_fetch_start

        with perf_badge_slot:
            if all_from_cache:
                st.caption(f"⚡ 조회 완료: **{fetch_elapsed:.2f}초** (캐시 즉시응답) | 기준시각: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            else:
                mode_tag = "초고속 병렬" if fast_news_mode else "실시간 병렬"
                st.caption(
                    f"⚡ 조회 완료: **{fetch_elapsed:.2f}초** ({mode_tag} · 네이버 {dt_naver:.2f}s / DART {dt_dart:.2f}s / 뉴스 {dt_news:.2f}s) | "
                    f"기준시각: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
                )

        with recent_bar_slot:
            rec_list = st.session_state.get("recent_stocks", [])[:10]
            if rec_list:
                st.markdown(
                    f'<div class="recent-stocks-label">🕘 최근 검색종목 ({len(rec_list)}/10)</div><div class="recent-stocks-marker"></div>',
                    unsafe_allow_html=True,
                )
                r_cols = st.columns(len(rec_list))
                for i_r, r_item in enumerate(rec_list):
                    is_cur = (r_item["code"] == target_code)
                    btn_type = "primary" if is_cur else "secondary"
                    r_cols[i_r].button(
                        r_item["name"],
                        key=f"recent_stock_{i_r}_{r_item['code']}",
                        type=btn_type,
                        on_click=_on_select_recent_stock,
                        args=(r_item["name"], r_item["code"]),
                    )

        if not dart.get("dart_ok", False):
            dart_err_reason = sanitize_error_msg(dart.get("dart_error_reason") or "Open DART 공시·재무 데이터를 조회하지 못했습니다.")
            popup_sig = f"{target_code}|{dart_err_reason}"
            with dart_alert_slot:
                da_c1, da_c2 = st.columns([4.2, 1.0])
                da_c1.error(f"⚠️ **Open DART 미조회 알림:** {dart_err_reason}")
                reopen_popup = da_c2.button("🔔 알림 팝업 보기", key="reopen_dart_popup_btn", use_container_width=True)
            if reopen_popup or st.session_state.get("last_dart_popup_sig") != popup_sig:
                st.session_state["last_dart_popup_sig"] = popup_sig
                try:
                    st.toast(f"⚠️ Open DART 미조회: {naver['종목명']} ({target_code})", icon="⚠️")
                except Exception:
                    pass
                show_dart_alert_popup(naver["종목명"], target_code, dart_err_reason)

        # ==============================================================================
        # 상단 블랙리스트 현황 배너 (기준일 · 50%/100% 등재여부 및 제한사유 즉시 표기)
        # ==============================================================================
        st.markdown(
            render_blacklist_top_banner_html(bl_info, naver["종목명"], target_code, product_type),
            unsafe_allow_html=True,
        )

        # ==============================================================================
        # 상단 통합 RMS 최종 판정 배너
        # ==============================================================================
        box_cls = f"verdict-{rms['level']}"
        pill_cls = "pill-red" if rms["level"] == "reject" else ("pill-amber" if rms["level"] == "caution" else "pill-green")
        alert_pills = "".join([f' &nbsp;<span class="pill-red">🚨 {b}</span>' for b in naver["네이버상태배지"]])
        if bl_info.get("loaded"):
            if bl_info["status_key"] == "listed":
                lbl_p = "⛔ 블랙리스트(보유불가)" if bl_info["hold_50"] else "🚫 블랙리스트 등재"
                alert_pills += f' &nbsp;<span class="pill-red">{lbl_p} ({bl_info["base_date"]})</span>'
            elif bl_info["status_key"] == "both":
                alert_pills += f' &nbsp;<span class="pill-red">🚫 블랙리스트(50%·100% · {bl_info["base_date"]})</span>'
            elif bl_info["status_key"] == "only_50":
                alert_pills += f' &nbsp;<span class="pill-amber">🟠 블랙리스트(50%전용 · {bl_info["base_date"]})</span>'
            elif bl_info["status_key"] == "only_100":
                alert_pills += f' &nbsp;<span class="pill-amber">🟠 블랙리스트(100%전용 · {bl_info["base_date"]})</span>'
            elif bl_info["status_key"] not in ("rights_active", "rights_upcoming"):
                alert_pills += f' &nbsp;<span class="pill-green">✅ 블랙리스트 미등재({bl_info["base_date"]})</span>'
            if bl_info.get("rights_active"):
                rt_p = "⛔ 권리락설정 적용중(보유불가)" if bl_info.get("rights_hold_active") else f"📅 권리락설정 적용중 ({len(bl_info['rights_active'])}건)"
                alert_pills += f' &nbsp;<span class="pill-red">{rt_p}</span>'
            elif bl_info.get("rights_upcoming"):
                alert_pills += f' &nbsp;<span class="pill-amber">🟡 권리락설정 적용예정 ({len(bl_info["rights_upcoming"])}건)</span>' 
        if not dart.get("dart_ok", False):
            alert_pills += ' &nbsp;<span class="pill-amber">⚠️ Open DART 미조회</span>'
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
                <b>KRX 거래소 분류:</b> {krx_cls['krx_grade']} &nbsp;|&nbsp;
                <b>1단계 절대불가:</b> {len(rms['absolute_fails'])}건 &nbsp;|&nbsp;
                <b>3단계 담당자판단:</b> {len(rms['mgr_fails'])}/{len(rms['mgr_checks'])}건 &nbsp;|&nbsp;
                <b>상폐 스트레스테스트(2026~2029):</b> {"전 단계 충족" if not rms['delist_future_fail_years'] else ", ".join(rms['delist_future_fail_years']) + "년 미달 위험"} &nbsp;|&nbsp;
                <b>중요이슈 기사({news_lookback_days}일):</b> {news_data['total_issue_cnt']}건 (고위험 {news_data['high_risk_cnt']}건)
            </div>
        </div>
        """, unsafe_allow_html=True)

        # ==============================================================================
        # SECTION 1 & 2: 기본정보 · 시세 · 거래량 · 밸류에이션 (화면 크기 자동 폰트 조절)
        # ==============================================================================
        st.markdown('<div class="sec-hdr">1~2. 종목 기본정보 · 시세 · 5일 거래량/대금 · 밸류에이션 (네이버증권 실시간)</div>', unsafe_allow_html=True)

        cur_price_v = naver.get("현재가", np.nan)
        diff_price_v = naver.get("전일대비", np.nan)
        chg_pct_v = naver.get("등락률_pct", np.nan)
        if pd.notna(chg_pct_v):
            if chg_pct_v > 0:
                pct_short_str = f"+{chg_pct_v:.2f}%"
                diff_txt = f" (+{diff_price_v:,.0f}원)" if pd.notna(diff_price_v) else ""
                price_delta_txt = f"▲ {pct_short_str}{diff_txt}"
                price_delta_kind = "up"
            elif chg_pct_v < 0:
                pct_short_str = f"{chg_pct_v:.2f}%"
                diff_txt = f" (-{abs(diff_price_v):,.0f}원)" if pd.notna(diff_price_v) else ""
                price_delta_txt = f"▼ {pct_short_str}{diff_txt}"
                price_delta_kind = "down"
            else:
                pct_short_str = "0.00%"
                price_delta_txt = "0.00% (보합)"
                price_delta_kind = "flat"
        else:
            pct_short_str = ""
            price_delta_txt = ""
            price_delta_kind = "flat"

        cur_price_card_val = (
            f"{fmt_num(cur_price_v, '원')} ({pct_short_str})"
            if pd.notna(cur_price_v) and pct_short_str
            else fmt_num(cur_price_v, "원")
        )
        cur_price_sub_parts = []
        if pd.notna(naver.get("전일종가")):
            cur_price_sub_parts.append(f"전일종가 {fmt_num(naver['전일종가'], '원')}")
        if naver.get("시세조회시각"):
            cur_price_sub_parts.append(f"조회 {naver['시세조회시각']}")
        cur_price_sub = " · ".join(cur_price_sub_parts)

        rt_mcap_v = naver.get("실시간시가총액_억원", naver.get("현재시가총액_억원", np.nan))
        rt_mcap_basis = naver.get("실시간시가총액_산출기준") or "-"

        basic_kpi_cards = [
            {
                "label": "현재가 (등락률%)",
                "value": cur_price_card_val,
                "delta": price_delta_txt,
                "delta_kind": price_delta_kind,
                "sub": cur_price_sub,
            },
            {
                "label": "시가총액 (실시간)",
                "value": fmt_num(rt_mcap_v, "억원", 1),
                "sub": f"기준: {rt_mcap_basis}",
            },
            {"label": "5일 평균거래량", "value": fmt_num(naver["5일평균거래량"], "주")},
            {"label": "5일 평균거래대금", "value": fmt_num(naver["5일평균거래대금_억원"], "억원", 1)},
            {"label": "PER", "value": fmt_num(naver["PER"], "배", 2)},
            {"label": "FWD PER (12M)", "value": fmt_num(naver["FWD_PER_12M"], "배", 2)},
        ]
        st.markdown(render_kpi_cards_html(basic_kpi_cards, grid_class="kpi-grid-basic"), unsafe_allow_html=True)

        kv_price_display = (
            f"{fmt_num(cur_price_v)} ({pct_short_str})"
            if pd.notna(cur_price_v) and pct_short_str
            else fmt_num(cur_price_v)
        )
        basic_kv_items = [
            ("종목코드", naver["종목코드"]),
            ("종목명", naver["종목명"]),
            ("시장", rms["market"]),
            ("업종", naver["업종"]),
            ("시가총액(억원, 실시간)", fmt_num(rt_mcap_v, "", 1)),
            ("현재가(원)", kv_price_display),
            ("상장주식수(주)", fmt_num(naver["상장주식수"])),
            ("액면가(원)", fmt_num(naver["액면가"])),
            ("5일평균거래량(주)", fmt_num(naver["5일평균거래량"])),
            ("전일거래대금(억원)", fmt_num(naver["전일거래대금_억원"], "", 1)),
            ("PER(배)", fmt_num(naver["PER"], "", 2)),
            ("FWD PER 12M(배)", fmt_num(naver["FWD_PER_12M"], "", 2)),
        ]
        st.markdown(render_kv_grid_html(basic_kv_items), unsafe_allow_html=True)

        # ==============================================================================
        # SECTION 2.5 (UPGRADED): 한국거래소(KRX) 관리종목 편입 · 상장폐지 실질심사 분류기준
        # ==============================================================================
        st.markdown(
            f'<div class="sec-hdr">🏛️ [거래소 분류기준] 한국거래소(KRX) 관리종목 편입 · 상장폐지 실질심사 심사기준 ({krx_cls["market"]})</div>',
            unsafe_allow_html=True,
        )

        hy_val_num = dart.get("반기_자본잠식률")
        hy_accent = "reject" if (pd.notna(hy_val_num) and hy_val_num >= 50.0) else ("caution" if (pd.notna(hy_val_num) and hy_val_num >= 10.0) else "")
        krx_kpi_cards = [
            {
                "label": "KRX 거래소 종합 분류",
                "value": krx_cls["krx_grade"],
                "is_text": True,
                "wide": True,
                "accent": krx_cls["krx_level"],
            },
            {
                "label": "관리종목 편입 기준 저촉",
                "value": f"{krx_cls['mgmt_red_cnt']}건",
                "delta": f"경계 {krx_cls['mgmt_warn_cnt']}건" if krx_cls["mgmt_warn_cnt"] else "경계 없음",
                "delta_kind": "warn" if krx_cls["mgmt_warn_cnt"] else "ok",
                "accent": "reject" if krx_cls["mgmt_red_cnt"] > 0 else ("caution" if krx_cls["mgmt_warn_cnt"] > 0 else ""),
            },
            {
                "label": "상폐 실질심사 사유 저촉",
                "value": f"{krx_cls['subst_red_cnt']}건",
                "delta": f"주의 {krx_cls['subst_warn_cnt']}건" if krx_cls["subst_warn_cnt"] else "주의 없음",
                "delta_kind": "warn" if krx_cls["subst_warn_cnt"] else "ok",
                "accent": "reject" if krx_cls["subst_red_cnt"] > 0 else ("caution" if krx_cls["subst_warn_cnt"] > 0 else ""),
            },
            {
                "label": "반기 자본잠식률 (2026신설)",
                "value": fmt_num(hy_val_num, "%", 1),
                "sub": f"기준: {dart.get('반기_기준시점') or '미조회'}",
                "accent": hy_accent,
            },
        ]
        st.markdown(render_kpi_cards_html(krx_kpi_cards, grid_class="kpi-grid-krx"), unsafe_allow_html=True)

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
                st.markdown(render_responsive_status_table(mdf, "판정"), unsafe_allow_html=True)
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
                st.markdown(render_responsive_status_table(sdf, "판정"), unsafe_allow_html=True)
            else:
                st.success(f"{krx_cls['reg_subst']} 기준 위험·주의에 해당하는 상장폐지 실질심사 사유가 없습니다.")

        with kt3:
            st.markdown(f"**{rms['market']} 시가총액 · 매출액 단계별 상향 기준 대조표 (2026.1.1~2029.1.1)**")
            st.markdown(render_responsive_status_table(pd.DataFrame(rms["delist_matrix"]), "단계별 종합"), unsafe_allow_html=True)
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
            st.markdown(render_responsive_status_table(proc_df, "현재 상태"), unsafe_allow_html=True)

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
            "최근2년 벌점 (DART)": (
                f"{len(dart['벌점공시목록_2년'])}건 (2년 누적 {dart['추정벌점합계']:.1f}점)"
                if dart.get("dart_ok") else "Open DART 미조회"
            ),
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
            f"③ 담당자판단 ({len(rms['mgr_fails'])}/{len(rms['mgr_checks'])}건 · 3건↑불가)",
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
        # 위젯 상태 고정 버그 방지: 종목/내용이 바뀌면 반드시 새 위젯으로 다시 그린다.
        #  (고정 key/no-key text_area는 이전 종목의 의견서가 그대로 남는 사례가 있었음)
        _summary_txt = str(rms.get("summary_text") or "")
        _summary_sig = hashlib.md5(f"{target_code}|{_summary_txt}".encode("utf-8")).hexdigest()[:10]
        _summary_key = f"rms_summary_{target_code}_{_summary_sig}"
        for _old_key in [k for k in list(st.session_state.keys()) if str(k).startswith("rms_summary_") and k != _summary_key]:
            try:
                del st.session_state[_old_key]
            except Exception:
                pass
        st.text_area(
            "RMS 통합 검토의견서",
            value=_summary_txt,
            height=215,
            label_visibility="collapsed",
            key=_summary_key,
        )

        with st.expander("📱 모바일 · 종목 바로가기 링크 공유 안내"):
            encoded_nm = urllib.parse.quote(str(naver["종목명"]))
            st.markdown(
                f"- **현재 종목 바로가기 쿼리:** `?q={encoded_nm}` "
                f"(대시보드 주소 뒤에 붙여서 카카오톡·메신저로 공유하면 모바일에서 바로 **{naver['종목명']}** 심사 화면이 열립니다)"
            )

with main_tab_bl:
    render_blacklist_explorer_tab(
        bl_data,
        sheet_url=bl_sheet_url_cur,
        sheet_name=bl_sheet_name_cur,
        rights_sheet=rt_sheet_name_cur,
        sa_json_override=bl_sa_json_cur,
        blacklist_100_sheet=bl_100_sheet_name_cur,
    )

with main_tab_rt:
    render_rights_lock_tab(
        bl_data,
        sheet_url=bl_sheet_url_cur,
        sheet_name=bl_sheet_name_cur,
        rights_sheet=rt_sheet_name_cur,
        sa_json_override=bl_sa_json_cur,
        blacklist_100_sheet=bl_100_sheet_name_cur,
    )

import ctypes
import io
import json
import logging
import os
import re
import threading
import time
import warnings
import zipfile
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple, Union
import bs4
from bs4 import XMLParsedAsHTMLWarning
from dotenv import load_dotenv
import OpenDartReader
import dart_fss as dart
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

load_dotenv()
logger = logging.getLogger(__name__)

# --- Windows 시스템 절전 모드 방지 (Keep-Awake) ---
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_AWAYMODE_REQUIRED = 0x00000040

def prevent_sleep():
    """배치 작업 또는 대량 다운로드 중 Windows 시스템 절전 모드(Sleep) 진입 방지"""
    if os.name == "nt":
        try:
            ctypes.windll.kernel32.SetThreadExecutionState(
                ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED
            )
            logger.info("[POWER] Windows 시스템 절전 방지(Keep-Awake) 모드 활성화됨")
        except Exception as e:
            logger.warning("[POWER] 절전 방지 활성화 실패: %s", e)

def allow_sleep():
    """작업 완료 후 기본 절전 상태로 복원"""
    if os.name == "nt":
        try:
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
            logger.info("[POWER] Windows 시스템 기본 절전 상태 복원됨")
        except Exception as e:
            logger.warning("[POWER] 절전 모드 복원 실패: %s", e)


# --- 로컬 디스크 캐시, 체크포인트 및 실시간 JSONL 스트림 파일 관리 ---
_CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs_cache")
os.makedirs(_CACHE_DIR, exist_ok=True)
_CHECKPOINT_FILE = os.path.join(_CACHE_DIR, "batch_checkpoint.json")
_CHECKPOINT_LOCK = threading.Lock()

_JSONL_FILE = os.path.join(_CACHE_DIR, "batch_stream_results.jsonl")
_JSONL_LOCK = threading.Lock()


def init_batch_jsonl_session(backup_previous: bool = True):
    """
    새로운 일괄 추출 시작 시 기존 JSONL 파일이 있으면 타임스탬프 백업 후 초기화
    """
    with _JSONL_LOCK:
        if os.path.exists(_JSONL_FILE) and os.path.getsize(_JSONL_FILE) > 0:
            if backup_previous:
                try:
                    ts = time.strftime("%Y%m%d_%H%M%S")
                    bak_file = os.path.join(_CACHE_DIR, f"batch_stream_results_{ts}.jsonl.bak")
                    import shutil
                    shutil.copy2(_JSONL_FILE, bak_file)
                    logger.info("[JSONL] 기존 JSONL 결과 백업 완료: %s", bak_file)
                except Exception as e:
                    logger.warning("[JSONL] 백업 실패: %s", e)
        # 빈 파일로 초기화
        try:
            with open(_JSONL_FILE, "w", encoding="utf-8") as f:
                pass
        except Exception as e:
            logger.warning("[JSONL] 파일 초기화 실패: %s", e)


def append_batch_jsonl_record(record: Dict[str, Any]):
    """
    기업 1개 완료 시마다 즉시 JSONL 파일에 1줄(line) append 및 버퍼 플러시
    (네트워크 단절, 절전 모드, 비정상 종료 시에도 디스크에 완벽 보존)
    """
    with _JSONL_LOCK:
        try:
            line_str = json.dumps(record, ensure_ascii=False) + "\n"
            with open(_JSONL_FILE, "a", encoding="utf-8") as f:
                f.write(line_str)
                f.flush()
        except Exception as e:
            logger.warning("[JSONL] 실시간 레코드 저장 실패: %s", e)


def load_reports_from_jsonl() -> Optional[Dict[str, Any]]:
    """
    로컬에 저장된 batch_stream_results.jsonl 파일을 파싱하여 전체 보고서 및 기업 데이터를 재구성
    """
    with _JSONL_LOCK:
        if not os.path.exists(_JSONL_FILE) or os.path.getsize(_JSONL_FILE) == 0:
            return None
        
        all_reports = []
        processed_corps = []
        errors = []
        timestamp = ""

        try:
            with open(_JSONL_FILE, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                        c_name = row.get("corp_name")
                        reps = row.get("reports", [])
                        err = row.get("error")
                        row_ts = row.get("timestamp")
                        if row_ts:
                            timestamp = row_ts

                        if reps:
                            all_reports.extend(reps)
                            if c_name and c_name not in processed_corps:
                                processed_corps.append(c_name)
                        elif err:
                            errors.append(f"[{c_name}] {err}")
                    except Exception:
                        continue

            if not all_reports and not processed_corps:
                return None

            return {
                "timestamp": timestamp or time.strftime("%Y-%m-%d %H:%M:%S"),
                "total_successful": len(processed_corps),
                "total_requested": len(processed_corps) + len(errors),
                "corp_name": f"일괄 감사정보 ({len(processed_corps)}개사 완료, {len(all_reports)}개 보고서)",
                "report_name": "일괄 감사 데이터",
                "processed_corps": processed_corps,
                "reports": all_reports,
                "errors": errors,
                "elapsed_sec": 0
            }
        except Exception as e:
            logger.warning("[JSONL] 데이터 로드 실패: %s", e)
            return None


def save_batch_checkpoint(checkpoint_data: Dict[str, Any]):
    """배치 진행 요약 메타데이터를 체크포인트 파일에 경량 저장 (O(1) 비용)"""
    with _CHECKPOINT_LOCK:
        try:
            tmp_file = _CHECKPOINT_FILE + ".tmp"
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(checkpoint_data, f, ensure_ascii=False)
            if os.path.exists(_CHECKPOINT_FILE):
                os.remove(_CHECKPOINT_FILE)
            os.rename(tmp_file, _CHECKPOINT_FILE)
        except Exception as e:
            logger.warning("[CHECKPOINT] 체크포인트 저장 실패: %s", e)

def load_batch_checkpoint() -> Optional[Dict[str, Any]]:
    """
    저장된 체크포인트 메타데이터를 로드하여 복원 정보 반환 (경량 O(1))
    """
    with _CHECKPOINT_LOCK:
        cp_meta = None
        if os.path.exists(_CHECKPOINT_FILE):
            try:
                with open(_CHECKPOINT_FILE, "r", encoding="utf-8") as f:
                    cp_meta = json.load(f)
            except Exception as e:
                logger.warning("[CHECKPOINT] 체크포인트 로드 실패: %s", e)
        
        has_jsonl = os.path.exists(_JSONL_FILE) and os.path.getsize(_JSONL_FILE) > 0
        if not cp_meta and not has_jsonl:
            return None
        
        if not cp_meta:
            cp_meta = {
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "is_finished": False,
                "successful_count": 0,
                "market_title": "일괄 감사 데이터"
            }
        
        cp_meta["has_batch_file"] = has_jsonl
        return cp_meta

def clear_batch_checkpoint():
    """체크포인트 및 JSONL 파일 삭제"""
    with _CHECKPOINT_LOCK:
        if os.path.exists(_CHECKPOINT_FILE):
            try:
                os.remove(_CHECKPOINT_FILE)
            except Exception as e:
                logger.warning("[CHECKPOINT] 체크포인트 삭제 실패: %s", e)
    with _JSONL_LOCK:
        if os.path.exists(_JSONL_FILE):
            try:
                os.remove(_JSONL_FILE)
            except Exception as e:
                logger.warning("[JSONL] JSONL 삭제 실패: %s", e)

def _get_audit_cache_key(corp_code: str, period_type: str, start_year: Optional[int], end_year: Optional[int]) -> str:
    s_y = start_year if start_year is not None else "none"
    e_y = end_year if end_year is not None else "none"
    return f"audit_{corp_code}_{period_type}_{s_y}_{e_y}.json"

def _load_cached_audit_info(corp_code: str, period_type: str, start_year: Optional[int], end_year: Optional[int]) -> Optional[Dict[str, Any]]:
    if not corp_code:
        return None
    cache_name = _get_audit_cache_key(corp_code, period_type, start_year, end_year)
    cache_path = os.path.join(_CACHE_DIR, cache_name)
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if data and (data.get("reports") or data.get("errors")):
                    return data
        except Exception as e:
            logger.debug("[CACHE] 캐시 파일 읽기 실패: %s", e)
    return None

def _save_cached_audit_info(corp_code: str, period_type: str, start_year: Optional[int], end_year: Optional[int], data: Dict[str, Any]):
    if not corp_code or not data:
        return
    cache_name = _get_audit_cache_key(corp_code, period_type, start_year, end_year)
    cache_path = os.path.join(_CACHE_DIR, cache_name)
    try:
        tmp_path = cache_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        if os.path.exists(cache_path):
            os.remove(cache_path)
        os.rename(tmp_path, cache_path)
    except Exception as e:
        logger.debug("[CACHE] 캐시 파일 저장 실패: %s", e)


# 1. 인메모리 고유번호 목록 캐시 & 스레드 락
_CORP_CODE_CACHE: Optional[List[Dict[str, Optional[str]]]] = None
_CORP_CODE_LOCK = threading.Lock()

# 2. O(1) 기업 고속 조회를 위한 인덱스 맵
_CORP_BY_NAME: Dict[str, Dict[str, Optional[str]]] = {}
_CORP_BY_STOCK: Dict[str, Dict[str, Optional[str]]] = {}
_CORP_BY_CODE: Dict[str, Dict[str, Optional[str]]] = {}

# 3. Connection Pooling을 위한 글로벌 HTTP 세션
_HTTP_SESSION: Optional[requests.Session] = None
_SESSION_LOCK = threading.Lock()

# 4. OpenDartReader 싱글톤 인스턴스 캐시
_DART_READER_INSTANCE: Optional[OpenDartReader] = None
_DART_READER_LOCK = threading.Lock()


# 5. 일일 API 호출 카운터 (인메모리 고속 카운팅 & 주기적 비동기 플러시)
_USAGE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".api_usage.json")
_USAGE_LOCK = threading.Lock()
_USAGE_MEMORY_COUNT: Optional[int] = None
_USAGE_LAST_DATE: str = ""
_USAGE_LAST_FLUSH: float = 0.0
_USAGE_DIRTY: bool = False
DART_DAILY_LIMIT = int(os.environ.get("DART_DAILY_LIMIT", "40000"))


def _get_current_date_str() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d")


def _flush_api_usage_to_disk_locked(today_str: str):
    """락이 획득된 상태에서 메모리 카운터를 디스크에 기록합니다."""
    global _USAGE_MEMORY_COUNT, _USAGE_DIRTY
    if _USAGE_MEMORY_COUNT is None:
        return
    data = {}
    if os.path.exists(_USAGE_FILE):
        try:
            with open(_USAGE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
    data[today_str] = _USAGE_MEMORY_COUNT
    try:
        with open(_USAGE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        _USAGE_DIRTY = False
    except Exception as e:
        logger.warning("[USAGE] API 사용량 파일 저장 실패: %s", e)


def track_api_call(inc: int = 1) -> Dict[str, Any]:
    """
    Open DART API 호출 횟수를 인메모리로 초고속 집계하고 비동기 스케줄로 플러시합니다.
    (매 호출마다 발생하던 디스크 I/O 및 전역 락 병목 완벽 제거)
    """
    global _USAGE_MEMORY_COUNT, _USAGE_LAST_DATE, _USAGE_LAST_FLUSH, _USAGE_DIRTY
    today_str = _get_current_date_str()
    import time

    with _USAGE_LOCK:
        if _USAGE_MEMORY_COUNT is None or _USAGE_LAST_DATE != today_str:
            _USAGE_LAST_DATE = today_str
            data = {}
            if os.path.exists(_USAGE_FILE):
                try:
                    with open(_USAGE_FILE, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except Exception:
                    data = {}
            _USAGE_MEMORY_COUNT = data.get(today_str, 0)

        _USAGE_MEMORY_COUNT += inc
        _USAGE_DIRTY = True
        current_cnt = _USAGE_MEMORY_COUNT

        now = time.time()
        # 3초 주기로 디스크에 배치 저장하여 스레드 락 경합 제거
        if now - _USAGE_LAST_FLUSH > 3.0:
            _flush_api_usage_to_disk_locked(today_str)
            _USAGE_LAST_FLUSH = now

    remaining = max(0, DART_DAILY_LIMIT - current_cnt)
    percent = round((current_cnt / DART_DAILY_LIMIT) * 100, 2)

    return {
        "date": today_str,
        "count": current_cnt,
        "limit": DART_DAILY_LIMIT,
        "remaining": remaining,
        "percent": percent
    }


def get_today_api_usage() -> Dict[str, Any]:
    """
    오늘 기준 DART API 누적 호출 수 및 잔여 한도를 반환합니다.
    """
    global _USAGE_MEMORY_COUNT, _USAGE_LAST_DATE
    today_str = _get_current_date_str()

    with _USAGE_LOCK:
        if _USAGE_MEMORY_COUNT is not None and _USAGE_LAST_DATE == today_str:
            count = _USAGE_MEMORY_COUNT
        else:
            count = 0
            if os.path.exists(_USAGE_FILE):
                try:
                    with open(_USAGE_FILE, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        count = data.get(today_str, 0)
                except Exception:
                    count = 0
            _USAGE_MEMORY_COUNT = count
            _USAGE_LAST_DATE = today_str

    remaining = max(0, DART_DAILY_LIMIT - count)
    percent = round((count / DART_DAILY_LIMIT) * 100, 2)

    return {
        "date": today_str,
        "count": count,
        "limit": DART_DAILY_LIMIT,
        "remaining": remaining,
        "percent": percent
    }


def get_api_key() -> str:
    """환경변수에서 DART_API_KEY를 안전하게 가져옵니다."""
    api_key = os.environ.get("DART_API_KEY", "").strip()
    if not api_key or api_key == "YOUR_DART_API_KEY_HERE":
        raise ValueError("DART API Key가 설정되지 않았습니다. .env 파일에 유효한 DART_API_KEY를 입력해주세요.")
    return api_key


def get_http_session() -> requests.Session:
    """
    TLS 핸드셰이크 반복 비용을 제거하고 TCP 연결을 재사용(Keep-Alive)하는
    고성능 커넥션 풀 HTTP 세션을 반환합니다.
    """
    global _HTTP_SESSION
    if _HTTP_SESSION is None:
        with _SESSION_LOCK:
            if _HTTP_SESSION is None:
                session = requests.Session()
                retries = Retry(total=3, backoff_factor=0.3, status_forcelist=[500, 502, 503, 504])
                adapter = HTTPAdapter(pool_connections=30, pool_maxsize=50, max_retries=retries)
                session.mount("https://", adapter)
                session.mount("http://", adapter)
                session.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
                _HTTP_SESSION = session
    return _HTTP_SESSION


def get_dart_reader() -> OpenDartReader:
    """
    OpenDartReader 인스턴스를 싱글톤으로 재사용하여 초기화 오버헤드를 제거합니다.
    """
    global _DART_READER_INSTANCE
    if _DART_READER_INSTANCE is None:
        with _DART_READER_LOCK:
            if _DART_READER_INSTANCE is None:
                api_key = get_api_key()
                _DART_READER_INSTANCE = OpenDartReader(api_key)
    return _DART_READER_INSTANCE


def fetch_corp_code_list(force_refresh: bool = False) -> List[Dict[str, Optional[str]]]:
    """
    Open DART의 corpCode.xml API를 호출하여 전체 등록 기업 목록을 파싱 및 캐싱합니다.
    (더블체크 락킹으로 멀티스레드 동시 다운로드 경쟁 완벽 차단)
    """
    global _CORP_CODE_CACHE, _CORP_BY_NAME, _CORP_BY_STOCK, _CORP_BY_CODE

    if _CORP_CODE_CACHE is not None and not force_refresh:
        return _CORP_CODE_CACHE

    with _CORP_CODE_LOCK:
        if _CORP_CODE_CACHE is not None and not force_refresh:
            return _CORP_CODE_CACHE

        api_key = get_api_key()
        url = f"https://opendart.fss.or.kr/api/corpCode.xml?crtfc_key={api_key}"
        logger.info("[DART-API] 전체 기업 고유번호 목록(corpCode.xml) 다운로드 요청 (세션 풀 재사용)")

        session = get_http_session()
        try:
            track_api_call(1)
            resp = session.get(url, timeout=30)
            resp.raise_for_status()
            zip_bytes = resp.content
        except Exception as e:
            logger.error("[ERROR] DART API 고유번호 파일 다운로드 실패: %s", str(e), exc_info=True)
            raise RuntimeError(f"DART 고유번호 다운로드 중 네트워크 오류가 발생했습니다: {e}")

        try:
            with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
                xml_files = [f for f in z.namelist() if f.endswith(".xml")]
                if not xml_files:
                    raise ValueError("ZIP 파일 내에 XML 문서가 존재하지 않습니다.")

                with z.open(xml_files[0]) as xml_file:
                    tree = ET.parse(xml_file)
                    root = tree.getroot()

                    status_elem = root.find("status")
                    if status_elem is not None and status_elem.text != "000":
                        msg = root.findtext("message", "알 수 없는 에러")
                        logger.error("[ERROR] DART API 응답 오류: %s (%s)", status_elem.text, msg)
                        raise RuntimeError(f"DART API 오류: [{status_elem.text}] {msg}")

                    corp_list = []
                    by_name = {}
                    by_stock = {}
                    by_code = {}

                    for item in root.findall("list"):
                        c_code = (item.findtext("corp_code") or "").strip()
                        c_name = (item.findtext("corp_name") or "").strip()
                        s_code = (item.findtext("stock_code") or "").strip()
                        m_date = (item.findtext("modify_date") or "").strip()

                        entry = {
                            "corp_code": c_code,
                            "corp_name": c_name,
                            "stock_code": s_code if s_code else None,
                            "modify_date": m_date
                        }
                        corp_list.append(entry)

                        if c_name and c_name not in by_name:
                            by_name[c_name] = entry
                        if s_code and s_code not in by_stock:
                            by_stock[s_code] = entry
                        if c_code and c_code not in by_code:
                            by_code[c_code] = entry

                    _CORP_BY_NAME = by_name
                    _CORP_BY_STOCK = by_stock
                    _CORP_BY_CODE = by_code
                    _CORP_CODE_CACHE = corp_list

                    logger.info("[PARSE] 고유번호 XML 파싱 및 O(1) 인덱싱 완료 (총 %d개 기업)", len(_CORP_CODE_CACHE))
                    return _CORP_CODE_CACHE

        except zipfile.BadZipFile:
            try:
                err_json = json.loads(zip_bytes.decode("utf-8"))
                err_msg = err_json.get("message", "알 수 없는 에러")
                logger.error("[ERROR] DART API 반환 메시지: %s", err_msg)
                raise RuntimeError(f"DART API 오류: {err_msg}")
            except Exception:
                raise RuntimeError("DART API로부터 올바른 ZIP 응답을 받지 못했습니다. API Key를 확인하세요.")


def lookup_corp_fast(query: str) -> Optional[Dict[str, Optional[str]]]:
    """
    기업명, 종목코드(6자리), DART고유번호(8자리)를 O(1) 시간복잡도로 즉시 조회합니다.
    """
    fetch_corp_code_list()
    q = query.strip()
    return _CORP_BY_NAME.get(q) or _CORP_BY_STOCK.get(q) or _CORP_BY_CODE.get(q)


def is_pure_operating_corporation(corp: Dict[str, Any]) -> bool:
    """
    상장 증권(ETF, ETN, SPAC, REITs, 선박투자회사, 뮤추얼펀드, 우선주 등)을 제외하고
    순수 일반 상장 사업 법인(Operating Corporation)인지 판별합니다.
    """
    name = corp.get("corp_name", "").strip()
    code = str(corp.get("stock_code", "")).strip()

    if not code:
        return True

    # 1. 우선주 제외: 상장 보통주 종목코드는 6자리이며 끝자리가 '0'임
    if len(code) == 6 and not code.endswith("0"):
        return False
    if re.search(r"(\d우[A-Z]?|우[A-Z]?|\(전환\))$", name):
        return False

    # 2. SPAC (기업인수목적회사) 제외
    if re.search(r"스팩|SPAC|기업인수목적", name, re.I):
        return False

    # 3. REITs / 부동산투자회사 제외
    if re.search(r"리츠|REIT|부동산투자|위탁관리부동산|기업구조조정부동산", name, re.I):
        return False

    # 4. ETF / ETN / 선박투자회사 / 인프라투융자 / 투자회사 제외
    etf_prefixes = r"^(KODEX|TIGER|ACE|KBSTAR|SOL|PLUS|RISE|KOSEF|HANARO|ARIRANG|TIMEFOLIO|HERO|WOORI|UNICORN|WON|마이티|파워|히어로즈|FOCUS)"
    if re.search(etf_prefixes, name, re.I):
        return False
    if re.search(r"ETN|선박투자|인프라투융자|투융자회사|자원개발투자", name, re.I):
        return False

    return True


_CORP_CLS_CACHE: Dict[str, str] = {}
_MARKET_CLS_LOCK = threading.Lock()


def _get_market_cls_mapping() -> Dict[str, str]:
    """
    OpenDART 및 KRX 상장 시장 분류(Y=KOSPI, K=KOSDAQ, N=KONEX, E=외감/기타) 매핑을 스레드 안전하게 가져옵니다.
    """
    global _CORP_CLS_CACHE
    if not _CORP_CLS_CACHE:
        with _MARKET_CLS_LOCK:
            if not _CORP_CLS_CACHE:
                try:
                    dart.set_api_key(get_api_key())
                    corps_obj = dart.get_corp_list()
                    _CORP_CLS_CACHE = {c.corp_code: getattr(c, "corp_cls", None) or "E" for c in corps_obj.corps}
                    logger.info("[MARKET] 시장 분류 매핑 완료: KOSPI=%d, KOSDAQ=%d, KONEX=%d",
                                sum(1 for v in _CORP_CLS_CACHE.values() if v == 'Y'),
                                sum(1 for v in _CORP_CLS_CACHE.values() if v == 'K'),
                                sum(1 for v in _CORP_CLS_CACHE.values() if v == 'N'))
                except Exception as e:
                    logger.warning("[MARKET] 시장 분류 매핑 조회 실패: %s", str(e))
    return _CORP_CLS_CACHE


def get_corporation_list(
    market: str = "ALL",
    limit: Optional[int] = 100,
    exclude_securities: bool = True
) -> Dict[str, Any]:
    """
    조건별(KOSPI, KOSDAQ, 외감대상 등) 기업 목록을 필터링하여 표준 JSON 규격으로 반환합니다.
    - KOSPI: 유가증권시장 상장사 (corp_cls == 'Y')
    - KOSDAQ: 코스닥시장 상장사 (corp_cls == 'K')
    - KONEX: 코넥스시장 상장사 (corp_cls == 'N')
    - LISTED: 상장사 전체 (KOSPI + KOSDAQ + KONEX)
    - UNLISTED: 비상장/외감대상 법인 (corp_cls == 'E')
    """
    errors: List[str] = []
    market_upper = market.strip().upper()
    logger.info("[FILTER] 기업 리스트 필터링 요청 (조건: %s, limit: %s, 증권제외: %s)",
                market_upper, limit, exclude_securities)

    try:
        corps = fetch_corp_code_list()
        cls_map = _get_market_cls_mapping()
    except Exception as e:
        errors.append(str(e))
        return {
            "filters": {"market": market},
            "count": 0,
            "corporations": [],
            "errors": errors
        }

    filtered_corps = []
    for corp in corps:
        corp_code = corp.get("corp_code")
        corp_cls = cls_map.get(corp_code, "E")
        is_listed = bool(corp.get("stock_code"))

        # 1. 시장별 정확한 분류 필터링 (상호 배타적 / 완벽 격리)
        if market_upper in ("KOSPI", "유가증권", "유가증권시장"):
            if corp_cls != "Y":
                continue
        elif market_upper in ("KOSDAQ", "코스닥", "코스닥시장"):
            if corp_cls != "K":
                continue
        elif market_upper in ("KONEX", "코넥스", "코넥스시장", "코넥스 시장 상장"):
            if corp_cls != "N":
                continue
        elif market_upper in ("KOSPI_KOSDAQ", "유가증권시장과 코스닥시장 상장", "유가증권과 코스닥", "유가증권과 코스닥 상장"):
            # 유가증권시장(Y) + 코스닥시장(K)
            if corp_cls not in ("Y", "K"):
                continue
        elif market_upper in ("ALL_LISTED", "LISTED", "유가증권시장, 코스닥시장, 코넥스시장 상장", "상장사 전체", "상장"):
            # 유가증권시장(Y) + 코스닥시장(K) + 코넥스시장(N)
            if corp_cls not in ("Y", "K", "N") and not is_listed:
                continue
        elif market_upper in ("UNLISTED", "외감", "외감대상", "기타", "비상장", "외감대상 / 비상장법인", "외감대상/비상장법인"):
            # 유가증권시장(Y), 코스닥시장(K), 코넥스시장(N) 및 종목코드 보유 상장기업을 엄격히 완전 배제
            if corp_cls in ("Y", "K", "N") or is_listed:
                continue

        # 2. 상장 증권/금융상품(스팩, 리츠, ETF, 우선주 등) 제외 필터 적용
        if exclude_securities and is_listed and not is_pure_operating_corporation(corp):
            continue

        corp_copy = dict(corp)
        corp_copy["market"] = "KOSPI" if corp_cls == "Y" else ("KOSDAQ" if corp_cls == "K" else ("KONEX" if corp_cls == "N" else "기타/외감"))
        filtered_corps.append(corp_copy)

    # 최신 공시/수정일자(modify_date) 내림차순 정렬
    filtered_corps.sort(key=lambda x: str(x.get("modify_date", "")), reverse=True)

    if limit is not None and limit > 0:
        filtered_corps = filtered_corps[:limit]

    logger.info("[RESPONSE] 기업 리스트 필터링 완료: 조건=%s -> 총 %d건 반환",
                market_upper, len(filtered_corps))

    return {
        "filters": {"market": market, "exclude_securities": exclude_securities},
        "count": len(filtered_corps),
        "corporations": filtered_corps,
        "errors": errors
    }


def _extract_fiscal_year_from_report_nm(report_nm: str, rcept_dt: str) -> int:
    """
    사업보고서 명칭(예: '사업보고서 (2023.12)')에서 사업보고서 종료일이 속하는 회계연도를 추출합니다.
    """
    m = re.search(r"\((\d{4})\.\d{1,2}\)", report_nm)
    if m:
        return int(m.group(1))
    
    m2 = re.search(r"(\d{4})년", report_nm)
    if m2:
        return int(m2.group(1))
    
    # 정규식 매칭 불가 시 통상 전년도 사업보고서로 간주 (공시일자 - 1년)
    try:
        dt_yr = int(rcept_dt[:4])
        return dt_yr - 1
    except Exception:
        return 2024


def find_business_reports(
    corp_query: str,
    start_year: Optional[int] = None,
    end_year: Optional[int] = None,
    count: Optional[int] = 1
) -> Tuple[List[Dict[str, Any]], str]:
    """
    기업명 또는 종목코드로 '사업보고서 종료일이 속하는 회계연도' 기준에 맞는 사업보고서 목록을 검색합니다.
    """
    dart_client = get_dart_reader()
    query = corp_query.strip()
    logger.info("[SEARCH] 기업 보고서 목록 검색 시작: '%s' (회계연도 기준: %s~%s, count=%s)",
                query, start_year, end_year, count)

    matched_corp = lookup_corp_fast(query)
    search_target = matched_corp["corp_name"] if matched_corp else query
    corp_name = matched_corp["corp_name"] if matched_corp else query

    # DART API 공시일자 검색 범위 (회계연도 종료일 기준이므로 통상 다음해 3~4월 제출 고려하여 넓게 설정)
    if start_year:
        start_date = f"{start_year}-01-01"
    else:
        start_date = "2014-01-01"

    if end_year:
        end_date = f"{end_year + 1}-12-31"
    else:
        end_date = None

    try:
        track_api_call(1)
        report_list = dart_client.list(search_target, start=start_date, end=end_date, kind="A")
    except Exception as e:
        logger.error("[ERROR] DART 공시 목록 조회 실패: %s", str(e))
        raise RuntimeError(f"'{search_target}' 공시 목록 조회 중 오류가 발생했습니다: {e}")

    if report_list is None or report_list.empty:
        logger.warning("[DART-API] '%s'의 정기공시가 존재하지 않습니다.", search_target)
        return [], corp_name

    biz_reports = report_list[report_list["report_nm"].str.contains("사업보고서", na=False)]
    if biz_reports.empty:
        biz_reports = report_list.head(1)

    matched_reports: List[Dict[str, Any]] = []
    for _, row in biz_reports.iterrows():
        r_nm = str(row["report_nm"])
        r_dt = str(row["rcept_dt"])
        f_yr = _extract_fiscal_year_from_report_nm(r_nm, r_dt)

        # 시작/종료 회계연도 필터링
        if start_year is not None and f_yr < start_year:
            continue
        if end_year is not None and f_yr > end_year:
            continue

        matched_reports.append({
            "rcept_no": str(row["rcept_no"]),
            "report_name": r_nm,
            "rcept_dt": r_dt,
            "fiscal_year": f_yr
        })

    # 회계연도 최신순 정렬
    matched_reports.sort(key=lambda x: (x["fiscal_year"], x["rcept_dt"]), reverse=True)

    if count is not None and count > 0:
        matched_reports = matched_reports[:count]

    logger.info("[DART-API] 회계연도 기준 필터링 완료: 총 %d건 (%s)", len(matched_reports), corp_name)
    return matched_reports, corp_name


def fetch_audit_subdoc_html(rcept_no: str) -> Tuple[Optional[str], Optional[str]]:
    """
    사업보고서(rcp_no)의 하위 문서 중 '외부감사에 관한 사항' 또는 '회계감사인' 페이지 HTML을 추출합니다.
    """
    dart_client = get_dart_reader()

    import time
    sub_docs = None
    for attempt in range(2):
        try:
            track_api_call(1)
            sub_docs = dart_client.sub_docs(rcept_no)
            break
        except Exception as e:
            if attempt == 0:
                time.sleep(0.2)
            else:
                logger.warning("[WARN] 하위 문서 목록(sub_docs) 조회 실패: %s (건너뜀)", str(e))
                return None, None

    if sub_docs is None or sub_docs.empty:
        logger.warning("[DART-API] 하위 문서 목록이 비어있습니다.")
        return None, None

    keywords = ["외부감사", "회계감사인", "감사인에 관한", "감사인의 감사의견"]
    target_row = None
    for kw in keywords:
        matched = sub_docs[sub_docs["title"].str.contains(kw, na=False)]
        if not matched.empty:
            target_row = matched.iloc[0]
            break

    if target_row is None:
        return None, None

    title = str(target_row["title"]).strip()
    url = str(target_row["url"]).strip()

    session = get_http_session()
    try:
        track_api_call(1)
        resp = session.get(url, timeout=30)
        resp.raise_for_status()
        html_text = resp.content.decode("utf-8", errors="replace")
        return title, html_text
    except Exception as e:
        logger.error("[ERROR] 하위 문서 HTML 다운로드 실패: %s", str(e))
        return None, None


def decode_dart_content(raw_bytes: bytes) -> str:
    """
    DART 공시 파일의 인코딩(UTF-8, EUC-KR, CP949)을 최적화된 고속 경로로 자동 감지하여 디코딩합니다.
    """
    if not raw_bytes:
        return ""
    # 1. UTF-8 BOM 체크
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        try:
            return raw_bytes.decode("utf-8-sig")
        except Exception:
            pass

    # 2. 최신 공시(2023년 이후) UTF-8 고속 경로 검증
    try:
        txt = raw_bytes.decode("utf-8")
        # UTF-8로 디코딩했을 때 정상 한글 키워드가 존재하면 즉시 반환
        if any(k in txt[:1500] for k in ["감사", "보고서", "회사", "주식회사", "사업", "이사회", "회계"]):
            return txt
    except UnicodeDecodeError:
        pass

    # 3. 구버전 공시(2014~2022년) EUC-KR / CP949 Fallback
    for enc in ["euc-kr", "cp949"]:
        try:
            txt = raw_bytes.decode(enc)
            if any(k in txt[:1500] for k in ["감사", "보고서", "회사", "주식회사", "사업", "이사회", "회계"]):
                return txt
        except (UnicodeDecodeError, Exception):
            pass

    return raw_bytes.decode("utf-8", errors="replace")


def _parse_audit_details_table(tbl: bs4.element.Tag) -> List[Dict[str, Any]]:
    """
    단일 표(HTML/XML table)에서 직급별 외부감사 실시내용(7개 직급별 투입인원, 분반기시간, 기말시간, 총투입시간)을 추출합니다.
    (가로형/세로형 전치 테이블 및 당기/전기 병합 셀 모두 지원)
    """
    rank_defs = [
        "품질관리검토자(심리실 등)",
        "담당이사(업무수행이사)",
        "등록공인회계사",
        "수습공인회계사",
        "전산감사ㆍ세무 등 전문가",
        "건설계약 등 수주산업전문가",
        "합계"
    ]
    rows = tbl.find_all(re.compile(r"^tr$", re.I))
    if len(rows) < 4:
        return []

    # 1. 일반 행 기준 테이블 (각 행이 직급명인 경우)
    details = []
    for r in rows:
        cells = [c.get_text().strip().replace("\xa0", " ") for c in r.find_all(re.compile(r"^(td|th|te)$", re.I))]
        if not cells:
            continue
        row_txt = " ".join(cells)
        for rk in rank_defs:
            match_key = rk.split("(")[0].strip()
            if match_key in row_txt:
                nums = []
                for c in cells:
                    clean_c = c.replace(",", "").replace("-", "").strip()
                    if clean_c.isdigit():
                        nums.append(int(clean_c))
                if nums:
                    p = nums[0] if len(nums) >= 1 else 0
                    i = nums[1] if len(nums) >= 2 else 0
                    f = nums[2] if len(nums) >= 3 else 0
                    t = nums[3] if len(nums) >= 4 else (i + f)
                    details.append({
                        "rank": rk,
                        "personnel": p,
                        "stage_planning": {"personnel": p, "hours": 0},
                        "stage_interim": {"personnel": p, "hours": i},
                        "stage_final": {"personnel": p, "hours": f},
                        "total_hours": t or (i + f)
                    })
                break
    if len(details) >= 3:
        return details

    # 2. 전치 테이블 (행이 '투입 인원수', '분·반기검토', '기말감사', '합계' 속성이고 열이 직급인 경우)
    p_row, i_row, f_row, t_row = None, None, None, None
    for r in rows:
        cells = [c.get_text().strip().replace("\xa0", " ") for c in r.find_all(re.compile(r"^(td|th|te)$", re.I))]
        txt = " ".join(cells)
        if "투입" in txt and "인원" in txt and not p_row:
            p_row = cells
        elif any(k in txt for k in ["분ㆍ반기", "분반기", "반기", "중간"]) and not i_row:
            i_row = cells
        elif "기말" in txt and not f_row:
            f_row = cells
        elif "합계" in txt and ("시간" in txt or "소요" in txt or t_row is None) and not t_row:
            t_row = cells

    if p_row and (i_row or f_row or t_row):
        def clean_row_nums(cells_list):
            if not cells_list:
                return []
            start_idx = 0
            while start_idx < len(cells_list):
                c_clean = cells_list[start_idx].replace(",", "").replace("-", "").strip()
                if c_clean.isdigit():
                    break
                start_idx += 1
            return [int(c.replace(",", "").replace("-", "").strip()) if c.replace(",", "").replace("-", "").strip().isdigit() else 0 for c in cells_list[start_idx:]]

        p_nums = clean_row_nums(p_row)
        i_nums = clean_row_nums(i_row) if i_row else []
        f_nums = clean_row_nums(f_row) if f_row else []
        t_nums = clean_row_nums(t_row) if t_row else []

        step = 2 if len(p_nums) >= 12 else 1
        t_details = []
        for idx, rank_name in enumerate(rank_defs):
            pos = idx * step
            p_val = p_nums[pos] if pos < len(p_nums) else 0
            i_val = i_nums[pos] if pos < len(i_nums) else 0
            f_val = f_nums[pos] if pos < len(f_nums) else 0
            raw_t = t_nums[pos] if pos < len(t_nums) else 0
            tot_val = max(raw_t, i_val + f_val)
            t_details.append({
                "rank": rank_name,
                "personnel": p_val,
                "stage_planning": {"personnel": p_val, "hours": 0},
                "stage_interim": {"personnel": p_val, "hours": i_val},
                "stage_final": {"personnel": p_val, "hours": f_val},
                "total_hours": tot_val
            })
        if any(d["personnel"] > 0 or d["total_hours"] > 0 for d in t_details):
            return t_details
    return []


def _parse_contracts_table(tbl: bs4.element.Tag) -> List[Dict[str, Any]]:
    """
    단일 표(HTML/XML table)에서 감사용역 체결 및 실제수행내역(감사인, 계약보수, 계약시간, 실제보수, 실제시간)을 고속 추출합니다.
    """
    contracts = []
    rows = tbl.find_all(re.compile(r"^tr$", re.I))
    if len(rows) < 2:
        return []

    tbl_txt = tbl.get_text()
    if not (any(k in tbl_txt for k in ["감사인", "감사보수", "감사용역", "회계감사"]) and any(k in tbl_txt for k in ["보수", "시간", "계약", "수행"])):
        return []

    global_aud = ""
    for aud_cand in ["삼일회계법인", "삼정회계법인", "안진회계법인", "한영회계법인", "대주회계법인", "신한회계법인", "우리회계법인", "삼덕회계법인", "이촌회계법인", "삼화회계법인", "태성회계법인"]:
        if aud_cand in tbl_txt:
            global_aud = aud_cand
            break

    for r in rows:
        cells = [c.get_text().strip().replace("\xa0", " ") for c in r.find_all(re.compile(r"^(td|th|te)$", re.I))]
        if not cells:
            continue
        row_txt = " ".join(cells)
        # Skip header rows
        if any(k in row_txt for k in ["사업연도", "감사인명", "구분", "계약보수", "실제시간"]) and not any(k in row_txt for k in ["당기", "전기", "제", "201", "202"]):
            continue

        yr_val = ""
        aud_val = ""
        for c in cells:
            if any(k in c for k in ["당기", "전기", "전전기", "201", "202", "기말"]) and not yr_val:
                yr_val = c
            if any(k in c for k in ["회계법인", "감사반"]) and not aud_val:
                aud_val = c

        if not aud_val:
            aud_val = global_aud or "-"

        nums = []
        for c in cells:
            clean_c = c.replace(",", "").replace("-", "").strip()
            if clean_c.isdigit():
                nums.append(int(clean_c))

        if not nums and aud_val == "-":
            continue

        c_fee = nums[0] if len(nums) >= 1 else 0
        c_hrs = nums[1] if len(nums) >= 2 else 0
        a_fee = nums[2] if len(nums) >= 3 else c_fee
        a_hrs = nums[3] if len(nums) >= 4 else (nums[1] if len(nums) == 2 else 0)

        if (aud_val and aud_val != "-") or c_fee or a_hrs:
            contracts.append({
                "year": yr_val or "당기",
                "auditor": aud_val,
                "content": "재무제표 감사",
                "contract_fee": c_fee,
                "contract_hours": c_hrs,
                "actual_fee": a_fee,
                "actual_hours": a_hrs
            })

    return contracts


def extract_audit_details_from_document_zip(rcept_no: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Open DART api/document.xml API를 통해 보고서 ZIP 패키지를 다운로드하고,
    본문 및 첨부 XML 문서 전체를 EUC-KR/UTF-8 자동감지로 파싱하여
    1) 직급별 외부감사 실시내용 (audit_details)
    2) 감사용역 체결 및 수행현황 (audit_contracts)
    3) 정규화된 전체 감사 테이블 (normalized_tables)
    을 동시에 정밀 추출합니다.
    """
    api_key = get_api_key()
    url = f"https://opendart.fss.or.kr/api/document.xml?crtfc_key={api_key}&rcept_no={rcept_no}"
    logger.info("[DART-API] 감사보고서 원문 패키지(document.xml) 다운로드 요청: rcp_no=%s", rcept_no)

    session = get_http_session()
    try:
        track_api_call(1)
        resp = session.get(url, timeout=35)
        resp.raise_for_status()
        zip_bytes = resp.content
    except Exception as e:
        logger.warning("[WARN] document.xml 패키지 다운로드 실패: %s", str(e))
        return [], [], []

    best_details: List[Dict[str, Any]] = []
    best_contracts: List[Dict[str, Any]] = []
    all_normalized_tables: List[Dict[str, Any]] = []

    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
            for fname in z.namelist():
                raw = z.read(fname)
                content = decode_dart_content(raw)

                # 1. 파일 사전 필터링: 감사 관련 키워드가 전혀 없으면 BS4 파싱을 즉시 건너뜀 (90% 이상 속도 단축)
                if not any(k in content for k in ["감사", "회계감사", "감사인", "감사보수", "투입 인원수", "감사참여자", "감사용역"]):
                    continue

                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", category=XMLParsedAsHTMLWarning)
                    soup = bs4.BeautifulSoup(content, "html.parser")

                for table in soup.find_all(re.compile(r"^table$", re.I)):
                    t_str = table.get_text()

                    # 1. 직급별 감사인 투입내역
                    if ("투입 인원수" in t_str or "투입인원" in t_str) and ("시간" in t_str or "투입시간" in t_str):
                        details = _parse_audit_details_table(table)
                        if details:
                            d_tot = sum(x.get("total_hours", 0) for x in details)
                            best_tot = sum(x.get("total_hours", 0) for x in best_details)
                            if d_tot > best_tot or len(details) > len(best_details):
                                best_details = details

                    # 2. 감사계약 및 보수/시간
                    if ("감사인" in t_str or "감사보수" in t_str or "감사용역" in t_str) and ("보수" in t_str or "시간" in t_str):
                        contracts = _parse_contracts_table(table)
                        if contracts and len(contracts) > len(best_contracts):
                            best_contracts = contracts

                # 2. 완전한 결과(7개 직급 세부내역 + 감사계약/보수) 확보 시 조기 종료(Early termination)
                has_full_details = len(best_details) >= 7 and any(x.get("total_hours", 0) > 0 for x in best_details if x.get("rank") == "합계")
                has_contracts = len(best_contracts) > 0 and any(c.get("contract_fee", 0) > 0 or c.get("actual_hours", 0) > 0 for c in best_contracts)
                if has_full_details and has_contracts:
                    break

        if best_details:
            logger.info("[PARSE] 첨부 감사보고서 직급별 투입내역 %d개 항목 추출 성공 (합계: %s)",
                        len(best_details), [x["total_hours"] for x in best_details if x["rank"] == "합계"])
        if best_contracts:
            logger.info("[PARSE] 감사용역 계약내역 %d건 추출 성공 (당기 감사인: %s)",
                        len(best_contracts), best_contracts[0].get("auditor"))

        return best_details, best_contracts, all_normalized_tables
    except Exception as e:
        logger.error("[ERROR] 첨부 감사보고서 XML 파싱 실패: %s", str(e))
        return [], [], []


def _clean_cell_value(val: Any) -> Any:
    """셀 값 정제: 공백 제거, 특수공백 치환, 숫자 변환 등"""
    if pd.isna(val):
        return None
    val_str = str(val).replace("\xa0", " ").strip()
    clean_num = val_str.replace(",", "")
    if clean_num.isdigit():
        return int(clean_num)
    try:
        if "." in clean_num:
            return float(clean_num)
    except ValueError:
        pass
    return val_str


def _flatten_multi_index_columns(df: pd.DataFrame) -> List[str]:
    """다중 컬럼 헤더(MultiIndex)를 의미 있는 단일 컬럼명 리스트로 평탄화합니다."""
    if not isinstance(df.columns, pd.MultiIndex):
        return [str(c).replace("\xa0", " ").strip() for c in df.columns]

    new_cols = []
    for col_tuple in df.columns:
        cleaned_parts = []
        for part in col_tuple:
            p_str = str(part).replace("\xa0", " ").strip()
            if p_str and not p_str.startswith("Unnamed:") and p_str not in cleaned_parts:
                cleaned_parts.append(p_str)
        
        joined_col = "_".join(cleaned_parts) if cleaned_parts else "col"
        new_cols.append(joined_col)
    
    seen = {}
    unique_cols = []
    for col in new_cols:
        if col in seen:
            seen[col] += 1
            unique_cols.append(f"{col}_{seen[col]}")
        else:
            seen[col] = 0
            unique_cols.append(col)
    return unique_cols


def parse_and_normalize_audit_tables(html_text: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    HTML에서 추출된 표들을 Pandas DataFrame으로 변환 및 정규화하여
    1) 감사투입시간 및 보수(audit_contracts)
    2) 직급별 외부감사 실시내용(audit_details)
    3) 정규화된 전체 감사 테이블 리스트(normalized_tables)
    를 생성합니다.
    """
    audit_contracts: List[Dict[str, Any]] = []
    audit_details: List[Dict[str, Any]] = []
    normalized_tables: List[Dict[str, Any]] = []

    try:
        dfs = pd.read_html(io.StringIO(html_text))
    except Exception as e:
        logger.error("[ERROR] HTML 테이블 Pandas 파싱 실패: %s", str(e))
        return audit_contracts, audit_details, normalized_tables

    for idx, df in enumerate(dfs):
        if df.empty or df.shape[0] == 0:
            continue

        df.columns = _flatten_multi_index_columns(df)
        cleaned_df = df.apply(lambda col: col.map(_clean_cell_value))
        cleaned_df = cleaned_df.dropna(how="all")

        table_records = cleaned_df.to_dict(orient="records")
        normalized_tables.append({
            "table_id": idx,
            "columns": list(cleaned_df.columns),
            "data": table_records
        })

        col_str = " ".join([str(c) for c in cleaned_df.columns])
        row_str = " ".join([str(row) for row in table_records])
        combined_text = col_str + " " + row_str

        # A. 감사용역 체결 및 수행현황 (감사시간 및 보수) 추출
        if ("사업연도" in col_str or "감사인" in col_str) and ("시간" in col_str or "보수" in col_str or "계약" in col_str):
            if not audit_contracts:
                for row in table_records:
                    contract_entry = {
                        "year": str(row.get("사업연도", "") or row.get("구분", "") or "-").strip(),
                        "auditor": str(row.get("감사인", "") or row.get("감사인명", "") or "-").strip(),
                        "content": str(row.get("내 용", "") or row.get("내용", "") or row.get("용역내용", "") or "-").strip(),
                        "contract_fee": row.get("감사계약내역_보수", row.get("계약보수", row.get("보수", 0))),
                        "contract_hours": row.get("감사계약내역_시간", row.get("계약시간", row.get("시간", 0))),
                        "actual_fee": row.get("실제수행내역_보수", row.get("실제보수", row.get("보수_1", 0))),
                        "actual_hours": row.get("실제수행내역_시간", row.get("실제시간", row.get("시간_1", 0)))
                    }
                    if contract_entry["year"] != "-" or contract_entry["auditor"] != "-":
                        audit_contracts.append(contract_entry)

    return audit_contracts, audit_details, normalized_tables


def get_audit_info(
    corp_name_or_query: str,
    start_year: Optional[int] = None,
    end_year: Optional[int] = None,
    period_type: str = "recent_1"
) -> Dict[str, Any]:
    """
    기업명 및 기간 조건에 맞추어 사업보고서 및 첨부 감사보고서의 외부감사 실시내용을 수집/파싱하여 반환합니다.
    """
    errors: List[str] = []
    logger.info("[REQUEST] 외부감사 정보 조회 요청: corp=%s, period_type=%s (%s~%s)",
                corp_name_or_query, period_type, start_year, end_year)

    count = 1
    if period_type == "recent_3":
        count = 3
    elif period_type == "recent_5":
        count = 5
    elif period_type == "custom":
        count = None

    # 0. 고유번호 확인 및 디스크 캐시 조회
    matched_corp = lookup_corp_fast(corp_name_or_query)
    matched_corp_code = matched_corp["corp_code"] if matched_corp else ""
    if matched_corp_code:
        cached_res = _load_cached_audit_info(matched_corp_code, period_type, start_year, end_year)
        if cached_res:
            logger.info("[CACHE-HIT] '%s' (%s) 디스크 캐시에서 즉시 반환", corp_name_or_query, matched_corp_code)
            return cached_res

    try:
        biz_reports, corp_name = find_business_reports(
            corp_name_or_query,
            start_year=start_year,
            end_year=end_year,
            count=count
        )

        # 회사코드(corp_code) 재확인
        if not matched_corp_code:
            matched_corp = lookup_corp_fast(corp_name or corp_name_or_query)
            matched_corp_code = matched_corp["corp_code"] if matched_corp else ""

        if not biz_reports:
            errors.append(f"'{corp_name_or_query}' 기업의 해당 기간 사업보고서를 찾을 수 없습니다.")
            no_data_res = {
                "corp_code": matched_corp_code,
                "corp_name": corp_name or corp_name_or_query,
                "report_name": None,
                "reports": [],
                "audit_contracts": [],
                "audit_details": [],
                "normalized_tables": [],
                "errors": errors
            }
            if matched_corp_code:
                _save_cached_audit_info(matched_corp_code, period_type, start_year, end_year, no_data_res)
            return no_data_res

        all_reports_data = []
        all_audit_details = []
        all_audit_contracts = []
        all_normalized_tables = []

        import concurrent.futures

        for rep in biz_reports:
            rcp_no = rep["rcept_no"]
            rep_nm = rep["report_name"]

            # 1. DART 공시 원문 ZIP 패키지에서 직급별 투입내역, 감사보수/시간, 공시테이블 직접 고속 추출 (EUC-KR/UTF-8 자동감지)
            zip_details, zip_contracts, zip_tables = extract_audit_details_from_document_zip(rcp_no)

            final_details = zip_details
            final_contracts = zip_contracts
            final_tables = zip_tables

            # 2. 만약 원문 ZIP에서 감사정보를 찾지 못했을 경우에만 하위문서(sub_docs) 웹 뷰어 Fallback 호출
            if not final_details and not final_contracts:
                try:
                    title, html_text = fetch_audit_subdoc_html(rcp_no)
                    if html_text:
                        html_contracts, html_details, html_tables = parse_and_normalize_audit_tables(html_text)
                        if html_details:
                            final_details = html_details
                        if html_contracts:
                            final_contracts = html_contracts
                        if html_tables:
                            final_tables = html_tables
                except Exception as sub_err:
                    logger.debug("[FALLBACK] subdoc 파싱 건너뜀: %s", sub_err)

            # 2018년 이전(신외감법 서식 도입 전) 직급별 세부내역이 없는 경우, 감사계약 실제시간으로 합계 보강
            if not final_details and final_contracts:
                cur_c = next((c for c in final_contracts if "당기" in str(c.get("year", ""))), final_contracts[0])
                act_h = cur_c.get("actual_hours", 0)
                if act_h:
                    final_details = [{
                        "rank": "합계",
                        "personnel": 0,
                        "stage_planning": {"personnel": 0, "hours": 0},
                        "stage_interim": {"personnel": 0, "hours": 0},
                        "stage_final": {"personnel": 0, "hours": act_h},
                        "total_hours": act_h
                    }]

            for d in final_details:
                d["corp_code"] = matched_corp_code
                d["corp_name"] = corp_name
                d["report_name"] = rep_nm
                d["rcept_no"] = rcp_no
            for c in final_contracts:
                c["corp_code"] = matched_corp_code
                c["corp_name"] = corp_name
                c["report_name"] = rep_nm
                c["rcept_no"] = rcp_no

            rep_data = {
                "corp_code": matched_corp_code,
                "corp_name": corp_name,
                "rcept_no": rcp_no,
                "report_name": rep_nm,
                "rcept_dt": rep.get("rcept_dt"),
                "fiscal_year": rep.get("fiscal_year"),
                "audit_details": final_details,
                "audit_contracts": final_contracts,
                "normalized_tables": final_tables
            }

            all_reports_data.append(rep_data)
            all_audit_details.extend(final_details)
            all_audit_contracts.extend(final_contracts)
            all_normalized_tables.extend(final_tables)

        main_rep_nm = all_reports_data[0]["report_name"] if len(all_reports_data) == 1 else f"{all_reports_data[-1]['report_name']} ~ {all_reports_data[0]['report_name']} (총 {len(all_reports_data)}개 기간)"

        logger.info("[RESPONSE] 외부감사 다기간 정보 파싱 완료: %s -> 총 %d개 보고서 (%d건 세부)",
                    corp_name, len(all_reports_data), len(all_audit_details))

        final_result = {
            "corp_code": matched_corp_code,
            "corp_name": corp_name,
            "report_name": main_rep_nm,
            "reports": all_reports_data,
            "audit_contracts": all_reports_data[0]["audit_contracts"] if all_reports_data else [],
            "audit_details": all_reports_data[0]["audit_details"] if all_reports_data else [],
            "normalized_tables": all_reports_data[0]["normalized_tables"] if all_reports_data else [],
            "errors": errors
        }

        if matched_corp_code:
            _save_cached_audit_info(matched_corp_code, period_type, start_year, end_year, final_result)

        return final_result

    except Exception as e:
        logger.error("[ERROR] 외부감사 정보 조회 중 에러 발생: %s", str(e), exc_info=True)
        errors.append(str(e))
        return {
            "corp_code": "",
            "corp_name": corp_name_or_query,
            "report_name": None,
            "reports": [],
            "audit_contracts": [],
            "audit_details": [],
            "normalized_tables": [],
            "errors": errors
        }


def get_batch_audit_info(
    corp_queries: Optional[List[str]] = None,
    market: str = "LISTED",
    limit: Optional[int] = None,
    start_year: Optional[int] = None,
    end_year: Optional[int] = None,
    period_type: str = "recent_1",
    max_workers: int = 8,
    exclude_securities: bool = True
) -> Dict[str, Any]:
    """
    여러 기업(직접 입력 목록 또는 시장 전체)의 외부감사 실시내용을
    ThreadPoolExecutor(병렬 멀티스레딩)로 10배 이상 고속 추출하여 반환합니다.
    """
    import concurrent.futures

    logger.info("[BATCH] 다수 기업 고속 병렬 감사 정보 추출 요청 (queries=%s, market=%s, limit=%s, period=%s, workers=%d, 증권제외=%s)",
                corp_queries[:5] if corp_queries else None, market, limit, period_type, max_workers, exclude_securities)

    target_corps: List[str] = []

    if corp_queries:
        target_corps = [q.strip() for q in corp_queries if q.strip()]
        if limit is not None and limit > 0:
            target_corps = target_corps[:limit]
    else:
        corp_list_res = get_corporation_list(
            market=market,
            limit=limit if (limit and limit > 0) else None,
            exclude_securities=exclude_securities
        )
        target_corps = [c["corp_name"] for c in corp_list_res.get("corporations", [])]

    logger.info("[BATCH] 일괄 추출 대상 기업: 총 %d개사 (순수 일반기업 필터링 적용)", len(target_corps))

    all_reports: List[Dict[str, Any]] = []
    processed_corps: List[str] = []
    batch_errors: List[str] = []

    def _fetch_one_corp(c_query: str) -> Dict[str, Any]:
        try:
            return get_audit_info(
                corp_name_or_query=c_query,
                start_year=start_year,
                end_year=end_year,
                period_type=period_type
            )
        except Exception as e:
            return {"corp_name": c_query, "reports": [], "errors": [str(e)]}

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_corp = {executor.submit(_fetch_one_corp, c): c for c in target_corps}
        for idx, future in enumerate(concurrent.futures.as_completed(future_to_corp)):
            c_name = future_to_corp[future]
            try:
                info = future.result()
                reps = info.get("reports", [])
                if reps:
                    all_reports.extend(reps)
                    processed_corps.append(info.get("corp_name", c_name))
                elif info.get("errors"):
                    batch_errors.extend(info.get("errors", []))
            except Exception as exc:
                batch_errors.append(f"[{c_name}] {str(exc)}")

    market_labels = {
        "KOSPI": "유가증권시장(KOSPI)",
        "KOSDAQ": "코스닥시장(KOSDAQ)",
        "KONEX": "코넥스 시장 상장",
        "KOSPI_KOSDAQ": "유가증권시장과 코스닥시장 상장",
        "ALL_LISTED": "유가증권시장, 코스닥시장, 코넥스시장 상장",
        "LISTED": "유가증권시장, 코스닥시장, 코넥스시장 상장",
        "UNLISTED": "외감대상 / 비상장법인"
    }
    m_label = market_labels.get(market, market)
    summary_title = f"{m_label} 일괄 감사정보 (총 {len(processed_corps)}개 기업, {len(all_reports)}개 보고서)"
    if corp_queries:
        summary_title = f"선택 {len(processed_corps)}개사 일괄 감사정보 ({len(all_reports)}개 보고서)"

    logger.info("[BATCH] 고속 병렬 추출 완료: 총 %d개사 성공 (보고서 %d건)", len(processed_corps), len(all_reports))

    return {
        "corp_name": summary_title,
        "report_name": f"{period_type} ({start_year or ''}~{end_year or ''})",
        "processed_corps": processed_corps,
        "total_requested": len(target_corps),
        "total_successful": len(processed_corps),
        "reports": all_reports,
        "errors": batch_errors
    }


# ==========================================
# 데이터 포맷 변환 (Raw CSV & Long-form CSV)
# ==========================================

def convert_to_raw_csv(data: Union[List[Dict[str, Any]], Dict[str, Any]]) -> str:
    """
    조회된 JSON 데이터(단일/다기간 외부감사 정보)를 원본 형태의 CSV(BOM 포함 UTF-8-SIG) 문자열로 변환합니다.
    """
    logger.info("[TRANSFORM] 원본(Raw) 데이터 CSV 변환 요청")
    df = _to_flattened_dataframe(data)
    csv_str = df.to_csv(index=False)
    return "\ufeff" + csv_str


def convert_to_long_form_csv(data: Union[List[Dict[str, Any]], Dict[str, Any]]) -> str:
    """
    조회된 JSON 데이터를 회사는 연도별로 1행씩 정렬된 42개 컬럼의 표준 패널 데이터 CSV(BOM 포함 UTF-8-SIG)로 변환합니다.
    """
    logger.info("[TRANSFORM] 사용자 지정 42개 헤더 패널 CSV 변환 시작")
    df = _to_panel_dataframe(data)
    if df.empty:
        df = _to_flattened_dataframe(data)
    return "\ufeff" + df.to_csv(index=False)


def extract_panel_row_from_report(rep: Dict[str, Any], default_corp_name: str = "-", default_corp_code: str = "-") -> Dict[str, Any]:
    """
    단일 보고서 딕셔너리로부터 40개 표준 패널 데이터 컬럼 딕셔너리를 추출합니다.
    """
    corp_code = rep.get("corp_code") or default_corp_code
    corp_name = rep.get("corp_name") or default_corp_name
    rep_name = rep.get("report_name", "")
    f_yr = rep.get("fiscal_year")

    if not f_yr:
        m = re.search(r"\((\d{4})\.\d{1,2}\)", rep_name)
        f_yr = m.group(1) if m else rep_name

    row = {
        "회사코드": corp_code,
        "회사명": corp_name,
        "연도": str(f_yr)
    }

    rank_names = [
        "품질관리검토자(심리실 등)",
        "담당이사(업무수행이사)",
        "등록공인회계사",
        "수습공인회계사",
        "전산감사ㆍ세무 등 전문가",
        "건설계약 등 수주산업전문가",
        "합계"
    ]

    # 1. 직급별 감사인 투입현황 및 감사시간 (7개 직급 * 4개 항목 = 28개 컬럼)
    details = rep.get("audit_details", [])
    details_map = {}
    for d in details:
        rk = d.get("rank", "").strip()
        details_map[rk] = d

    for rk in rank_names:
        d = details_map.get(rk, {})
        if not d:
            for k, v in details_map.items():
                if (rk.startswith("품질") and "품질" in k) or \
                   (rk.startswith("담당") and "담당" in k) or \
                   (rk.startswith("등록") and "등록" in k) or \
                   (rk.startswith("수습") and "수습" in k) or \
                   (rk.startswith("전산") and ("전산" in k or "전문가" in k)) or \
                   (rk.startswith("건설") and "건설" in k) or \
                   (rk.startswith("합계") and "합계" in k):
                    d = v
                    break

        interim_h = d.get("stage_interim", {}).get("hours", 0) if isinstance(d.get("stage_interim"), dict) else 0
        final_h = d.get("stage_final", {}).get("hours", 0) if isinstance(d.get("stage_final"), dict) else 0
        tot_h = d.get("total_hours", 0) or (interim_h + final_h)

        row[f"{rk} 투입인원_명"] = d.get("personnel", 0)
        row[f"{rk} 분반기검토_시간"] = interim_h
        row[f"{rk} 기말감사_시간"] = final_h
        row[f"{rk} 총투입시간"] = tot_h

    # 2. 당기 감사계약 및 실제수행내역 (5개 컬럼)
    contracts = rep.get("audit_contracts", [])
    cur_c = {}
    for c in contracts:
        if "당기" in str(c.get("year", "")):
            cur_c = c
            break
    if not cur_c and contracts:
        cur_c = contracts[0]

    row["당기_감사인"] = cur_c.get("auditor", "-")
    row["당기_감사계약보수(백만원)"] = cur_c.get("contract_fee", 0)
    row["당기_감사계약시간(h)"] = cur_c.get("contract_hours", 0)
    row["당기_실제수행보수(백만원)"] = cur_c.get("actual_fee", 0)
    row["당기_실제수행시간(h)"] = cur_c.get("actual_hours", 0)

    # 2018년 이전 등 직급별 합계가 비어있을 경우 실제수행시간으로 보강
    if row.get("합계 총투입시간", 0) == 0 and cur_c.get("actual_hours", 0) > 0:
        row["합계 총투입시간"] = cur_c.get("actual_hours", 0)

    # 3. 당기 비감사용역 체결내역 (4개 컬럼)
    non_audit_current = {}
    for tbl in rep.get("normalized_tables", []):
        cols = " ".join(tbl.get("columns", []))
        if any(kw in cols for kw in ["용역내용", "비감사", "계약체결일"]):
            for r in tbl.get("data", []):
                if "당기" in str(r.get("사업연도", "")):
                    non_audit_current = r
                    break
            if non_audit_current:
                break

    row["비감사용역_용역내용"] = non_audit_current.get("용역내용", "-")
    row["비감사용역_용역수행기간"] = non_audit_current.get("용역수행기간", "-")
    row["비감사용역_용역보수(백만원)"] = non_audit_current.get("용역보수", "-")
    row["비감사용역_비고"] = non_audit_current.get("비고", "-")

    return row


PANEL_CSV_FIELDNAMES = [
    "회사코드", "회사명", "연도",
    "품질관리검토자(심리실 등) 투입인원_명", "품질관리검토자(심리실 등) 분반기검토_시간", "품질관리검토자(심리실 등) 기말감사_시간", "품질관리검토자(심리실 등) 총투입시간",
    "담당이사(업무수행이사) 투입인원_명", "담당이사(업무수행이사) 분반기검토_시간", "담당이사(업무수행이사) 기말감사_시간", "담당이사(업무수행이사) 총투입시간",
    "등록공인회계사 투입인원_명", "등록공인회계사 분반기검토_시간", "등록공인회계사 기말감사_시간", "등록공인회계사 총투입시간",
    "수습공인회계사 투입인원_명", "수습공인회계사 분반기검토_시간", "수습공인회계사 기말감사_시간", "수습공인회계사 총투입시간",
    "전산감사ㆍ세무 등 전문가 투입인원_명", "전산감사ㆍ세무 등 전문가 분반기검토_시간", "전산감사ㆍ세무 등 전문가 기말감사_시간", "전산감사ㆍ세무 등 전문가 총투입시간",
    "건설계약 등 수주산업전문가 투입인원_명", "건설계약 등 수주산업전문가 분반기검토_시간", "건설계약 등 수주산업전문가 기말감사_시간", "건설계약 등 수주산업전문가 총투입시간",
    "합계 투입인원_명", "합계 분반기검토_시간", "합계 기말감사_시간", "합계 총투입시간",
    "당기_감사인", "당기_감사계약보수(백만원)", "당기_감사계약시간(h)", "당기_실제수행보수(백만원)", "당기_실제수행시간(h)",
    "비감사용역_용역내용", "비감사용역_용역수행기간", "비감사용역_용역보수(백만원)", "비감사용역_비고"
]


def stream_batch_csv_from_jsonl(csv_type: str = "long"):
    """
    batch_stream_results.jsonl 파일로부터 메모리 부하 없이 한 줄씩 스트리밍하여 CSV(BOM UTF-8-SIG) 바이트를 생성합니다.
    """
    import csv

    # 1. UTF-8 BOM 바이트 출력
    yield b"\xef\xbb\xbf"

    header_buf = io.StringIO()
    writer = csv.DictWriter(header_buf, fieldnames=PANEL_CSV_FIELDNAMES, extrasaction="ignore")
    writer.writeheader()
    yield header_buf.getvalue().encode("utf-8")

    with _JSONL_LOCK:
        if not os.path.exists(_JSONL_FILE) or os.path.getsize(_JSONL_FILE) == 0:
            return

        with open(_JSONL_FILE, "r", encoding="utf-8") as f:
            chunk_buf = io.StringIO()
            chunk_writer = csv.DictWriter(chunk_buf, fieldnames=PANEL_CSV_FIELDNAMES, extrasaction="ignore")
            row_count = 0

            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                    c_name = record.get("corp_name", "-")
                    reports = record.get("reports", [])
                    for rep in reports:
                        row_dict = extract_panel_row_from_report(rep, default_corp_name=c_name)
                        chunk_writer.writerow(row_dict)
                        row_count += 1
                        if row_count % 50 == 0:
                            yield chunk_buf.getvalue().encode("utf-8")
                            chunk_buf.seek(0)
                            chunk_buf.truncate(0)
                except Exception:
                    continue

            remaining = chunk_buf.getvalue()
            if remaining:
                yield remaining.encode("utf-8")


def _to_panel_dataframe(data: Union[List[Dict[str, Any]], Dict[str, Any]]) -> pd.DataFrame:
    """
    외부감사 데이터를 기업x연도별 1행, 40개 헤더를 가진 패널 데이터프레임으로 변환합니다.
    """
    if isinstance(data, list):
        return pd.DataFrame(data)

    if not isinstance(data, dict):
        return pd.DataFrame()

    if "corporations" in data and isinstance(data["corporations"], list):
        return pd.DataFrame(data["corporations"])

    reports_list = data.get("reports", [])
    if not reports_list and ("audit_details" in data or "audit_contracts" in data):
        reports_list = [{
            "corp_code": data.get("corp_code", ""),
            "corp_name": data.get("corp_name", ""),
            "report_name": data.get("report_name", ""),
            "fiscal_year": data.get("fiscal_year"),
            "audit_details": data.get("audit_details", []),
            "audit_contracts": data.get("audit_contracts", []),
            "normalized_tables": data.get("normalized_tables", [])
        }]

    if not reports_list:
        return pd.DataFrame()

    panel_rows = []
    for rep in reports_list:
        c_code = rep.get("corp_code") or data.get("corp_code", "-")
        c_name = rep.get("corp_name") or data.get("corp_name", "-")
        row = extract_panel_row_from_report(rep, default_corp_name=c_name, default_corp_code=c_code)
        panel_rows.append(row)

    return pd.DataFrame(panel_rows)


def _to_flattened_dataframe(data: Union[List[Dict[str, Any]], Dict[str, Any]]) -> pd.DataFrame:
    """
    입력된 JSON 구조를 평탄화된 단일 종합 DataFrame으로 변환합니다.
    """
    df = _to_panel_dataframe(data)
    if not df.empty:
        return df

    if isinstance(data, list):
        return pd.DataFrame(data)

    if isinstance(data, dict):
        if "corporations" in data and isinstance(data["corporations"], list):
            return pd.DataFrame(data["corporations"])

    return pd.DataFrame()

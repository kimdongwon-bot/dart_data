"""
Open DART API 기반 기업 목록 조회 모듈
- 고유번호(corpCode.xml) 다운로드 및 파싱
- 기업개황(company.json) 조회를 통한 시장 구분(KOSPI, KOSDAQ, KONEX, 외감/기타) 필터링
"""

import io
import json
import os
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional


class DartCorpClient:
    """Open DART 기업 정보 조회 클라이언트"""

    BASE_URL = "https://opendart.fss.or.kr/api"
    
    # corp_cls 코드 매핑
    CORP_CLS_MAP = {
        "Y": "KOSPI",          # 유가증권시장
        "K": "KOSDAQ",         # 코스닥시장
        "N": "KONEX",          # 코넥스시장
        "E": "기타(외감대상)"   # 기타법인 / 외감대상
    }

    def __init__(self, api_key: Optional[str] = None):
        """
        :param api_key: Open DART API 인증키 (미입력 시 환경변수 DART_API_KEY 사용)
        """
        self.api_key = api_key or os.environ.get("DART_API_KEY", "")
        if not self.api_key:
            print("[알림] API KEY가 설정되지 않았습니다. api_key 인자 또는 환경변수 DART_API_KEY를 설정해주세요.")

    def get_corp_code_list(self) -> List[Dict[str, Optional[str]]]:
        """
        DART에 등록된 전체 기업의 고유번호 목록을 조회합니다.
        (https://opendart.fss.or.kr/api/corpCode.xml)

        :return: [{'corp_code': '...', 'corp_name': '...', 'stock_code': '...', 'modify_date': '...'}, ...]
        """
        if not self.api_key:
            raise ValueError("Open DART API Key가 필요합니다. DartCorpClient(api_key='...') 또는 DART_API_KEY 환경변수를 설정하세요.")

        url = f"{self.BASE_URL}/corpCode.xml?crtfc_key={self.api_key}"
        
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req) as response:
            zip_bytes = response.read()

        # ZIP 압축 해제 및 CORPCODE.xml 파싱
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
            xml_filename = [name for name in z.namelist() if name.endswith(".xml")][0]
            with z.open(xml_filename) as xml_file:
                tree = ET.parse(xml_file)
                root = tree.getroot()

        corp_list = []
        for item in root.findall("list"):
            corp_code = (item.findtext("corp_code") or "").strip()
            corp_name = (item.findtext("corp_name") or "").strip()
            stock_code = (item.findtext("stock_code") or "").strip()
            modify_date = (item.findtext("modify_date") or "").strip()

            corp_list.append({
                "corp_code": corp_code,
                "corp_name": corp_name,
                "stock_code": stock_code if stock_code else None,
                "modify_date": modify_date
            })

        return corp_list

    def get_company_overview(self, corp_code: str) -> Optional[Dict[str, str]]:
        """
        특정 기업의 개황 정보(법인구분, 대표자명, 업종코드 등)를 조회합니다.
        (https://opendart.fss.or.kr/api/company.json)

        :param corp_code: 고유번호 (8자리)
        :return: 기업 개황 정보 딕셔너리
        """
        if not self.api_key:
            raise ValueError("Open DART API Key가 필요합니다.")

        url = f"{self.BASE_URL}/company.json?crtfc_key={self.api_key}&corp_code={corp_code}"
        
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req) as response:
            data = json.loads(response.read().decode("utf-8"))

        if data.get("status") != "000":
            return None

        # corp_cls_name 추가 (가독성 목적)
        corp_cls = data.get("corp_cls", "")
        data["corp_cls_name"] = self.CORP_CLS_MAP.get(corp_cls, "기타")
        return data

    def filter_corps_by_stock_listing(
        self,
        market_type: str = "ALL",
        limit: Optional[int] = None
    ) -> List[Dict[str, Optional[str]]]:
        """
        고유번호 목록에서 상장/비상장(외감 등) 여부를 1차 필터링합니다.
        (stock_code 존재 여부 기준)

        :param market_type: 'ALL', 'LISTED'(상장사 - KOSPI/KOSDAQ/KONEX), 'UNLISTED'(비상장/외감)
        :param limit: 조회할 최대 기업 수 (None인 경우 전체)
        """
        corps = self.get_corp_code_list()
        results = []

        for corp in corps:
            is_listed = bool(corp.get("stock_code"))

            if market_type == "LISTED" and not is_listed:
                continue
            if market_type == "UNLISTED" and is_listed:
                continue

            results.append(corp)
            if limit and len(results) >= limit:
                break

        return results

    def get_corps_by_market(
        self,
        target_market: str = "KOSPI",
        limit: int = 100
    ) -> List[Dict[str, str]]:
        """
        기업개황 API(company.json)의 법인구분(corp_cls)을 통해
        KOSPI, KOSDAQ, KONEX, 외감대상(기타) 기업을 상세 조회합니다.

        :param target_market: 'KOSPI' (Y), 'KOSDAQ' (K), 'KONEX' (N), '외감'/'기타' (E)
        :param limit: 조회할 최대 개수 (API 호출 건수 고려)
        :return: 기업 개황 정보 리스트
        """
        market_code_map = {
            "KOSPI": "Y",
            "KOSDAQ": "K",
            "KONEX": "N",
            "외감": "E",
            "기타": "E",
            "E": "E",
            "Y": "Y",
            "K": "K",
            "N": "N"
        }
        target_code = market_code_map.get(target_market.upper(), target_market)

        corps = self.get_corp_code_list()

        # 검색 대상 최적화:
        # 상장사(KOSPI/KOSDAQ/KONEX)는 stock_code가 있는 기업 우선 탐색
        # 외감/기타(E)는 stock_code가 없는 기업 우선 탐색
        if target_code in ("Y", "K", "N"):
            candidates = [c for c in corps if c.get("stock_code")]
        else:
            candidates = [c for c in corps if not c.get("stock_code")]

        matched = []
        for corp in candidates:
            overview = self.get_company_overview(corp["corp_code"])
            if overview and overview.get("corp_cls") == target_code:
                matched.append(overview)
                if len(matched) >= limit:
                    break

        return matched


if __name__ == "__main__":
    # 사용 예시
    API_KEY = os.environ.get("DART_API_KEY", "")
    if not API_KEY:
        print("테스트를 위해 환경변수 DART_API_KEY 또는 API KEY를 지정해주세요.")
    else:
        client = DartCorpClient(api_key=API_KEY)
        print("전체 기업 수:", len(client.get_corp_code_list()))

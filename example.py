"""
DART 기업 목록 조회 사용 예시
"""

from dart_corp import DartCorpClient

def main():
    # 1. 클라이언트 초기화 (발급받은 Open DART API KEY 입력)
    API_KEY = "YOUR_OPENDART_API_KEY"
    client = DartCorpClient(api_key=API_KEY)

    print("=" * 60)
    print("1. 전체 기업 고유번호 목록 다운로드 & 파싱 (corpCode.xml)")
    print("=" * 60)
    try:
        corps = client.get_corp_code_list()
        print(f"총 등록 기업 수: {len(corps):,}개")
        print("샘플 3개:", corps[:3])
    except Exception as e:
        print(f"조회 실패 (API Key 확인 필요): {e}")

    print("\n" + "=" * 60)
    print("2. 상장사 / 비상장(외감) 1차 필터링")
    print("=" * 60)
    try:
        listed_corps = client.filter_corps_by_stock_listing(market_type="LISTED", limit=5)
        print(f"상장사 샘플: {listed_corps}")

        unlisted_corps = client.filter_corps_by_stock_listing(market_type="UNLISTED", limit=5)
        print(f"비상장/외감 샘플: {unlisted_corps}")
    except Exception as e:
        print(f"조회 실패: {e}")

    print("\n" + "=" * 60)
    print("3. 시장 구분(KOSPI, KOSDAQ, 외감)별 상세 조회 (company.json 연동)")
    print("=" * 60)
    try:
        # KOSPI 기업 3건 조회
        kospi_sample = client.get_corps_by_market("KOSPI", limit=3)
        for corp in kospi_sample:
            print(f"[{corp['corp_cls_name']}] {corp['corp_name']} ({corp['stock_code']}) - CEO: {corp['ceo_nm']}")

        # 외감/기타법인 3건 조회
        audit_sample = client.get_corps_by_market("외감", limit=3)
        for corp in audit_sample:
            print(f"[{corp['corp_cls_name']}] {corp['corp_name']} (고유번호: {corp['corp_code']}) - CEO: {corp['ceo_nm']}")
    except Exception as e:
        print(f"조회 실패: {e}")


if __name__ == "__main__":
    main()

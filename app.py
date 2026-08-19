import json
import logging
import os
import urllib.parse
from typing import Any, Dict, List, Optional
from flask import Flask, Response, jsonify, render_template, request
from dotenv import load_dotenv

import dart_services

# .env 환경변수 로드
load_dotenv()

# 로깅 설정 (print 대신 logging 모듈 사용)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dart-extractor-secret-key")


@app.route("/", methods=["GET"])
def index():
    """메인 페이지 라우트"""
    logger.info("[REQUEST] GET /")
    try:
        return render_template("index.html")
    except Exception:
        return jsonify({
            "message": "DART Audit & Corporate Data Extractor API Server is running.",
            "next_step": "Frontend template (index.html) will be added in Step 17."
        })


@app.route("/health", methods=["GET"])
def health_check():
    """
    서버 상태 및 API Key 설정 여부 확인 라우트
    (보안 규칙: API Key 자체는 노출하지 않음)
    """
    logger.info("[REQUEST] GET /health")
    api_key = os.environ.get("DART_API_KEY", "").strip()
    is_key_set = bool(api_key and api_key != "YOUR_DART_API_KEY_HERE")

    return jsonify({
        "status": "healthy",
        "api_key_configured": is_key_set
    }), 200


@app.route("/api/api-usage", methods=["GET"])
def api_usage():
    """
    오늘 DART API 누적 호출 수 및 잔여 한도(20,000회 기준)를 반환합니다.
    """
    usage = dart_services.get_today_api_usage()
    return jsonify(usage), 200


@app.route("/api/audit-info", methods=["POST"])
def api_audit_info():
    """
    기업명 또는 종목코드와 기간 조건을 입력받아 사업보고서 및 첨부 감사보고서의 외부감사 실시내용을 반환합니다.
    """
    req_json = request.get_json(silent=True) or {}
    corp_name = req_json.get("corp_name", "").strip()
    period_type = req_json.get("period_type", "recent_1").strip()
    start_year = req_json.get("start_year")
    end_year = req_json.get("end_year")

    if start_year:
        try:
            start_year = int(start_year)
        except ValueError:
            start_year = None
    if end_year:
        try:
            end_year = int(end_year)
        except ValueError:
            end_year = None

    logger.info("[REQUEST] POST /api/audit-info corp_name=%s, period=%s (%s~%s)",
                corp_name, period_type, start_year, end_year)

    if not corp_name:
        return jsonify({
            "corp_name": "",
            "report_name": None,
            "reports": [],
            "audit_contracts": [],
            "audit_details": [],
            "normalized_tables": [],
            "errors": ["기업명 또는 종목코드를 입력해주세요."]
        }), 400

    try:
        result = dart_services.get_audit_info(
            corp_name_or_query=corp_name,
            start_year=start_year,
            end_year=end_year,
            period_type=period_type
        )
        logger.info("[RESPONSE] 외부감사 정보 조회 성공 및 반환: corp_name=%s", corp_name)
        return jsonify(result), 200
    except Exception as e:
        logger.error("[ERROR] 외부감사 정보 조회 실패: %s", str(e), exc_info=True)
        return jsonify({
            "corp_name": corp_name,
            "report_name": None,
            "reports": [],
            "audit_contracts": [],
            "audit_details": [],
            "normalized_tables": [],
            "errors": [f"데이터 조회 중 서버 오류가 발생했습니다: {str(e)}"]
        }), 500


@app.route("/api/batch-audit-info", methods=["POST"])
def api_batch_audit_info():
    """
    여러 기업(시장 구분 또는 다수 기업명)의 외부감사 정보를 일괄 조회하여 반환합니다.
    """
    req_json = request.get_json(silent=True) or {}
    corp_queries = req_json.get("corps", [])
    market = req_json.get("market", "LISTED")
    limit = req_json.get("limit", 10)
    period_type = req_json.get("period_type", "recent_1").strip()
    start_year = req_json.get("start_year")
    end_year = req_json.get("end_year")

    if limit is not None:
        if str(limit).lower() in ("all", "0", "none", "전체"):
            limit = None
        else:
            try:
                limit = int(limit)
                if limit <= 0:
                    limit = None
            except ValueError:
                limit = None
    if start_year:
        try:
            start_year = int(start_year)
        except ValueError:
            start_year = None
    if end_year:
        try:
            end_year = int(end_year)
        except ValueError:
            end_year = None

    logger.info("[REQUEST] POST /api/batch-audit-info market=%s, limit=%s, corps=%s, period=%s",
                market, limit, corp_queries[:3] if corp_queries else None, period_type)

    try:
        result = dart_services.get_batch_audit_info(
            corp_queries=corp_queries if corp_queries else None,
            market=market,
            limit=limit,
            start_year=start_year,
            end_year=end_year,
            period_type=period_type
        )
        logger.info("[RESPONSE] 다수 기업 감사 정보 일괄 조회 성공: %d개사 추출", result.get("total_successful", 0))
        return jsonify(result), 200
    except Exception as e:
        logger.error("[ERROR] 다수 기업 일괄 조회 실패: %s", str(e), exc_info=True)
        return jsonify({
            "corp_name": "일괄 조회 실패",
            "report_name": None,
            "reports": [],
            "errors": [f"다수 기업 일괄 조회 중 오류 발생: {str(e)}"]
        }), 500


@app.route("/api/batch-audit-stream", methods=["POST"])
def api_batch_audit_stream():
    """
    다수 기업 일괄 감사정보 추출 시 실시간 진행률(SSE: Server-Sent Events)을 스트리밍합니다.
    """
    import concurrent.futures
    import time

    req_json = request.get_json(silent=True) or {}
    corp_queries = req_json.get("corps", [])
    market = req_json.get("market", "LISTED")
    limit = req_json.get("limit", 10)
    period_type = req_json.get("period_type", "recent_1").strip()
    start_year = req_json.get("start_year")
    end_year = req_json.get("end_year")
    exclude_securities = req_json.get("exclude_securities", True)

    if limit is not None:
        if str(limit).lower() in ("all", "0", "none", "전체"):
            limit = None
        else:
            try:
                limit = int(limit)
                if limit <= 0:
                    limit = None
            except ValueError:
                limit = None
    if start_year:
        try:
            start_year = int(start_year)
        except ValueError:
            start_year = None
    if end_year:
        try:
            end_year = int(end_year)
        except ValueError:
            end_year = None

    def generate_events():
        t_start = time.time()
        dart_services.prevent_sleep()
        dart_services.init_batch_jsonl_session(backup_previous=True)

        try:
            if corp_queries:
                target_corps = [q.strip() for q in corp_queries if q.strip()]
                if limit is not None and limit > 0:
                    target_corps = target_corps[:limit]
            else:
                corp_list_res = dart_services.get_corporation_list(
                    market=market,
                    limit=limit if (limit and limit > 0) else None,
                    exclude_securities=exclude_securities
                )
                target_corps = [c["corp_name"] for c in corp_list_res.get("corporations", [])]

            total_corps = len(target_corps)
            yield f"data: {json.dumps({'type': 'init', 'total': total_corps, 'market': market})}\n\n"

            if total_corps == 0:
                yield f"data: {json.dumps({'type': 'complete', 'total': 0, 'successful': 0, 'reports': []})}\n\n"
                return

            total_reports_count = 0
            processed_corps = []
            batch_errors = []

            def _fetch_one_corp(c_query: str) -> Dict[str, Any]:
                try:
                    return dart_services.get_audit_info(
                        corp_name_or_query=c_query,
                        start_year=start_year,
                        end_year=end_year,
                        period_type=period_type
                    )
                except Exception as exc:
                    return {"corp_name": c_query, "reports": [], "errors": [str(exc)]}

            max_workers = min(10, max(4, total_corps))
            completed_count = 0

            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
                future_to_corp = {executor.submit(_fetch_one_corp, c): c for c in target_corps}
                for future in concurrent.futures.as_completed(future_to_corp):
                    c_name = future_to_corp[future]
                    completed_count += 1
                    try:
                        info = future.result()
                        reps = info.get("reports", [])
                        resolved_cname = info.get("corp_name", c_name)
                        
                        # 1. 즉시 로컬 JSONL 파일에 1줄 append (fsync)
                        dart_services.append_batch_jsonl_record({
                            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                            "corp_name": resolved_cname,
                            "reports_count": len(reps),
                            "reports": reps,
                            "error": info.get("errors", [None])[0] if info.get("errors") else None
                        })

                        if reps:
                            total_reports_count += len(reps)
                            processed_corps.append(resolved_cname)
                        elif info.get("errors"):
                            batch_errors.extend(info.get("errors", []))

                        percent = round((completed_count / total_corps) * 100, 1)
                        elapsed = round(time.time() - t_start, 1)

                        event_payload = {
                            "type": "progress",
                            "current": completed_count,
                            "total": total_corps,
                            "percent": percent,
                            "corp_name": resolved_cname,
                            "reports_count": len(reps),
                            "successful_so_far": len(processed_corps),
                            "total_reports_so_far": total_reports_count,
                            "elapsed_sec": elapsed,
                            "new_reports": reps
                        }

                        # 체크포인트 디스크 실시간 경량 저장 (O(1) 메타데이터만 기록, 실제 데이터는 JSONL에 O(1) append됨)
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
                        cur_title = f"{m_label} 일괄 감사정보 ({len(processed_corps)}개사 완료, {total_reports_count}개 보고서)"
                        if corp_queries:
                            cur_title = f"선택 {len(processed_corps)}개사 일괄 감사정보 ({total_reports_count}개 보고서)"

                        checkpoint_payload = {
                            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                            "is_finished": False,
                            "current": completed_count,
                            "total": total_corps,
                            "percent": percent,
                            "elapsed_sec": elapsed,
                            "market": market,
                            "market_title": cur_title,
                            "report_title": f"{period_type} ({start_year or ''}~{end_year or ''})",
                            "successful_count": len(processed_corps),
                            "reports_count": total_reports_count,
                            "errors_count": len(batch_errors)
                        }
                        dart_services.save_batch_checkpoint(checkpoint_payload)

                        yield f"data: {json.dumps(event_payload, ensure_ascii=False)}\n\n"
                    except Exception as exc:
                        batch_errors.append(f"[{c_name}] {str(exc)}")

            total_time = round(time.time() - t_start, 1)
            summary_title = f"{m_label} 일괄 감사정보 (총 {len(processed_corps)}개 기업, {total_reports_count}개 보고서)"
            if corp_queries:
                summary_title = f"선택 {len(processed_corps)}개사 일괄 감사정보 ({total_reports_count}개 보고서)"

            final_data = {
                "corp_name": summary_title,
                "report_name": f"{period_type} ({start_year or ''}~{end_year or ''})",
                "processed_corps_count": len(processed_corps),
                "total_requested": total_corps,
                "total_successful": len(processed_corps),
                "total_reports": total_reports_count,
                "errors_count": len(batch_errors),
                "elapsed_sec": total_time,
                "has_batch_file": True
            }

            # 최종 완료 체크포인트 저장 (경량 메타데이터)
            dart_services.save_batch_checkpoint({
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "is_finished": True,
                "current": total_corps,
                "total": total_corps,
                "percent": 100.0,
                "elapsed_sec": total_time,
                "market": market,
                "market_title": summary_title,
                "report_title": f"{period_type} ({start_year or ''}~{end_year or ''})",
                "successful_count": len(processed_corps),
                "reports_count": total_reports_count,
                "errors_count": len(batch_errors),
                "has_batch_file": True
            })

            yield f"data: {json.dumps({'type': 'complete', 'final_data': final_data}, ensure_ascii=False)}\n\n"

        finally:
            dart_services.allow_sleep()

    return Response(generate_events(), mimetype="text/event-stream")


@app.route("/api/download-batch-csv", methods=["GET", "POST"])
def api_download_batch_csv():
    """
    서버 로컬에 스트리밍 저장된 batch_stream_results.jsonl 파일로부터
    브라우저 메모리 부하 없이 즉시 CSV를 고속 스트리밍 다운로드합니다.
    """
    req_args = request.args or {}
    req_json = request.get_json(silent=True) or {}
    download_type = req_args.get("type") or req_json.get("type", "long")
    download_type = str(download_type).strip().lower()
    base_filename = req_args.get("filename") or req_json.get("filename", "다수기업_외부감사_통합")
    base_filename = str(base_filename).strip()

    out_filename = f"{base_filename}_{download_type}.csv"
    encoded_filename = urllib.parse.quote(out_filename)
    headers = {
        "Content-Type": "text/csv; charset=utf-8-sig",
        "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}",
        "Cache-Control": "no-cache"
    }

    logger.info("[RESPONSE] 서버 JSONL 기반 고속 CSV 스트리밍 다운로드 시작: %s", out_filename)
    return Response(
        dart_services.stream_batch_csv_from_jsonl(download_type),
        headers=headers,
        mimetype="text/csv"
    )


@app.route("/api/batch-checkpoint", methods=["GET"])
def api_get_batch_checkpoint():
    """
    최근 실행 중이거나 완료된 일괄 다운로드 체크포인트 데이터를 반환합니다.
    """
    checkpoint = dart_services.load_batch_checkpoint()
    if not checkpoint:
        return jsonify({"has_checkpoint": False, "checkpoint": None}), 200
    return jsonify({"has_checkpoint": True, "checkpoint": checkpoint}), 200


@app.route("/api/batch-checkpoint/clear", methods=["POST"])
def api_clear_batch_checkpoint():
    """
    저장된 체크포인트를 초기화합니다.
    """
    dart_services.clear_batch_checkpoint()
    return jsonify({"success": True, "message": "체크포인트가 초기화되었습니다."}), 200


@app.route("/api/corp-list", methods=["POST"])
def api_corp_list():
    """
    상장구분(KOSPI, KOSDAQ, 외감대상 등) 기준 기업 리스트를 조회하여 반환합니다.
    """
    req_json = request.get_json(silent=True) or {}
    market = req_json.get("market", "ALL")
    limit = req_json.get("limit", 100)

    # limit 값이 None 또는 숫자로 파싱
    if limit is not None:
        try:
            limit = int(limit)
        except ValueError:
            limit = 100

    logger.info("[REQUEST] POST /api/corp-list market=%s, limit=%s", market, limit)

    try:
        result = dart_services.get_corporation_list(market=market, limit=limit)
        logger.info("[RESPONSE] 기업 리스트 조회 성공 및 반환: count=%d", result.get("count", 0))
        return jsonify(result), 200
    except Exception as e:
        logger.error("[ERROR] 기업 리스트 조회 실패: %s", str(e), exc_info=True)
        return jsonify({
            "filters": {"market": market},
            "count": 0,
            "corporations": [],
            "errors": [f"기업 리스트 조회 중 오류 발생: {str(e)}"]
        }), 500


@app.route("/api/download-csv", methods=["POST"])
def api_download_csv():
    """
    조회된 JSON 데이터를 Raw CSV 및 Long-form CSV로 변환하여 파일 다운로드를 제공합니다.
    """
    req_json = request.get_json(silent=True) or {}
    data = req_json.get("data", {})
    download_type = req_json.get("type", "raw").strip().lower()
    base_filename = req_json.get("filename", "dart_data").strip()

    logger.info("[REQUEST] POST /api/download-csv type=%s, filename=%s", download_type, base_filename)

    if not data:
        return jsonify({"error": "다운로드할 데이터가 비어있습니다."}), 400

    try:
        if download_type == "long":
            csv_content = dart_services.convert_to_long_form_csv(data)
            out_filename = f"{base_filename}_long_form.csv"
        else:
            csv_content = dart_services.convert_to_raw_csv(data)
            out_filename = f"{base_filename}_raw.csv"

        # 한글 파일명 헤더 인코딩 처리
        encoded_filename = urllib.parse.quote(out_filename)
        headers = {
            "Content-Type": "text/csv; charset=utf-8-sig",
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}"
        }

        logger.info("[RESPONSE] CSV 파일 생성 및 다운로드 스트림 반환: %s", out_filename)
        return Response(csv_content.encode("utf-8-sig"), headers=headers)

    except Exception as e:
        logger.error("[ERROR] CSV 다운로드 변환 실패: %s", str(e), exc_info=True)
        return jsonify({"error": f"CSV 변환 중 오류 발생: {str(e)}"}), 500


if __name__ == "__main__":
    is_debug = os.environ.get("FLASK_DEBUG", "false").lower() in ("true", "1")
    logger.info(f"[START] Flask server starting on port 5000 (debug={is_debug})")
    app.run(host="0.0.0.0", port=5000, debug=is_debug)

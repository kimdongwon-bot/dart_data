/**
 * DART Audit & Corporate Data Extractor - Frontend Logic
 * Vanilla JavaScript (Single & High-Speed Parallel Batch Streaming, Real-time Progress Bar, CSV Blob Download)
 */

document.addEventListener("DOMContentLoaded", () => {
    console.log("[PAGE] 페이지 로드 완료");

    // ==========================================
    // State Management
    // ==========================================
    const state = {
        currentAuditData: null,
        selectedReportIndex: 0,
        currentBatchData: null,
        currentCorpData: null,
        checkpointData: null
    };

    let wakeLockSentinel = null;

    async function requestWakeLock() {
        if ("wakeLock" in navigator) {
            try {
                wakeLockSentinel = await navigator.wakeLock.request("screen");
                console.log("[POWER] 브라우저 Screen Wake Lock 활성화 성공 (화면 꺼짐 및 절전 방지)");
            } catch (err) {
                console.warn("[POWER] Wake Lock 활성화 실패:", err);
            }
        }
    }

    function releaseWakeLock() {
        if (wakeLockSentinel) {
            wakeLockSentinel.release().then(() => {
                wakeLockSentinel = null;
                console.log("[POWER] 브라우저 Screen Wake Lock 해제");
            }).catch(e => console.warn(e));
        }
    }

    // ==========================================
    // DOM Elements
    // ==========================================
    const statusDot = document.getElementById("status-dot");
    const statusText = document.getElementById("status-text");
    const alertBanner = document.getElementById("alert-banner");
    const alertMessage = document.getElementById("alert-message");
    const alertCloseBtn = document.getElementById("alert-close-btn");

    // Checkpoint Banner Elements
    const checkpointBanner = document.getElementById("checkpoint-banner");
    const checkpointMessage = document.getElementById("checkpoint-message");
    const checkpointRestoreBtn = document.getElementById("checkpoint-restore-btn");
    const checkpointClearBtn = document.getElementById("checkpoint-clear-btn");

    // Navigation Tabs (3 Tabs)
    const tabAuditBtn = document.getElementById("tab-audit-btn");
    const tabBatchBtn = document.getElementById("tab-batch-btn");
    const tabCorpBtn = document.getElementById("tab-corp-btn");
    const panelAudit = document.getElementById("panel-audit");
    const panelBatch = document.getElementById("panel-batch");
    const panelCorp = document.getElementById("panel-corp");

    // 1. Audit Info Section
    const auditSearchForm = document.getElementById("audit-search-form");
    const auditCorpInput = document.getElementById("audit-corp-input");
    const auditPeriodType = document.getElementById("audit-period-type");
    const customPeriodGroup = document.getElementById("custom-period-group");
    const auditStartYear = document.getElementById("audit-start-year");
    const auditEndYear = document.getElementById("audit-end-year");
    const auditSearchBtn = document.getElementById("audit-search-btn");
    const auditSpinner = document.getElementById("audit-spinner");
    const auditResultsWrapper = document.getElementById("audit-results-wrapper");
    const auditTargetTitle = document.getElementById("audit-target-title");
    const auditReportBadge = document.getElementById("audit-report-badge");
    const reportTabsBar = document.getElementById("report-tabs-bar");
    const summaryTableTitle = document.getElementById("summary-table-title");
    const contractsTableTitle = document.getElementById("contracts-table-title");
    const auditContractsCard = document.getElementById("audit-contracts-card");
    const auditContractsTbody = document.getElementById("audit-contracts-tbody");
    const auditSummaryTableCard = document.getElementById("audit-summary-table-card");
    const auditSummaryTbody = document.getElementById("audit-summary-tbody");
    const auditNormalizedTablesContainer = document.getElementById("audit-normalized-tables-container");
    const auditDownloadRawBtn = document.getElementById("audit-download-raw-btn");
    const auditDownloadLongBtn = document.getElementById("audit-download-long-btn");

    // 2. Batch Audit Info Section
    const batchSearchForm = document.getElementById("batch-search-form");
    const batchTargetType = document.getElementById("batch-target-type");
    const batchMarketGroup = document.getElementById("batch-market-group");
    const batchMarketSelect = document.getElementById("batch-market-select");
    const batchLimitGroup = document.getElementById("batch-limit-group");
    const batchLimitSelect = document.getElementById("batch-limit-select");
    const batchManualGroup = document.getElementById("batch-manual-group");
    const batchCorpsTextarea = document.getElementById("batch-corps-textarea");
    const batchExcludeSecurities = document.getElementById("batch-exclude-securities");
    const batchPeriodType = document.getElementById("batch-period-type");
    const batchCustomPeriodGroup = document.getElementById("batch-custom-period-group");
    const batchStartYear = document.getElementById("batch-start-year");
    const batchEndYear = document.getElementById("batch-end-year");
    const batchSearchBtn = document.getElementById("batch-search-btn");
    const batchSpinner = document.getElementById("batch-spinner");
    const batchProgressCard = document.getElementById("batch-progress-card");
    const batchProgressFill = document.getElementById("batch-progress-fill");
    const batchProgressPercent = document.getElementById("batch-progress-percent");
    const batchProgressStats = document.getElementById("batch-progress-stats");
    const batchProgressTime = document.getElementById("batch-progress-time");
    const batchResultsWrapper = document.getElementById("batch-results-wrapper");
    const batchTargetTitle = document.getElementById("batch-target-title");
    const batchCountBadge = document.getElementById("batch-count-badge");
    const batchSummaryTbody = document.getElementById("batch-summary-tbody");
    const batchDownloadRawBtn = document.getElementById("batch-download-raw-btn");
    const batchDownloadLongBtn = document.getElementById("batch-download-long-btn");

    // 3. Corp List Section
    const corpFilterForm = document.getElementById("corp-filter-form");
    const marketSelect = document.getElementById("market-select");
    const limitInput = document.getElementById("limit-input");
    const corpFilterBtn = document.getElementById("corp-filter-btn");
    const corpSpinner = document.getElementById("corp-spinner");
    const corpResultsWrapper = document.getElementById("corp-results-wrapper");
    const corpCountBadge = document.getElementById("corp-count-badge");
    const corpTableTbody = document.getElementById("corp-table-tbody");
    const corpDownloadRawBtn = document.getElementById("corp-download-raw-btn");
    const corpDownloadLongBtn = document.getElementById("corp-download-long-btn");

    // Period Type Toggle (Single)
    auditPeriodType.addEventListener("change", () => {
        if (auditPeriodType.value === "custom") {
            customPeriodGroup.classList.remove("hidden");
        } else {
            customPeriodGroup.classList.add("hidden");
        }
    });

    // Period Type Toggle (Batch)
    batchPeriodType.addEventListener("change", () => {
        if (batchPeriodType.value === "custom") {
            batchCustomPeriodGroup.classList.remove("hidden");
        } else {
            batchCustomPeriodGroup.classList.add("hidden");
        }
    });

    // Batch Target Type Toggle
    batchTargetType.addEventListener("change", () => {
        if (batchTargetType.value === "manual") {
            batchManualGroup.classList.remove("hidden");
            batchMarketGroup.classList.add("hidden");
            batchLimitGroup.classList.add("hidden");
        } else {
            batchManualGroup.classList.add("hidden");
            batchMarketGroup.classList.remove("hidden");
            batchLimitGroup.classList.remove("hidden");
        }
    });

    // ==========================================
    // UI Helpers & Error Handling
    // ==========================================
    function showAlert(msg) {
        alertMessage.textContent = msg;
        alertBanner.classList.remove("hidden");
    }

    function hideAlert() {
        alertBanner.classList.add("hidden");
    }

    alertCloseBtn.addEventListener("click", hideAlert);

    const apiUsageText = document.getElementById("api-usage-text");

    function updateApiUsageBadge() {
        fetch("/api/api-usage")
            .then(res => res.json())
            .then(data => {
                if (data && apiUsageText) {
                    const count = data.count || 0;
                    const limit = data.limit || 20000;
                    const remaining = data.remaining || (limit - count);
                    apiUsageText.innerHTML = `오늘 API 호출: <strong>${count.toLocaleString()}</strong> / ${limit.toLocaleString()}회 (잔여: ${remaining.toLocaleString()}회)`;
                }
            })
            .catch(err => {
                console.warn("[USAGE] API 사용량 조회 실패:", err);
            });
    }

    function checkServerHealth() {
        updateApiUsageBadge();
        fetch("/health")
            .then(res => res.json())
            .then(data => {
                if (data.status === "healthy") {
                    if (data.api_key_configured) {
                        statusDot.className = "status-indicator online";
                        statusText.textContent = "DART API 연결 정상 (인증키 설정됨)";
                    } else {
                        statusDot.className = "status-indicator warning";
                        statusText.textContent = "주의: .env에 DART API Key를 입력해주세요.";
                        showAlert(".env 파일에 유효한 DART_API_KEY가 설정되지 않았습니다.");
                    }
                }
            })
            .catch(err => {
                console.error("[ERROR] 서버 헬스 체크 실패:", err);
                statusDot.className = "status-indicator warning";
                statusText.textContent = "서버 연결 실패";
                showAlert("백엔드 서버와 통신할 수 없습니다.");
            });
    }

    // 15초마다 주기적으로 API 사용량 갱신
    setInterval(updateApiUsageBadge, 15000);

    // ==========================================
    // Tab Switching (3 Tabs)
    // ==========================================
    function switchTab(activeBtn, activePanel) {
        [tabAuditBtn, tabBatchBtn, tabCorpBtn].forEach(b => {
            b.classList.remove("active");
            b.setAttribute("aria-selected", "false");
        });
        [panelAudit, panelBatch, panelCorp].forEach(p => {
            p.classList.remove("active");
            p.classList.add("hidden");
        });
        activeBtn.classList.add("active");
        activeBtn.setAttribute("aria-selected", "true");
        activePanel.classList.remove("hidden");
        activePanel.classList.add("active");
        hideAlert();
    }

    tabAuditBtn.addEventListener("click", () => switchTab(tabAuditBtn, panelAudit));
    tabBatchBtn.addEventListener("click", () => switchTab(tabBatchBtn, panelBatch));
    tabCorpBtn.addEventListener("click", () => switchTab(tabCorpBtn, panelCorp));

    // Sample Search Chips
    document.querySelectorAll(".sample-chip").forEach(chip => {
        chip.addEventListener("click", () => {
            auditCorpInput.value = chip.getAttribute("data-query");
            auditSearchForm.dispatchEvent(new Event("submit"));
        });
    });

    function formatNumber(val) {
        if (typeof val === "number") return val.toLocaleString();
        if (!val || val === "-") return "-";
        const num = Number(String(val).replace(/,/g, ''));
        return !isNaN(num) ? num.toLocaleString() : val;
    }

    // ==========================================
    // 1. Single Audit Info Search
    // ==========================================
    auditSearchForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        hideAlert();
        const corpName = auditCorpInput.value.trim();
        if (!corpName) return;

        const periodType = auditPeriodType.value;
        const startYear = auditStartYear.value ? parseInt(auditStartYear.value, 10) : null;
        const endYear = auditEndYear.value ? parseInt(auditEndYear.value, 10) : null;

        console.log(`[SEARCH] 감사 정보 파싱 요청 (${corpName}, 기간: ${periodType})`);
        auditSearchBtn.disabled = true;
        auditSpinner.classList.remove("hidden");

        try {
            const res = await fetch("/api/audit-info", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    corp_name: corpName,
                    period_type: periodType,
                    start_year: startYear,
                    end_year: endYear
                })
            });
            const data = await res.json();

            if (!res.ok || (data.errors && data.errors.length > 0 && (!data.reports || data.reports.length === 0))) {
                const errMsg = (data.errors && data.errors.join(", ")) || "감사 정보를 가져오지 못했습니다.";
                showAlert(errMsg);
                return;
            }

            state.currentAuditData = data;
            state.selectedReportIndex = 0;
            renderMultiPeriodAuditResults(data);
        } catch (err) {
            console.error("[ERROR] 감사 정보 조회 네트워크 에러:", err);
            showAlert("서버 요청 중 오류가 발생했습니다.");
        } finally {
            auditSearchBtn.disabled = false;
            auditSpinner.classList.add("hidden");
            updateApiUsageBadge();
        }
    });

    function renderMultiPeriodAuditResults(data) {
        auditTargetTitle.textContent = `${data.corp_name} 외부감사 실시내용`;
        auditReportBadge.textContent = data.report_name || "최근 사업보고서";
        auditResultsWrapper.classList.remove("hidden");

        const reports = data.reports || [];

        reportTabsBar.innerHTML = "";
        if (reports.length > 1) {
            reportTabsBar.classList.remove("hidden");
            reports.forEach((rep, idx) => {
                const pill = document.createElement("button");
                pill.type = "button";
                pill.className = `report-tab-pill ${idx === state.selectedReportIndex ? 'active' : ''}`;
                pill.textContent = rep.report_name;
                pill.addEventListener("click", () => {
                    state.selectedReportIndex = idx;
                    document.querySelectorAll(".report-tab-pill").forEach(p => p.classList.remove("active"));
                    pill.classList.add("active");
                    renderSingleReportView(reports[idx]);
                });
                reportTabsBar.appendChild(pill);
            });
        } else {
            reportTabsBar.classList.add("hidden");
        }

        const currentReport = reports.length > 0 ? reports[state.selectedReportIndex] : data;
        renderSingleReportView(currentReport);
    }

    function renderSingleReportView(rep) {
        summaryTableTitle.textContent = `1. 직급별 감사인 투입현황 및 감사시간 (${rep.report_name || '외부감사 실시내용'})`;
        contractsTableTitle.textContent = `2. 사업연도별 감사계약 및 실제수행내역 (${rep.report_name || '보수 및 감사시간'})`;

        // 1. 직급별 감사인 투입현황 및 감사시간
        auditSummaryTbody.innerHTML = "";
        if (rep.audit_details && rep.audit_details.length > 0) {
            rep.audit_details.forEach(item => {
                const tr = document.createElement("tr");
                const isTotalRow = item.rank.includes("합계");
                const interimHours = item.stage_interim?.hours ?? 0;
                const finalHours = item.stage_final?.hours ?? 0;
                const totalHours = item.total_hours ?? (interimHours + finalHours);

                tr.innerHTML = `
                    <td>${isTotalRow ? `<strong>${item.rank}</strong>` : item.rank}</td>
                    <td class="num">${isTotalRow ? `<strong>${formatNumber(item.personnel)}</strong>` : formatNumber(item.personnel)}</td>
                    <td class="num">${formatNumber(interimHours)}</td>
                    <td class="num">${formatNumber(finalHours)}</td>
                    <td class="num"><strong style="color: ${isTotalRow ? '#0284c7' : 'inherit'};">${formatNumber(totalHours)}</strong></td>
                `;
                if (isTotalRow) tr.style.backgroundColor = "#f0fdf4";
                auditSummaryTbody.appendChild(tr);
            });
            auditSummaryTableCard.classList.remove("hidden");
        } else {
            auditSummaryTbody.innerHTML = `<tr><td colspan="5" class="center" style="padding: 16px; color: #64748b;">직급별 세부 투입내역이 별도 분리 공시되지 않았습니다.</td></tr>`;
        }

        // 2. 감사계약 및 실제수행내역
        auditContractsTbody.innerHTML = "";
        if (rep.audit_contracts && rep.audit_contracts.length > 0) {
            rep.audit_contracts.forEach(item => {
                const tr = document.createElement("tr");
                tr.innerHTML = `
                    <td class="center"><strong>${item.year || '-'}</strong></td>
                    <td class="center">${item.auditor || '-'}</td>
                    <td>${item.content || '-'}</td>
                    <td class="num">${formatNumber(item.contract_fee)}</td>
                    <td class="num"><strong>${formatNumber(item.contract_hours)}</strong></td>
                    <td class="num">${formatNumber(item.actual_fee)}</td>
                    <td class="num"><strong>${formatNumber(item.actual_hours)}</strong></td>
                `;
                auditContractsTbody.appendChild(tr);
            });
            auditContractsCard.classList.remove("hidden");
        } else {
            auditContractsCard.classList.add("hidden");
        }

        // 3. 세부 공시 테이블들
        auditNormalizedTablesContainer.innerHTML = "";
        if (rep.normalized_tables && rep.normalized_tables.length > 0) {
            rep.normalized_tables.forEach((tbl, idx) => {
                if (!tbl.data || tbl.data.length === 0) return;
                const card = document.createElement("div");
                card.className = "table-card";
                const title = document.createElement("h3");
                title.textContent = `3.${idx + 1} 감사 공시 세부 테이블 (표 #${tbl.table_id + 1})`;
                card.appendChild(title);

                const tableResp = document.createElement("div");
                tableResp.className = "table-responsive";
                const table = document.createElement("table");
                table.className = "data-table";

                const thead = document.createElement("thead");
                const headRow = document.createElement("tr");
                tbl.columns.forEach(col => {
                    const th = document.createElement("th");
                    th.textContent = col;
                    headRow.appendChild(th);
                });
                thead.appendChild(headRow);
                table.appendChild(thead);

                const tbody = document.createElement("tbody");
                tbl.data.forEach(row => {
                    const tr = document.createElement("tr");
                    tbl.columns.forEach(col => {
                        const td = document.createElement("td");
                        const val = row[col];
                        if (typeof val === "number") {
                            td.className = "num";
                            td.textContent = val.toLocaleString();
                        } else {
                            td.textContent = val !== null && val !== undefined ? val : "-";
                        }
                        tr.appendChild(td);
                    });
                    tbody.appendChild(tr);
                });
                table.appendChild(tbody);
                tableResp.appendChild(table);
                card.appendChild(tableResp);
                auditNormalizedTablesContainer.appendChild(card);
            });
        }
    }

    // ==========================================
    // 2. High-Speed Parallel Batch Audit Info (SSE Streaming)
    // ==========================================
    batchSearchForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        hideAlert();

        const targetType = batchTargetType.value;
        const periodType = batchPeriodType.value;
        const excludeSec = batchExcludeSecurities ? batchExcludeSecurities.checked : true;
        const startYear = batchStartYear?.value ? parseInt(batchStartYear.value, 10) : null;
        const endYear = batchEndYear?.value ? parseInt(batchEndYear.value, 10) : null;

        let payload = {
            period_type: periodType,
            exclude_securities: excludeSec,
            start_year: startYear,
            end_year: endYear
        };

        if (targetType === "manual") {
            const rawText = batchCorpsTextarea.value.trim();
            if (!rawText) {
                showAlert("추출할 기업명 목록을 입력해주세요.");
                return;
            }
            const corps = rawText.split(/[\n,]+/).map(s => s.trim()).filter(Boolean);
            if (corps.length === 0) {
                showAlert("올바른 기업명을 최소 1개 이상 입력해주세요.");
                return;
            }
            payload.corps = corps;
            payload.limit = corps.length;
        } else {
            payload.market = batchMarketSelect.value;
            const limVal = batchLimitSelect.value;
            payload.limit = limVal === "all" ? "all" : (parseInt(limVal, 10) || 10);
        }

        console.log("[BATCH] 고속 병렬 스트리밍 일괄 추출 시작:", payload);
        batchSearchBtn.disabled = true;
        batchSpinner.classList.remove("hidden");
        batchProgressCard.classList.remove("hidden");
        batchResultsWrapper.classList.remove("hidden");
        batchSummaryTbody.innerHTML = "";

        batchProgressFill.style.width = "0%";
        batchProgressPercent.textContent = "0%";
        batchProgressStats.textContent = "병렬 스레드 가동 및 기업 목록 초기화 중...";
        batchProgressTime.textContent = "소요 시간: 0.0초";

        // 절전 모드 방지
        await requestWakeLock();

        // 스트림 중단 대비 인메모리 수집기
        const accumulatedReports = [];
        const accumulatedCorps = new Set();
        let lastReportTitle = "일괄 감사정보 추출";

        try {
            const res = await fetch("/api/batch-audit-stream", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });

            if (!res.ok) {
                throw new Error("서버 스트리밍 연결 실패");
            }

            const reader = res.body.getReader();
            const decoder = new TextDecoder("utf-8");
            let buffer = "";

            while (true) {
                const { value, done } = await reader.read();
                if (done) break;

                buffer += decoder.decode(value, { stream: true });
                const lines = buffer.split("\n\n");
                buffer = lines.pop(); // 남은 불완전 청크 유지

                for (const line of lines) {
                    if (!line.startsWith("data: ")) continue;
                    try {
                        const event = JSON.parse(line.slice(6));

                        if (event.type === "init") {
                            batchTargetTitle.textContent = `${event.market || '상장사'} 일괄 감사정보 추출 중...`;
                            batchProgressStats.textContent = `총 ${event.total}개 기업 대상 병렬 추출 준비 완료`;
                        } else if (event.type === "progress") {
                            batchProgressFill.style.width = `${event.percent}%`;
                            batchProgressPercent.textContent = `${event.percent}%`;
                            batchProgressStats.textContent = `${event.current} / ${event.total} 기업 완료 (${event.successful_so_far}개사 성공) - ${event.corp_name}`;
                            batchProgressTime.textContent = `소요 시간: ${event.elapsed_sec}초`;

                            // 실시간 요약 테이블 행 추가 및 로컬 누적
                            if (event.new_reports && event.new_reports.length > 0) {
                                event.new_reports.forEach(rep => {
                                    accumulatedReports.push(rep);
                                    if (rep.corp_name) accumulatedCorps.add(rep.corp_name);

                                    const tr = document.createElement("tr");
                                    const corpNm = rep.corp_name || event.corp_name || "-";
                                    const repNm = rep.report_name || "-";

                                    const currentContract = rep.audit_contracts?.find(c => String(c.year).includes("당기")) || rep.audit_contracts?.[0] || {};
                                    const auditor = currentContract.auditor || "-";
                                    const contractFee = currentContract.contract_fee || 0;
                                    const actualHours = currentContract.actual_hours || 0;

                                    const totalRank = rep.audit_details?.find(d => d.rank.includes("합계")) || {};
                                    const totalPersonnel = totalRank.personnel || 0;
                                    const totalHours = totalRank.total_hours || 0;

                                    tr.innerHTML = `
                                        <td><strong>${corpNm}</strong></td>
                                        <td>${repNm}</td>
                                        <td class="center">${auditor}</td>
                                        <td class="num">${formatNumber(totalPersonnel)}</td>
                                        <td class="num"><strong style="color: #0284c7;">${formatNumber(totalHours)}</strong></td>
                                        <td class="num">${formatNumber(contractFee)}</td>
                                        <td class="num"><strong>${formatNumber(actualHours)}</strong></td>
                                    `;
                                    batchSummaryTbody.appendChild(tr);
                                });
                            }
                        } else if (event.type === "complete") {
                            batchProgressFill.style.width = "100%";
                            batchProgressPercent.textContent = "100%";
                            batchProgressStats.textContent = `완료! 총 ${event.final_data?.total_successful || 0}개사 (${event.final_data?.reports?.length || 0}개 보고서) 추출 성공`;
                            batchProgressTime.textContent = `총 소요 시간: ${event.final_data?.elapsed_sec || 0}초`;
                            batchTargetTitle.textContent = event.final_data?.corp_name || "일괄 감사정보 추출 완료";
                            batchCountBadge.textContent = `${event.final_data?.total_successful || 0}개사 완료`;

                            state.currentBatchData = event.final_data;
                        }
                    } catch (pErr) {
                        console.warn("[WARN] SSE 청크 파싱 건너뜀:", pErr);
                    }
                }
            }
        } catch (err) {
            console.error("[ERROR] 일괄 감사 정보 스트리밍 에러:", err);

            // 비정상 종료 시에도 지금까지 수집된 데이터를 보존하여 바로 다운로드 가능하게 유지
            if (accumulatedReports.length > 0) {
                const rescuedData = {
                    corp_name: `부분 수집 일괄 감사정보 (${accumulatedCorps.size}개사 완료, ${accumulatedReports.length}개 보고서)`,
                    report_name: `${payload.period_type} (${payload.start_year || ''}~${payload.end_year || ''})`,
                    processed_corps: Array.from(accumulatedCorps),
                    total_requested: payload.limit || accumulatedCorps.size,
                    total_successful: accumulatedCorps.size,
                    reports: accumulatedReports,
                    errors: [`연결 중단됨: ${err.message}`],
                    elapsed_sec: 0
                };
                state.currentBatchData = rescuedData;
                batchCountBadge.textContent = `${accumulatedCorps.size}개사 수집됨 (다운로드 가능)`;
                showAlert(`네트워크 연결이 일시 중단되었으나, 지금까지 수집된 ${accumulatedCorps.size}개사 (${accumulatedReports.length}개 보고서) 데이터는 보존되었습니다. 우측 상단 CSV 다운로드 버튼으로 즉시 저장할 수 있습니다.`);
            } else {
                showAlert("일괄 추출 중 네트워크 연결이 끊어졌거나 오류가 발생했습니다.");
            }
        } finally {
            releaseWakeLock();
            batchSearchBtn.disabled = false;
            batchSpinner.classList.add("hidden");
            updateApiUsageBadge();
            checkCheckpoint();
        }
    });

    // ==========================================
    // Checkpoint Management (Resume & Restore)
    // ==========================================
    async function checkCheckpoint() {
        try {
            const res = await fetch("/api/batch-checkpoint");
            const data = await res.json();
            if (data.has_checkpoint && data.checkpoint && data.checkpoint.final_data) {
                const cp = data.checkpoint;
                const reportsCount = cp.final_data.reports?.length || 0;
                const corpsCount = cp.final_data.processed_corps?.length || 0;

                if (reportsCount > 0) {
                    state.checkpointData = cp.final_data;
                    const statusStr = cp.is_finished ? "추출 완료" : "진행 중단";
                    checkpointMessage.innerHTML = `<strong>[${statusStr}]</strong> 이전에 수집된 일괄 감사 데이터(<strong>${corpsCount}개사, ${reportsCount}개 보고서</strong>, 저장시각: ${cp.timestamp || '-'})가 디스크에 안전하게 보관되어 있습니다.`;
                    checkpointBanner.classList.remove("hidden");
                    return;
                }
            }
            checkpointBanner.classList.add("hidden");
        } catch (err) {
            console.warn("[CHECKPOINT] 체크포인트 확인 실패:", err);
        }
    }

    checkpointRestoreBtn.addEventListener("click", () => {
        if (!state.checkpointData) return;
        state.currentBatchData = state.checkpointData;
        renderBatchDataFromCheckpoint(state.checkpointData);
        showAlert("💾 이전 체크포인트 데이터를 성공적으로 복원했습니다. CSV 다운로드가 가능합니다.");
    });

    checkpointClearBtn.addEventListener("click", async () => {
        try {
            await fetch("/api/batch-checkpoint/clear", { method: "POST" });
            checkpointBanner.classList.add("hidden");
            state.checkpointData = null;
            showAlert("체크포인트 기록이 초기화되었습니다.");
        } catch (err) {
            console.error("체크포인트 초기화 실패:", err);
        }
    });

    function renderBatchDataFromCheckpoint(data) {
        batchProgressCard.classList.add("hidden");
        batchResultsWrapper.classList.remove("hidden");
        batchSummaryTbody.innerHTML = "";

        batchTargetTitle.textContent = data.corp_name || "복원된 일괄 감사정보";
        batchCountBadge.textContent = `${data.total_successful || data.processed_corps?.length || 0}개사 완료`;

        if (data.reports && data.reports.length > 0) {
            data.reports.forEach(rep => {
                const tr = document.createElement("tr");
                const corpNm = rep.corp_name || "-";
                const repNm = rep.report_name || "-";

                const currentContract = rep.audit_contracts?.find(c => String(c.year).includes("당기")) || rep.audit_contracts?.[0] || {};
                const auditor = currentContract.auditor || "-";
                const contractFee = currentContract.contract_fee || 0;
                const actualHours = currentContract.actual_hours || 0;

                const totalRank = rep.audit_details?.find(d => d.rank.includes("합계")) || {};
                const totalPersonnel = totalRank.personnel || 0;
                const totalHours = totalRank.total_hours || 0;

                tr.innerHTML = `
                    <td><strong>${corpNm}</strong></td>
                    <td>${repNm}</td>
                    <td class="center">${auditor}</td>
                    <td class="num">${formatNumber(totalPersonnel)}</td>
                    <td class="num"><strong style="color: #0284c7;">${formatNumber(totalHours)}</strong></td>
                    <td class="num">${formatNumber(contractFee)}</td>
                    <td class="num"><strong>${formatNumber(actualHours)}</strong></td>
                `;
                batchSummaryTbody.appendChild(tr);
            });
        }
    }

    // ==========================================
    // 3. Corporate List Filter
    // ==========================================
    corpFilterForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        hideAlert();
        const market = marketSelect.value;
        const limit = parseInt(limitInput.value, 10) || 50;

        corpFilterBtn.disabled = true;
        corpSpinner.classList.remove("hidden");

        try {
            const res = await fetch("/api/corp-list", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ market: market, limit: limit })
            });
            const data = await res.json();

            if (!res.ok || (data.errors && data.errors.length > 0 && data.corporations.length === 0)) {
                const errMsg = data.errors?.join(", ") || "기업 리스트를 조회하지 못했습니다.";
                showAlert(errMsg);
                return;
            }

            state.currentCorpData = data;
            renderCorpResults(data);
        } catch (err) {
            console.error("[ERROR] 기업 목록 조회 에러:", err);
            showAlert("기업 목록 조회 중 오류가 발생했습니다.");
        } finally {
            corpFilterBtn.disabled = false;
            corpSpinner.classList.add("hidden");
        }
    });

    function renderCorpResults(data) {
        corpCountBadge.textContent = `${data.count.toLocaleString()}건`;
        corpResultsWrapper.classList.remove("hidden");

        corpTableTbody.innerHTML = "";
        if (data.corporations && data.corporations.length > 0) {
            data.corporations.forEach(corp => {
                const tr = document.createElement("tr");
                const isListed = !!corp.stock_code;
                tr.innerHTML = `
                    <td class="center"><code>${corp.corp_code}</code></td>
                    <td><strong>${corp.corp_name}</strong></td>
                    <td class="center">${corp.stock_code ? `<code>${corp.stock_code}</code>` : '<span class="text-muted">-</span>'}</td>
                    <td class="center">
                        <span class="badge ${isListed ? '' : 'count-badge'}">
                            ${isListed ? '상장사' : '비상장/외감'}
                        </span>
                    </td>
                    <td class="center">${corp.modify_date || '-'}</td>
                `;
                corpTableTbody.appendChild(tr);
            });
        } else {
            corpTableTbody.innerHTML = `<tr><td colspan="5" class="center">조건에 맞는 기업이 없습니다.</td></tr>`;
        }
    }

    // ==========================================
    // 4. CSV Blob Download Action
    // ==========================================
    async function handleDownload(data, type, defaultFilename) {
        if (!data) {
            showAlert("다운로드할 데이터가 없습니다.");
            return;
        }

        console.log(`[DOWNLOAD] CSV 다운로드 요청 (타입: ${type === 'long' ? 'Long-form' : 'Raw'})`);

        try {
            const res = await fetch("/api/download-csv", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    data: data,
                    type: type,
                    filename: defaultFilename
                })
            });

            if (!res.ok) {
                const err = await res.json();
                throw new Error(err.error || "CSV 생성 실패");
            }

            const disp = res.headers.get("Content-Disposition");
            let filename = `${defaultFilename}_${type}.csv`;
            if (disp && disp.includes("filename*=")) {
                filename = decodeURIComponent(disp.split("filename*=")[1].replace(/UTF-8''/i, '').replace(/["']/g, ''));
            }

            const blob = await res.blob();
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.style.display = "none";
            a.href = url;
            a.download = filename;
            document.body.appendChild(a);
            a.click();
            window.URL.revokeObjectURL(url);
            document.body.removeChild(a);
            console.log(`[DOWNLOAD] 파일 다운로드 완료: ${filename}`);
        } catch (err) {
            console.error("[ERROR] CSV 다운로드 중 오류 발생:", err);
            showAlert(`CSV 다운로드 실패: ${err.message}`);
        }
    }

    // Single Audit Downloads
    auditDownloadRawBtn.addEventListener("click", () => {
        const corp = state.currentAuditData?.corp_name || "audit_data";
        handleDownload(state.currentAuditData, "raw", `${corp}_외부감사`);
    });

    auditDownloadLongBtn.addEventListener("click", () => {
        const corp = state.currentAuditData?.corp_name || "audit_data";
        handleDownload(state.currentAuditData, "long", `${corp}_외부감사`);
    });

    // Batch Audit Downloads (Consolidates all companies into 1 CSV)
    batchDownloadRawBtn.addEventListener("click", () => {
        handleDownload(state.currentBatchData, "raw", `다수기업_외부감사_통합`);
    });

    batchDownloadLongBtn.addEventListener("click", () => {
        handleDownload(state.currentBatchData, "long", `다수기업_외부감사_통합`);
    });

    // Corp List Downloads
    corpDownloadRawBtn.addEventListener("click", () => {
        const market = state.currentCorpData?.filters?.market || "corp_list";
        handleDownload(state.currentCorpData, "raw", `DART_${market}_기업목록`);
    });

    corpDownloadLongBtn.addEventListener("click", () => {
        const market = state.currentCorpData?.filters?.market || "corp_list";
        handleDownload(state.currentCorpData, "long", `DART_${market}_기업목록`);
    });

    // Initial Health Check & Checkpoint Load
    checkServerHealth();
    checkCheckpoint();
});

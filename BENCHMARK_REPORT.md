# Benchmark & Observability Report — Day 14

> Mọi con số dưới đây được trích xuất trực tiếp từ các file JSON trong `reports/`, CSV trong `benchmark-results/` và ảnh chụp trong `screenshots/`.

**Họ tên:** Bùi Ngọc Hùng (MSSV: 2A202603770)  
**Ngày chạy:** 2026-11-26  
**Môi trường:** Windows + WSL2 (`Ubuntu-24.04`, `Python 3.12.3`), Docker Desktop 29.4.3

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
| --- | --- | --- |
| p95 latency `/ask` | `< 500 ms` | Với mock LLM cơ bản ~150–200 ms + retrieval ~20 ms, ngưỡng 500 ms cho phép chịu được biến động tải nhẹ nhưng lập tức phát hiện khi hệ thống bắt đầu tắc hàng đợi hoặc tail latency tăng đột biến (khớp ngưỡng `--slo-p95-ms 500` của `load_test.py`) |
| Error rate `/ask` | `< 2.0 %` | `MOCK_ERROR_RATE` mặc định 1% (mô phỏng lỗi upstream 503 tạm thời); đặt error budget 2% cho phép lỗi thoáng qua nhưng báo động ngay khi tỉ lệ lỗi vượt bất thường |
| Accuracy trên golden dataset | `≥ 85 %` *(và `100%` sau khi hoàn thiện KB)* | Đảm bảo chất lượng trả lời thực tế của agent v2 (RAG) cao hơn hẳn baseline và chặn mọi bản cập nhật gây regression trên CI (`--min-accuracy 0.85` trong `.github/workflows/eval.yml`) |

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

### 2.0 Exercise 7.1 — Prometheus Metrics & Cardinality (`develop/app.py`)

- **3 loại metric quan sát được từ `GET /metrics`:**
  - **Counter** *(chỉ tăng)*: `http_requests_total{method="POST",route="/ask",status="200"}`, `llm_tokens_total`, `llm_cost_usd_total`.
  - **Gauge** *(tăng/giảm theo trạng thái hiện tại)*: `agent_in_flight_requests`, `agent_info`.
  - **Histogram** *(phân phối giá trị theo các bucket để tính percentile)*: `http_request_duration_seconds`, `llm_request_duration_seconds`, và metric mới bổ sung **`agent_question_length_chars`** (`buckets=(20, 50, 100, 200, 500, 1000, 2000)`).
- **Vì sao dùng `route.path` (`unmatched`) thay vì `request.url.path`?**
  - Nếu dùng URL thật làm label, khi bot quét hàng nghìn đường dẫn lạ (`/wp-admin`, `/.env`, `/a1b2c3`...), mỗi URL sẽ tạo ra một time series mới (kết hợp cùng tất cả các bucket của Histogram) gây **bùng nổ cardinality** → Prometheus nhanh chóng cạn RAM, chậm truy vấn và có thể OOM crash.

### 2.1 Concurrency vs latency (agent v2, 300 requests/mức — `reports/load_v2_c*.json`)

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO (`p95 ≤ 500ms`, `err ≤ 2%`) |
| ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| 1 | 4.33 | 194.4 | 222.3 | 1710.5 | 2.00% | PASS |
| 10 | 45.59 | 192.8 | 223.4 | 1661.3 | 1.00% | PASS |
| 50 | 107.42 | 202.2 | 342.1 | 1703.9 | 1.00% | PASS |
| 100 | 48.70 | 616.0 | 4159.6 | 4449.4 | 1.00% | FAIL |

**Nhận xét:** RPS **không** tăng tuyến tính theo concurrency.
- Từ `c=1` → `c=10`, RPS tăng gần tuyến tính (`4.33` → `45.59` req/s, gấp ~10.5x) vì ứng dụng dùng `async/await` (I/O-bound) và chưa chạm giới hạn CPU/event-loop.
- Lên `c=50`, RPS tăng chậm lại (`107.42` req/s, chỉ ~2.36x so với `c=10`) và `p95` bắt đầu nhích lên `342.1 ms`.
- Lên `c=100`, hệ thống **bão hòa (saturation)**: một process uvicorn đơn lẻ cùng event loop và hàng đợi socket bị nghẽn, khiến thời gian chờ tăng vọt (`p50 = 616.0 ms`, `p95 = 4159.6 ms`, vi phạm SLO) và **RPS thực tế tụt xuống còn `48.70` req/s** (giảm hơn một nửa so với đỉnh ở `c=50`).

### 2.2 Tail latency (`--requests 300 --concurrency 20` — `reports/load_v2_slow_*.json`)

| `MOCK_SLOW_RATE` | avg (ms) | p95 (ms) | p99 (ms) |
| --- | ---: | ---: | ---: |
| `0` | 195.0 | 225.7 | 241.4 |
| `0.03` (mặc định) | 229.6 | 249.0 | 1683.6 |
| `0.1` | 324.1 | 1691.8 | 1716.4 |

**Nhận xét:**
- **p99** (và khi tỉ lệ chậm vượt 5% thì đến **p95**) nhạy nhất với các request chậm bất thường: khi `MOCK_SLOW_RATE` tăng từ `0` lên `0.03`, `avg` chỉ tăng nhẹ `+34.6 ms` (`195.0` → `229.6 ms`, nhìn tưởng vẫn rất nhanh), nhưng **`p99` nhảy vọt gần 7 lần** từ `241.4 ms` lên **`1683.6 ms`**. Khi tăng lên `0.1` (10% request chậm), `avg` mới là `324.1 ms` (vẫn dưới 500 ms!) nhưng **`p95` đã vọt lên `1691.8 ms`** (FAIL SLO).
- **Vì sao SLO không nên đặt theo average?** Giá trị trung bình bị làm mịn bởi phần lớn request nhanh nên che giấu trải nghiệm tệ của nhóm người dùng gặp tail latency. Đặt SLO theo `p95`/`p99` phản ánh trung thực độ trễ tệ nhất mà 95%–99% người dùng gặp phải.

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`)

Dữ liệu từ `reports/eval_v1.json`, `reports/eval_v2.json`, `reports/eval_v2_fixed.json` (23 câu trong `golden_dataset.jsonl`, giữ nguyên dataset gốc):

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
| --- | ---: | ---: | ---: |
| Accuracy | 4.35% (1/23) | 91.30% (21/23) | **100.00% (23/23)** |
| Avg tokens / câu | 56.7 | 109.0 | 113.8 |
| Tổng cost (USD) | $0.000399 | $0.000760 | $0.000792 |
| Cost / câu đúng (USD) | $0.00039915 | $0.00003619 | **$0.00003443** |
| Quality gate | **FAIL** (`≥ 80%`) | **PASS** (`≥ 80%`) | **PASS** (`≥ 100%`, 0 regression) |

**Những câu v2 trả lời sai ban đầu và cách đã sửa:**

| ID | Keyword bị thiếu | Đã sửa gì |
| --- | --- | --- |
| `security-02` | `token`, `hết hạn`, `chữ ký` | Thêm entry `(["jwt"], ...)` vào `KNOWLEDGE_BASE` trong `develop/utils/mock_llm.py` (và đồng bộ sang `production/utils/mock_llm.py`) giải thích sự khác nhau giữa API key và JWT (token có chữ ký số, chứa thông tin user và thời điểm hết hạn) |
| `scaling-03` | `cpu`, `memory`, `custom metrics` | Thêm entry `(["hpa", "kubernetes", "autoscal"], ...)` vào `KNOWLEDGE_BASE` giải thích Kubernetes HPA tự động scale pod dựa trên CPU, memory hoặc custom metrics |

**Nhận xét về trade-off chất lượng / chi phí / latency giữa v1 và v2:**
- **Chất lượng:** v2 (có bước RAG retrieval) nâng độ chính xác từ `4.35%` lên `91.30%` và đạt `100.00%` sau khi bổ sung 2 tài liệu thiếu (0 regression).
- **Chi phí:** Tổng cost của v2 (`$0.000792`) cao gấp ~2x so với v1 (`$0.000399`) vì prompt có thêm ngữ cảnh retrieval (`113.8` vs `56.7` avg tokens/câu). Tuy nhiên xét theo **cost / câu trả lời đúng**, v2 (`$0.00003443`) lại **rẻ hơn tới ~11.6 lần** so với v1 (`$0.00039915`) — vì trả tiền cho câu trả lời sai ở v1 là lãng phí hoàn toàn.
- **Latency:** v2 tăng độ trễ `p50` thêm ~35–38 ms (`162.1 ms` → `196.0–200.0 ms`) do chi phí bước retrieval (~20 ms) và prompt dài hơn; đây là đánh đổi rất xứng đáng cho mức tăng vượt trội về độ chính xác.

**Cách dùng Quality Gate trong CI/CD để chặn merge (`.github/workflows/eval.yml`):**
- Đã tạo workflow [`.github/workflows/eval.yml`](.github/workflows/eval.yml) kích hoạt trên mỗi `pull_request`: khởi động agent v2 rồi chạy `python eval/run_eval.py --url http://localhost:8002 --min-accuracy 0.85`.
- Script `run_eval.py` kiểm tra cả 2 điều kiện: `accuracy >= --min-accuracy` **và** không có câu nào bị regression so với baseline (`--baseline`). Nếu vi phạm bất kỳ điều kiện nào, script thoát với **`exit code 1`** khiến CI job thất bại và GitHub chặn merge PR (khi bật Branch Protection Rules).

---

## 4. Observability stack (production)

### 4.1 Screenshot & Exercise 7.4 (Đọc dashboard Grafana)

- [x] Dashboard Grafana khi đang có tải (`screenshots/grafana-dashboard.png`)
- [x] Một trace chậm trong Jaeger (`screenshots/jaeger-slow-trace.png`)
- [x] Một trace lỗi trong Jaeger (`screenshots/jaeger-error-trace.png`)
- [x] Trang Alerts của Prometheus với 4 alerts đang **firing** (`screenshots/prometheus-alert-firing.png`)

**Trả lời câu hỏi Exercise 7.4 (đo trực tiếp từ Prometheus / Grafana trong lúc chạy tải bình thường):**
1. **`p95` và `avg` đang là bao nhiêu? Khoảng cách nói lên điều gì?**
   - Trong lúc chạy tải chuẩn (trước fault injection): `p95 = 299.2 ms`, `avg = 245.3 ms` (và `p99 = 1700 ms` theo Locust). `avg` nằm thấp nhưng `p95`/`p99` kéo dài cho thấy phân phối latency lệch phải (right-skewed) do ~3% request dính tail latency `+1500 ms` từ LLM upstream.
2. **Panel "Requests/s theo instance": Nginx có chia đều traffic cho 2 instance không?**
   - Có — đo qua PromQL `sum by (instance) (rate(http_requests_total{route="/ask"}[2m]))` cho thấy `172.20.0.4:8000` đạt **`30.15 req/s`** và `172.20.0.8:8000` đạt **`30.24 req/s`** (gần như cân bằng tuyệt đối 50/50).
3. **Vì sao `input tokens/s` lớn hơn `output tokens/s`?**
   - Đo thực tế `input = 4,650.6 tokens/s` vs `output = 2,439.4 tokens/s` (gấp ~1.9 lần) vì mỗi request v2 (RAG) gửi vào LLM gồm `SYSTEM_PROMPT` + đoạn tài liệu `context` lấy từ Knowledge Base + câu hỏi của user, trong khi câu trả lời đầu ra ngắn gọn hơn nhiều.
4. **`curl http://localhost:8080/metrics` (map cổng host `:18080/metrics`) trả về gì? Vì sao?**
   - Trả về **`HTTP 404 Not Found`** vì `nginx/nginx.conf` có quy tắc `location = /metrics { return 404; }` nhằm bảo mật — không public metrics nội bộ (lộ route, lưu lượng, trạng thái hệ thống) ra ngoài Internet; chỉ Prometheus nằm trong mạng nội bộ `obs_net` mới scrape trực tiếp `agent:8000/metrics`.

### 4.2 Thí nghiệm "phá hệ thống" & Unit test Alert Rules

- **Unit test alert rules (`promtool test rules /p/alert_rules_test.yml`):** `SUCCESS` (toàn bộ rule trong `alert_rules.yml` vượt qua test).
- Chạy kết hợp fault injection + Locust 30 users liên tục và theo dõi API `/api/v1/alerts`:

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
| --- | --- | --- | --- | --- |
| A | `MOCK_ERROR_RATE=0.2` | `AgentHighErrorRate` (`val = 21.0% > 5%`) | Pending `+15s` → **Firing `+72s`** (`for: 1m`) | **Error rate** (Golden Signals) & **LLM calls ok/error** |
| B | `MOCK_SLOW_RATE=0.3` | `AgentHighLatencyP95` (`val = 1.93s > 1s`) | Pending `+15s` → **Firing `+135s`** (`for: 2m`) | **p95 latency** (Golden Signals) & **Latency p50/p95/p99/avg** |
| C | `LLM_MODEL=mock-llm-large` | `LLMCostBurnRateHigh` (`val = $11.80/giờ > $2/giờ`) | Pending `+49s` → **Firing `~+169s`** (`for: 2m`) | **Cost USD/giờ** & **Cost 1h** |
| D | `docker pause k5-day14-observability-agent-2` | `AgentInstanceDown` (`up == 0`) | Pending `+0s` → **Firing `+43s`** (`for: 30s`) | **Instances** (giảm 2 → 1) & **Requests/s theo instance** |
| E | `AGENT_VERSION=v1` | *(Không có alert nào firing)* | N/A | **Retrieval hit ratio** về 0%, **Tokens/s** giảm, bảng `agent_info` đổi sang `v1` |

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**

- Các lỗi giảm chất lượng câu trả lời (như tắt nhầm RAG, hỏng prompt, đổi model yếu hơn) vẫn trả `HTTP 200 OK` và thậm chí latency còn nhanh hơn, nên toàn bộ metric hạ tầng (4 Golden Signals) đều giữ màu xanh.
- Để phát hiện sớm trong production cần kết hợp 3 lớp:
  1. **Offline Eval Quality Gate trong CI/CD:** chạy `eval/run_eval.py` trên golden dataset trước mọi lần deploy (như `.github/workflows/eval.yml`), chặn merge ngay nếu accuracy giảm hoặc có regression.
  2. **Online Evaluation (sampling traffic thật):** chấm tự động định kỳ một phần traffic production (vd 5–10%) bằng LLM-as-a-Judge / groundedness score và đẩy thành metric để đặt alert khi điểm chất lượng tụt dưới ngưỡng.
  3. **Business & RAG metrics + User feedback:** giám sát và đặt alert cho `retrieval_hit_ratio` (tụt mạnh về 0% như thí nghiệm E), tỷ lệ câu trả lời fallback/không biết, và tỷ lệ phản hồi tiêu cực (thumbs-down) của người dùng.

### 4.3 Debug bằng trace (Jaeger + JSON logs)

Chọn 1 trace chậm tiêu biểu từ tải bình thường (mở trực tiếp trong Jaeger `http://localhost:16686/trace/3ab837c836d258df19e94406b37856fb`):

- **`trace_id`:** `3ab837c836d258df19e94406b37856fb`
- **Tổng thời gian (`POST /ask`):** `1694.9 ms`
- **Span chiếm nhiều thời gian nhất:** `chat mock-llm-small` (**`1668.5 ms`**, chiếm **`98.4%`** tổng thời gian request; phần retrieval `agent.retrieve_context` + FastAPI overhead chỉ ~`26.4 ms` = `1.6%` → xác nhận nút thắt nằm ở tail latency của LLM upstream, không phải code ứng dụng hay bước retrieval).
- **Dòng log JSON tương ứng (grep theo `trace_id`):**

```json
{"ts": "2026-11-26T09:02:20.750402+00:00", "level": "INFO", "service": "observable-agent", "instance": "0de93a7bff11", "event": "llm_call", "trace_id": "3ab837c836d258df19e94406b37856fb", "span_id": "8aeff8a263e30640", "request_id": "fac1c73216a9", "model": "mock-llm-small", "agent_version": "v2", "input_tokens": 74, "output_tokens": 37, "cost_usd": 3.3e-05, "llm_ms": 1668.5}
{"ts": "2026-11-26T09:02:20.751365+00:00", "level": "INFO", "service": "observable-agent", "instance": "0de93a7bff11", "event": "http_request", "trace_id": "3ab837c836d258df19e94406b37856fb", "span_id": "8aeff8a263e30640", "request_id": "fac1c73216a9", "method": "POST", "route": "/ask", "status": 200, "ms": 1694.9}
```

- **Trace lỗi tham chiếu (Jaeger `http://localhost:16686/trace/f00f184c0c420211f04510c095fa91d1`, tag `error=true`, event `exception`):**

```json
{"ts": "2026-11-26T09:02:17.029218+00:00", "level": "INFO", "service": "observable-agent", "instance": "024177de82b0", "event": "llm_error", "trace_id": "f00f184c0c420211f04510c095fa91d1", "span_id": "74d46eadb487c133", "request_id": "f5357bc0da78", "error": "Upstream LLM error: 503 Service Unavailable (mock)"}
```

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

Số liệu trích trực tiếp từ `benchmark-results/scale_1_stats.csv` và `benchmark-results/scale_3_stats.csv` (dòng `Aggregated`; ghi chú riêng `POST /ask` bên dưới):

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 (`scale_1_stats.csv` — Aggregated) | 68.21 | 190 | 280 | 1700 | 79 (1.01% / 7,827 reqs) |
| 3 (`scale_3_stats.csv` — Aggregated) | 67.91 | 200 | 300 | 1700 | 75 (0.96% / 7,824 reqs) |

*(Riêng endpoint `POST /ask`: `scale_1` đạt `61.92` RPS, p50 `200ms`, p95 `300ms`, p99 `1700ms`, `79` fails / `7,105` reqs; `scale_3` đạt `61.47` RPS, p50 `200ms`, p95 `330ms`, p99 `1700ms`, `75` fails / `7,082` reqs.)*

**Giải thích kết quả:** Scale tăng số instance **không** làm giảm `p95`/`p99` và RPS gần như giữ nguyên (~68 req/s) vì hai lý do:
1. **Nút thắt nằm ở upstream LLM I/O latency**, không phải CPU của tầng agent: mỗi request cần ~120–200 ms chờ LLM (và 3% dính tail latency `+1500 ms` tạo thành `p99 = 1700 ms`). Do FastAPI chạy bất đồng bộ (`async/await`), 1 container đã đủ xử lý ~68 RPS mà chưa bị bão hòa CPU/event loop.
2. **Trần lưu lượng của kịch bản test:** 100 user ảo với thời gian nghỉ `between(0.5, 2)` giây (~1.25s trung bình + ~0.23s xử lý ≈ 1.48s/lượt) chỉ sinh tối đa `100 / 1.48 ≈ 68 RPS`.
- **Giá trị thực của việc scale ngang:** tăng headroom chịu tải khi lượng user đồng thời lớn hơn nhiều (vượt ngưỡng bão hòa của 1 instance) và đảm bảo **High Availability / failover** khi một instance bị treo hoặc restart.

---

## 6. Kết luận

- **3 điều học được về benchmark & observability:**
  1. **Đặt SLO theo percentile (`p95`/`p99`), không theo trung bình (`avg`):** chỉ cần 3% request chậm cũng đủ đẩy `p99` gấp ~7 lần trong khi `avg` gần như không đổi.
  2. **Hiệu năng tốt ≠ chất lượng tốt:** metric hạ tầng (4 Golden Signals) không bắt được lỗi giảm chất lượng LLM/RAG (thí nghiệm E), nên bắt buộc kết hợp **Eval Quality Gate** trên golden dataset và đánh giá bằng **cost / câu trả lời đúng**.
  3. **Liên kết 3 trụ cột Metrics → Traces → Logs:** Grafana phát hiện bất thường → Jaeger khoanh vùng chính xác span chậm (`chat mock-llm-small` chiếm 98.4%) → dùng `trace_id` tra ngay dòng log JSON tương ứng để debug tận gốc.
- **Nếu đưa agent này lên production thật, sẽ bổ sung thêm các metric & alert:**
  1. **LLM-specific metrics:** TTFT (*Time To First Token*), tokens/second khi streaming, tỉ lệ retry/fallback model, cache hit rate (semantic/prompt cache), và `retrieval_hit_ratio` + độ liên quan (relevance score) của RAG.
  2. **Edge / Load Balancer & Synthetic monitoring:** theo dõi HTTP 502/504 và latency ngay tại Nginx/Cloud Load Balancer (vì lỗi timeout ở tầng LB không xuất hiện trong metric nội bộ của agent) kết hợp synthetic health check từ bên ngoài.
  3. **Quality & Budget alerts:** alert khi `retrieval_hit_ratio` tụt mạnh, online eval score giảm dưới ngưỡng, hoặc tốc độ tiêu ngân sách (burn rate) dự báo chạm hạn mức ngày/tháng trước thời hạn.

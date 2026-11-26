# Day 14 Lab — Mission Answers

---

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns phát hiện trong `01-localhost-vs-production/develop/app.py`

1. **Hardcode secrets trực tiếp trong mã nguồn (dòng 17–18):**
   - `OPENAI_API_KEY = "sk-hardcoded-fake-key-never-do-this"` và `DATABASE_URL = "postgresql://admin:password123@localhost:5432/mydb"`.
   - Nếu đẩy lên GitHub (đặc biệt repo public), bot quét secret sẽ thu thập khóa trong vài giây, dẫn đến lộ dữ liệu DB và bị tiêu sạch tiền API.
   - *Cách `production/` đã sửa:* chuyển sang đọc từ biến môi trường qua `os.getenv(...)` trong `production/config.py` (dòng 27, 32) và chỉ commit file mẫu `.env.example`.

2. **Log secret ra console & dùng `print()` thay vì structured logging (dòng 33–38):**
   - `print(f"[DEBUG] Using key: {OPENAI_API_KEY}")` in thẳng API key ra stdout/log; ngoài ra `print()` không có timestamp, log level hay định dạng JSON để công cụ gom log (Loki, Datadog, CloudWatch) lọc và cảnh báo.
   - *Cách `production/` đã sửa:* dùng module `logging` định dạng JSON trong `production/app.py` (dòng 28–32, 111–122), chỉ log metadata như `question_length`, `client_ip`, `response_length`, tuyệt đối không log secret.

3. **Không có config management tập trung & bật cứng `DEBUG = True`, `reload=True` (dòng 21–22, 53):**
   - `DEBUG = True`, `MAX_TOKENS = 500` và `reload=True` ghi cứng trong code. Chạy `reload=True` trên production tốn tài nguyên theo dõi file, có thể tự khởi động lại bất ngờ và làm lộ thông tin debug.
   - *Cách `production/` đã sửa:* tách toàn bộ cấu hình vào dataclass `Settings` (`production/config.py`, dòng 14–50) đọc từ env, có hàm `validate()` kiểm tra fail-fast (bắt buộc có `AGENT_API_KEY` khi `ENVIRONMENT=production`), và chỉ bật `reload` khi `DEBUG=true` (`production/app.py`, dòng 198).

4. **Bind `host="localhost"` và hardcode `port=8000` (dòng 51–52):**
   - `host="localhost"` chỉ nhận kết nối loopback nội bộ, khi chạy trong Docker container hoặc cloud thì traffic bên ngoài không vào được.
   - `port=8000` cứng trong khi các nền tảng PaaS như Railway/Render cấp phát động qua biến môi trường `PORT`.
   - *Cách `production/` đã sửa:* `host=settings.host` (mặc định `0.0.0.0`) và `port=settings.port` (đọc từ `PORT`, mặc định `8000`) trong `production/config.py` (dòng 17–18) và `production/app.py` (dòng 196–197).

5. **Không có Health Check / Readiness endpoints (thiếu `/health`, `/ready`):**
   - Không có endpoint để container orchestrator / load balancer kiểm tra process còn sống hay đã sẵn sàng nhận traffic (gọi `GET /health` trả về `404 Not Found`). Nếu app bị treo, nền tảng không biết để restart hoặc ngừng đẩy traffic.
   - *Cách `production/` đã sửa:* bổ sung `GET /health` (liveness probe — dòng 135–149), `GET /ready` (readiness probe, trả `503` khi `is_ready=False` — dòng 152–161) và `GET /metrics` (dòng 164–173).

6. **Không xử lý vòng đời ứng dụng (lifecycle) & Graceful Shutdown:**
   - Khi container nhận tín hiệu `SIGTERM` (deploy bản mới, scale down), app dừng đột ngột, dễ cắt ngang request đang xử lý và không dọn dẹp kết nối (DB/Redis).
   - *Cách `production/` đã sửa:* dùng `@asynccontextmanager async def lifespan(app)` (dòng 39–67) để quản lý startup/shutdown (đặt `is_ready = False` khi tắt) kết hợp đăng ký handler `signal.SIGTERM` (dòng 180–189).

7. **Thiết kế API chưa chặt chẽ & thiếu CORS kiểm soát (dòng 30–31):**
   - Endpoint `POST /ask` nhận `question` qua query parameter (`?question=...`) thay vì JSON body (dễ lộ nội dung câu hỏi trong URL/access log và giới hạn độ dài URL), không có kiểm tra độ dài/validate input rõ ràng và không cấu hình `CORSMiddleware`.
   - *Cách `production/` đã sửa:* nhận JSON body, trả `422` nếu thiếu `question` (dòng 102–108), cấu hình `CORSMiddleware` với `ALLOWED_ORIGINS` từ env (dòng 77–82).

---

### Exercise 1.2: Kết quả chạy bản `develop`

Môi trường chạy: WSL2 (`Ubuntu-24.04`), `Python 3.12.3` (`os.name = posix`).

```bash
cd 01-localhost-vs-production/develop
python app.py
```

Kết quả gọi API thực tế:

```text
$ curl -sS -i "http://localhost:8000/"
HTTP/1.1 200 OK
content-type: application/json

{"message":"Hello! Agent is running on my machine :)"}

$ curl -sS -i -X POST "http://localhost:8000/ask?question=Hello"
HTTP/1.1 200 OK
content-type: application/json

{"answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé."}

$ curl -sS -o /dev/null -w "HTTP %{http_code}\n" "http://localhost:8000/health"
HTTP 404
```

Log quan sát được từ server `develop` (cho thấy rõ lỗi lộ API key ra log và bật reloader):

```text
INFO:     Uvicorn running on http://localhost:8000 (Press CTRL+C to quit)
INFO:     Started reloader process [450] using WatchFiles
[DEBUG] Got question: Hello
[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this
[DEBUG] Response: Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé.
INFO:     127.0.0.1:58946 - "POST /ask?question=Hello HTTP/1.1" 200 OK
INFO:     127.0.0.1:58956 - "GET /health HTTP/1.1" 404 Not Found
```

---

### Exercise 1.3: Chạy bản `production` & Bảng so sánh `develop` vs `production`

Kết quả test các endpoint bản `production` (chạy trên `0.0.0.0:8000` sau khi `cp .env.example .env`):

```text
$ curl -sS -i "http://localhost:8000/health"
HTTP/1.1 200 OK
{"status":"ok","uptime_seconds":0.7,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T07:16:55.992194+00:00"}

$ curl -sS -i "http://localhost:8000/ready"
HTTP/1.1 200 OK
{"ready":true}

$ curl -sS -i "http://localhost:8000/metrics"
HTTP/1.1 200 OK
{"uptime_seconds":0.7,"environment":"development","version":"1.0.0"}

$ curl -sS -i -X POST "http://localhost:8000/ask" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 200 OK
{"question":"Hello","answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic.","model":"gpt-4o-mini"}
```

**Bảng so sánh chi tiết:**

| Feature | Develop (Basic) | Production (Advanced) | Tại sao quan trọng? |
| --- | --- | --- | --- |
| **Config & Secrets** | Hardcode `OPENAI_API_KEY`, `DATABASE_URL`, `DEBUG`, `MAX_TOKENS` ngay trong `app.py` | Đọc qua `os.getenv()` trong `config.py` (`Settings`), dùng `.env.example`, kiểm tra fail-fast bằng `validate()` | Đáp ứng nguyên tắc 12-Factor (Config in Env): đổi cấu hình giữa dev/staging/prod không cần sửa code, tránh lộ secret lên Git, phát hiện thiếu biến bắt buộc ngay khi khởi động |
| **Host & Port** | Cứng `host="localhost"`, `port=8000`, `reload=True` | `host="0.0.0.0"`, `port` từ `PORT` env var, `reload=settings.debug` | Trong Docker/cloud bắt buộc bind `0.0.0.0` và nghe theo `PORT` do nền tảng cấp; tắt `reload` để ổn định và tránh overhead ở production |
| **Health & Readiness Checks** | Không có (`GET /health` → `404`) | Có `GET /health` (liveness), `GET /ready` (readiness trả `503` khi chưa sẵn sàng), `GET /metrics` | Giúp orchestrator/cloud tự động restart container khi treo (`/health`) và chỉ điều hướng traffic vào instance đã khởi tạo xong (`/ready`), tránh rớt request lúc rolling deploy |
| **Logging** | `print()` tự do, in cả `OPENAI_API_KEY` ra stdout | Dùng `logging` định dạng JSON, chỉ log metadata (`event`, `question_length`, `client_ip`, `response_length`), không log secret | Log có cấu trúc dễ gom, tìm kiếm, lọc theo trường trong hệ thống observability (Loki/ELK/Datadog) và đảm bảo an toàn thông tin |
| **Shutdown / Lifecycle** | Không có `lifespan`, không xử lý `SIGTERM` | Có `lifespan` (startup/shutdown, bật/tắt `is_ready`) + handler `SIGTERM` | Đảm bảo **graceful shutdown**: ngừng nhận request mới, xử lý nốt in-flight requests và đóng kết nối DB/Redis gọn gàng thay vì trả lỗi 502 cho người dùng khi deploy/scale |
| **API Input & CORS** | Nhận `question` qua query string, không có CORS middleware | Nhận JSON body, validate trả `422` khi thiếu `question`, cấu hình `CORSMiddleware` theo `ALLOWED_ORIGINS` | Bảo mật hơn (không lộ prompt trên URL/access log), chuẩn REST API và kiểm soát rõ domain frontend được phép gọi |

---

## Part 2: Docker

### Exercise 2.1: Phân tích `02-docker/develop/Dockerfile`

1. **Base image là gì?**
   - `python:3.11` (dòng 8) — bản Python đầy đủ trên nền Debian, đi kèm sẵn nhiều công cụ hệ thống và trình biên dịch nên dung lượng lớn (~1 GB+ trên đĩa).
2. **Working directory là gì?**
   - `/app` (`WORKDIR /app`, dòng 11) — thư mục làm việc mặc định bên trong container cho các lệnh `COPY`, `RUN`, `CMD` phía sau.
3. **Tại sao `COPY requirements.txt` trước khi `COPY` code nguồn?**
   - Để tận dụng **Docker layer cache**. Docker cache theo từng layer từ trên xuống; nếu một layer thay đổi thì toàn bộ các layer sau nó phải build lại. Vì `requirements.txt` ít thay đổi hơn source code (`app.py`), đặt `COPY requirements.txt` + `RUN pip install` ở trên giúp mỗi lần sửa code không phải tải và cài lại toàn bộ dependencies.
4. **`CMD` vs `ENTRYPOINT` khác nhau thế nào?**
   - `CMD` khai báo lệnh (hoặc tham số) mặc định khi chạy container, **dễ bị ghi đè** hoàn toàn nếu truyền lệnh khác ở cuối `docker run <image> <cmd>`.
   - `ENTRYPOINT` cố định tiến trình thực thi chính của container; mọi tham số truyền thêm ở `docker run` (hoặc khai báo trong `CMD`) sẽ được nối vào làm đối số cho `ENTRYPOINT` (chỉ ghi đè được bằng cờ `--entrypoint`).

---

### Exercise 2.2: Build và chạy container `develop`

Build từ thư mục gốc repo (do `Dockerfile` `COPY` theo đường dẫn tương đối từ gốc):

```bash
docker build -f 02-docker/develop/Dockerfile -t my-agent:develop .
docker run -d --name cp2-dev -p 8000:8000 my-agent:develop
```

Kết quả test container thực tế:

```text
$ curl -sS -i "http://localhost:8000/health"
HTTP/1.1 200 OK
content-type: application/json

{"status":"ok","uptime_seconds":0.3,"container":true}

$ curl -sS -i -X POST "http://localhost:8000/ask?question=What+is+Docker%3F"
HTTP/1.1 200 OK
content-type: application/json

{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}
```

---

### Exercise 2.3: Multi-stage build & So sánh kích thước image

Phân tích `02-docker/production/Dockerfile`:
- **Stage 1 (`builder`):** dùng `python:3.11-slim`, cài công cụ biên dịch (`gcc`, `libpq-dev`), chạy `pip install --no-cache-dir --user -r requirements.txt` để cài toàn bộ thư viện vào `/root/.local`.
- **Stage 2 (`runtime`):** khởi tạo lại từ image sạch `python:3.11-slim`, tạo user non-root `appuser`, chỉ `COPY --from=builder /root/.local /home/appuser/.local` cùng `main.py` và `utils/mock_llm.py`, bổ sung `HEALTHCHECK` và chạy `uvicorn` dưới quyền `appuser` (`--workers 2`).
- **Tại sao image nhỏ hơn nhiều?**
  1. Dùng base `python:3.11-slim` thay vì bản đầy đủ `python:3.11`.
  2. Toàn bộ build toolchain (`gcc`, `libpq-dev`), metadata `apt` và layer trung gian ở Stage 1 bị bỏ lại, không đưa vào final image — vừa giảm dung lượng, vừa giảm bề mặt tấn công (attack surface).

**Kết quả đo thực tế bằng `docker images my-agent`:**

```text
REPOSITORY   TAG        SIZE
my-agent     advanced   240MB
my-agent     develop    1.67GB
```

| Image | Dockerfile | Kích thước đo (`docker images`) | Chênh lệch |
| --- | --- | ---: | --- |
| `my-agent:develop` | Single-stage (`python:3.11`) | **1.67 GB** (1,670 MB) | — |
| `my-agent:advanced` | Multi-stage (`python:3.11-slim`, non-root) | **240 MB** | **Giảm 85.6%** (nhỏ hơn ~6.96 lần) |

---

### Exercise 2.4: Docker Compose Stack & Kiến trúc

**Các service được khởi động** trong `02-docker/production/docker-compose.yml` (chạy bằng `docker compose -p k5-day14-docker up -d --build` sau khi `touch .env.local`):
1. **`nginx`** (`nginx:alpine`): Reverse proxy & load balancer duy nhất mở cổng ra ngoài (`80:80`, `443:443`), áp rate limit 10 req/s/IP (trừ `/health`), thêm security headers (`X-Frame-Options`, `X-Content-Type-Options`, `X-XSS-Protection`) và forward request tới `agent:8000`.
2. **`agent`** (build từ `02-docker/production/Dockerfile`, target `runtime`): FastAPI AI Agent lắng nghe cổng `8000` nội bộ (không expose port trực tiếp ra host), kết nối tới `redis:6379` (`REDIS_URL`) và `qdrant:6333` (`QDRANT_URL`), chờ `redis` và `qdrant` đạt trạng thái `service_healthy` trước khi khởi động.
3. **`redis`** (`redis:7-alpine`): Cache session & rate limiting (`maxmemory 256mb`, `allkeys-lru`), lưu dữ liệu bền vững qua volume `redis_data`.
4. **`qdrant`** (`qdrant/qdrant:v1.9.0`): Vector database cho RAG, lưu trữ dữ liệu qua volume `qdrant_data`.

Tất cả 4 service giao tiếp nội bộ qua bridge network riêng `internal` bằng tên service DNS (`agent`, `redis`, `qdrant`).

**Architecture Diagram:**

```text
                    ┌─────────────────────────────────────────────────────┐
                    │              Docker Network: internal               │
┌────────┐  :80     │  ┌───────────────┐   :8000   ┌───────────────────┐  │
│ Client ├──────────┼─►│ Nginx (Proxy) ├──────────►│  Agent (FastAPI)  │  │
└────────┘          │  └───────────────┘           └────┬─────────┬────┘  │
                    │                                   │ :6379   │ :6333 │
                    │                                   ▼         ▼       │
                    │                             ┌─────────┐ ┌────────┐  │
                    │                             │  Redis  │ │ Qdrant │  │
                    │                             └────┬────┘ └───┬────┘  │
                    │                                  │          │       │
                    └──────────────────────────────────┼──────────┼───────┘
                                                       ▼          ▼
                                                 [redis_data] [qdrant_data]
```

**Kết quả `docker compose ps` và test thực tế qua Nginx:**

```text
NAME                       IMAGE                   SERVICE   STATUS                            PORTS
k5-day14-docker-agent-1    k5-day14-docker-agent   agent     Up 2 seconds (health: starting)   8000/tcp
k5-day14-docker-nginx-1    nginx:alpine            nginx     Up 2 seconds                      0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp
k5-day14-docker-qdrant-1   qdrant/qdrant:v1.9.0    qdrant    Up 13 seconds (healthy)           6333-6334/tcp
k5-day14-docker-redis-1    redis:7-alpine          redis     Up 13 seconds (healthy)           6379/tcp
```

```text
$ curl -sS -i "http://localhost/health"
HTTP/1.1 200 OK
Server: nginx
Content-Type: application/json
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
X-XSS-Protection: 1; mode=block

{"status":"ok","uptime_seconds":1.1,"version":"2.0.0","timestamp":"2026-11-26T07:22:49.356813"}

$ curl -sS -i -X POST "http://localhost/ask" -H "Content-Type: application/json" -d '{"question": "Explain microservices"}'
HTTP/1.1 200 OK
Server: nginx
Content-Type: application/json

{"answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé."}
```

Sau khi test đã dọn sạch stack bằng `docker compose -p k5-day14-docker down -v` và xóa file `.env.local` tạm.

## Part 3: Cloud Deployment

### Exercise 3.2 (Nền tảng chính): Deploy Agent Part 6 (`06-lab-complete/`) lên Render

- **Platform:** Render (`runtime: docker`, Root Directory: `06-lab-complete`, Region: `Singapore`, kết nối Render Key Value `day14-agent-redis` cho `REDIS_URL`)
- **Public URL:** https://k5-l3b-day14-buingochung-2a202603770.onrender.com (chi tiết xem [DEPLOYMENT.md](DEPLOYMENT.md))
- **Kết quả kiểm thử trực tiếp URL public:**
  - `GET /health` → `200 OK` (`{"status":"ok","environment":"production","version":"1.0.0",...}`)
  - `GET /ready` → `200 OK` (`{"status":"ready","redis":"connected"}`)
  - `POST /ask` (không có `X-API-Key`) → `401 Unauthorized` (`{"detail":"Invalid or missing API key"}`)
  - `POST /ask` (có `X-API-Key` hợp lệ) → `200 OK` (xem ảnh `screenshots/test.png`)
- **Screenshots:**
  - [Dashboard](screenshots/dashboard.png)
  - [Service running](screenshots/running.png)
  - [Test results](screenshots/test.png)

---

### So sánh `railway.toml` vs `render.yaml`

| Tiêu chí | `railway.toml` (Railway) | `render.yaml` (Render Blueprint) |
| --- | --- | --- |
| **Định dạng & triết lý** | TOML (`[build]`, `[deploy]`), gọn nhẹ, cấu hình **một service đơn lẻ** theo mô hình Config-as-Code | YAML (`services:`), chuẩn **Infrastructure as Code (IaC)** khai báo trọn bộ nhiều service trong cùng một file |
| **Khai báo hạ tầng phụ trợ (Redis/DB)** | Không khai báo Redis/DB trong `railway.toml` — phải thêm service Redis riêng trên Dashboard/CLI rồi liên kết biến tham chiếu | Khai báo trực tiếp cả `type: web` lẫn `type: keyvalue` (Redis) trong cùng file và tự nối `REDIS_URL` bằng `fromService` |
| **Quản lý biến môi trường & secrets** | Đặt ngoài file qua Railway Dashboard hoặc `railway variables set` | Khai báo danh sách `envVars` ngay trong YAML; bảo vệ secret bằng `generateValue: true` (tự sinh ngẫu nhiên) hoặc `sync: false` (nhập tay trên Dashboard) |
| **Build & Health check** | `builder = "DOCKERFILE"` / `"NIXPACKS"`, `healthcheckPath = "/health"`, `restartPolicyType = "ON_FAILURE"` | `runtime: docker` / `python`, `dockerfilePath`, `healthCheckPath: /health`, `region`, `plan`, `autoDeploy: true` |
| **Khi nào chọn?** | Prototype/MVP nhanh qua CLI (`railway up`), ít cấu hình ban đầu | Muốn version-control toàn bộ kiến trúc (web + Redis + env contract) trong Git để tái tạo môi trường nhất quán |

---

### Exercise 3.3: Phân tích CI/CD Pipeline GCP Cloud Run (`03-cloud-deployment/production-cloud-run/`)

Đọc `cloudbuild.yaml` và `service.yaml`, pipeline CI/CD tự động khi push lên nhánh `main` đi qua 4 bước tuần tự (`waitFor`):
1. **Test (`id: test`):** Dùng image `python:3.11-slim` cài `requirements.txt` + `pytest` và chạy `pytest tests/ -v`; nếu test fail thì dừng pipeline ngay.
2. **Build (`id: build`):** Dùng `gcr.io/cloud-builders/docker` build Docker image gắn 2 tag `:$COMMIT_SHA` và `:latest`, tận dụng `--cache-from=...:latest` để tăng tốc layer cache.
3. **Push (`id: push`):** Đẩy toàn bộ tag image lên Container Registry (`gcr.io/$PROJECT_ID/ai-agent`).
4. **Deploy (`id: deploy`):** Gọi `gcloud run deploy` triển khai bản `:$COMMIT_SHA` lên Cloud Run region `asia-southeast1`, cấu hình autoscale (`min-instances=1` tránh cold start, `max-instances=10`, concurrency 80, 512Mi RAM / 1 CPU), inject secret từ **Google Secret Manager** (`--set-secrets` / `secretKeyRef` trong `service.yaml`, không hardcode) và cấu hình `livenessProbe` (`/health`) cùng `startupProbe` (`/ready`).

## Part 4: API Security

### Exercise 4.1: API Key Authentication (`04-api-gateway/develop/`)

**Trả lời câu hỏi:**
1. **API key được check ở đâu?**
   - Trong `04-api-gateway/develop/app.py`, header `X-API-Key` được khai báo bằng `APIKeyHeader(name="X-API-Key", auto_error=False)` (dòng 36) và kiểm tra trong dependency `verify_api_key()` (dòng 39–54), sau đó inject vào endpoint `POST /ask` qua `_key: str = Depends(verify_api_key)` (dòng 70). Các endpoint `/`, `/health` vẫn để public.
2. **Điều gì xảy ra nếu thiếu hoặc sai key?**
   - Thiếu header `X-API-Key` → trả về **`401 Unauthorized`** (`Missing API key...`).
   - Có header nhưng không khớp `AGENT_API_KEY` → bản develop mẫu trả về **`403 Forbidden`** (`Invalid API key.`). *(Lưu ý: ở Part 6 chuẩn chấm yêu cầu cả thiếu lẫn sai key đều trả `401`.)*
3. **Làm sao rotate key an toàn (zero-downtime)?**
   - Hỗ trợ chấp nhận **đồng thời danh sách nhiều key** (ví dụ `AGENT_API_KEYS=old_key,new_key` lưu trên Secret Manager/biến môi trường nền tảng) → cập nhật client sang `new_key` → theo dõi log xác nhận không còn traffic dùng `old_key` → gỡ `old_key` khỏi biến môi trường và reload/redeploy.

**Kết quả test thực tế (`AGENT_API_KEY=secret-key-123 python app.py`):**

```text
# Không có API key → 401
$ curl -sS -i -X POST "http://localhost:8000/ask" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 401 Unauthorized
content-type: application/json

{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}

# Sai API key → 403
$ curl -sS -i -X POST "http://localhost:8000/ask" -H "X-API-Key: wrong-key" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 403 Forbidden
content-type: application/json

{"detail":"Invalid API key."}

# Đúng API key → 200
$ curl -sS -i -X POST "http://localhost:8000/ask" -H "X-API-Key: <REDACTED_KEY>" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 200 OK
content-type: application/json

{"question":"Hello","answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}
```

---

### Exercise 4.2: JWT Authentication (`04-api-gateway/production/`)

**Luồng hoạt động JWT (`auth.py`):**
1. Client gửi `username`/`password` (`student`/`demo123`) tới `POST /auth/token`.
2. `authenticate_user()` kiểm tra thông tin đăng nhập; nếu hợp lệ, `create_token()` ký JWT bằng thuật toán `HS256` với `SECRET_KEY` (đọc từ `JWT_SECRET`), payload chứa `sub` (username), `role`, `iat` và `exp` (hết hạn sau 60 phút).
3. Client gửi token trong header `Authorization: Bearer <TOKEN>` ở các request tiếp theo.
4. `verify_token()` xác minh chữ ký và thời hạn một cách **stateless** (không cần tra DB): thiếu header hoặc token hết hạn → `401 Unauthorized`; token bị sửa/sai chữ ký → `403 Forbidden`.

**Kết quả test thực tế (đã che JWT token):**

```text
# Gọi /ask không có JWT → 401
$ curl -sS -i -X POST "http://localhost:8000/ask" -H "Content-Type: application/json" -d '{"question": "Explain JWT"}'
HTTP/1.1 401 Unauthorized
www-authenticate: Bearer
content-type: application/json
x-content-type-options: nosniff
x-frame-options: DENY
x-xss-protection: 1; mode=block
referrer-policy: strict-origin-when-cross-origin

{"detail":"Authentication required. Include: Authorization: Bearer <token>"}

# Đăng nhập POST /auth/token (student/demo123) → nhận JWT: eyJhbGciOiJI...<REDACTED>

# Gọi /ask có JWT (Request 1) → 200
$ curl -sS -i -X POST "http://localhost:8000/ask" -H "Authorization: Bearer <REDACTED_TOKEN>" -H "Content-Type: application/json" -d '{"question": "Explain JWT"}'
HTTP/1.1 200 OK
content-type: application/json
x-content-type-options: nosniff
x-frame-options: DENY

{"question":"Explain JWT","answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé.","usage":{"requests_remaining":9,"budget_remaining_usd":1.6e-05}}
```

---

### Exercise 4.3: Rate Limiting (`04-api-gateway/production/rate_limiter.py`)

**Trả lời câu hỏi:**
1. **Algorithm nào được dùng?**
   - **Sliding Window Log** (cửa sổ trượt 60 giây): mỗi `user_id` có một `deque` lưu các timestamp request; mỗi lần kiểm tra sẽ `popleft()` mọi timestamp `< now - window_seconds`, sau đó so sánh `len(window) >= max_requests`. Nếu vượt ngưỡng thì trả `429` kèm `Retry-After`. *(Trong production nhiều instance, phải lưu bằng Redis Sorted Set `ZREMRANGEBYSCORE` → `ZCARD` → `ZADD` → `EXPIRE` thay vì RAM.)*
2. **Limit là bao nhiêu requests/minute?**
   - Role `user` (`student`): **10 requests / 60 giây** (`rate_limiter_user`).
   - Role `admin` (`teacher`): **100 requests / 60 giây** (`rate_limiter_admin`).
3. **Làm sao bypass hoặc nâng giới hạn cho admin?**
   - Trong `app.py` (dòng 141), hệ thống chọn limiter theo `role` lấy từ JWT: `limiter = rate_limiter_admin if role == "admin" else rate_limiter_user`. Nếu muốn bypass hoàn toàn cho admin thì bỏ qua `limiter.check()` khi `role == "admin"` (tuy nhiên đặt trần cao như 100 req/phút vẫn an toàn hơn để tránh lỗi vòng lặp vô hạn làm sập hệ thống).

**Kết quả test vòng lặp 15 requests (tài khoản `student`, limit = 10 req/phút):**

```text
Request  1 -> HTTP 200 (requests_remaining: 9)
Request  2 -> HTTP 200 (requests_remaining: 8)
Request  3 -> HTTP 200 (requests_remaining: 7)
Request  4 -> HTTP 200 (requests_remaining: 6)
Request  5 -> HTTP 200 (requests_remaining: 5)
Request  6 -> HTTP 200 (requests_remaining: 4)
Request  7 -> HTTP 200 (requests_remaining: 3)
Request  8 -> HTTP 200 (requests_remaining: 2)
Request  9 -> HTTP 200 (requests_remaining: 1)
Request 10 -> HTTP 200 (requests_remaining: 0)
Request 11 -> HTTP 429 | {"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":59}}
Request 12 -> HTTP 429 | ...
...
Request 15 -> HTTP 429 | ...
```

**Output `curl -i` đầy đủ khi chạm ngưỡng `429`:**

```text
$ curl -sS -i -X POST "http://localhost:8000/ask" -H "Authorization: Bearer <REDACTED_TOKEN>" -H "Content-Type: application/json" -d '{"question": "Trigger 429"}'
HTTP/1.1 429 Too Many Requests
x-ratelimit-limit: 10
x-ratelimit-remaining: 0
x-ratelimit-reset: 1795679141
retry-after: 59
content-type: application/json
x-content-type-options: nosniff
x-frame-options: DENY

{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":59}}
```

---

### Exercise 4.4: Cost Guard (`04-api-gateway/production/cost_guard.py`)

**Phân tích cơ chế hiện tại & kết quả `GET /me/usage`:**
- `CostGuard` tính chi phí theo số token input/output (`$0.00015 / 1K input tokens`, `$0.0006 / 1K output tokens`), áp dụng 2 tầng kiểm soát:
  - **Per-user daily budget** (`$1.0/ngày`): vượt ngưỡng → `HTTP 402 Payment Required`; chạm 80% → ghi log cảnh báo (`WARNING`).
  - **Global daily budget** (`$10.0/ngày`): vượt ngưỡng → `HTTP 503 Service Unavailable` + log `CRITICAL` để chặn cháy ví toàn hệ thống.
- Sau 10 request thành công ở Exercise 4.3, `GET /me/usage` trả về:

```json
{"user_id":"student","date":"2026-11-26","requests":10,"input_tokens":40,"output_tokens":304,"cost_usd":0.000188,"budget_usd":1.0,"budget_remaining_usd":0.999812,"budget_used_pct":0.0}
```

**Cách triển khai Cost Guard production với Redis (stateless):**
- Thay vì lưu dict `_records` trong RAM (sẽ bị mất khi restart và không đồng bộ khi chạy nhiều worker/instance), lưu tổng chi phí vào Redis với key theo chu kỳ thời gian:
  - Theo tháng: `budget:{user_id}:{YYYY-MM}` (TTL `32 * 24 * 3600` giây để tự dọn cuối tháng).
  - Theo ngày: `cost:daily:{YYYY-MM-DD}` (TTL `2 * 24 * 3600` giây).
- **Trước khi gọi LLM (`check_budget`):** đọc `float(r.get(key) or 0)`; nếu `current + estimated_cost > budget_limit` (hoặc `current >= budget_limit`) thì chặn ngay với `HTTP 402`.
- **Sau khi gọi LLM (`record_cost`):** tính chi phí thực từ `input_tokens`/`output_tokens`, cộng nguyên tử bằng `r.incrbyfloat(key, cost)` và đặt `r.expire(key, ttl)`.

**Tại sao cần cả Rate Limiting lẫn Cost Guard?**
- **Rate Limiting bảo vệ tốc độ / lưu lượng (RPS):** chống spam, brute-force, DDoS và tránh quá tải worker/database trong thời gian ngắn.
- **Cost Guard bảo vệ tiền / ngân sách token:** với AI Agent, chi phí phụ thuộc vào *độ dài prompt/response và model*, không chỉ số lượng request. Một user gửi đều đặn 5 req/phút (dưới ngưỡng rate limit) nhưng mỗi câu rất dài suốt cả ngày vẫn có thể tiêu hàng chục USD — chỉ Cost Guard mới chặn được tình huống này.

## Part 5: Scaling & Reliability

### Exercise 5.1: Health Check (`/health`) vs Readiness Check (`/ready`)

**Phân biệt Liveness và Readiness:**

| Endpoint | Loại probe | Câu hỏi kiểm tra | Hành động của platform / Load Balancer khi fail |
| --- | --- | --- | --- |
| `GET /health` | **Liveness probe** | Process ứng dụng còn sống không? | Restart container nếu trả non-200 hoặc timeout |
| `GET /ready` | **Readiness probe** | Instance đã sẵn sàng nhận traffic chưa (đã khởi tạo xong, không đang shutdown, kết nối được Redis/DB)? | Trả `503` → Load Balancer tạm ngừng gửi traffic mới vào instance này (không restart oan container khi phụ thuộc ngoài tạm chập chờn) |

**Kết quả test thực tế bản `05-scaling-reliability/develop/app.py`:**

```text
$ curl -sS -i "http://localhost:8000/health"
HTTP/1.1 200 OK
content-type: application/json

{"status":"ok","uptime_seconds":0.4,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T07:47:56.904466+00:00","checks":{"memory":{"status":"ok","note":"psutil not installed"}}}

$ curl -sS -i "http://localhost:8000/ready"
HTTP/1.1 200 OK
content-type: application/json

{"ready":true,"in_flight_requests":1}
```

---

### Exercise 5.2: Graceful Shutdown (`SIGTERM`)

**Cơ chế trong `05-scaling-reliability/develop/app.py`:**
- Middleware `track_requests` đếm `_in_flight_requests` tăng khi vào request và giảm trong khối `finally`.
- `uvicorn.run(..., timeout_graceful_shutdown=30)` nhận `SIGTERM`, ngừng nhận kết nối mới và chạy phần shutdown trong `lifespan`: đặt `_is_ready = False` (để `/ready` trả `503`), chờ `_in_flight_requests == 0` (tối đa 30s) rồi thoát sạch với exit code `0`.

**Kết quả test thực tế (gửi `POST /ask` và `kill -SIGTERM <PID>` ngay khi đang xử lý):**

```text
# Request đang xử lý vẫn hoàn tất 200 OK:
HTTP/1.1 200 OK
content-type: application/json
{"answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé."}

# Server logs xác nhận tắt an toàn:
INFO:     Shutting down
INFO:     127.0.0.1:42752 - "POST /ask?question=Long+task HTTP/1.1" 200 OK
INFO:     Waiting for application shutdown.
2026-11-26 07:48:00,042 INFO 🔄 Graceful shutdown initiated...
2026-11-26 07:48:00,042 INFO ✅ Shutdown complete
INFO:     Application shutdown complete.
INFO:     Finished server process [2193]
2026-11-26 07:48:00,042 INFO Received signal 15 — uvicorn will handle graceful shutdown
```

---

### Exercise 5.3: Stateless Design với Redis

**Tại sao lưu state trong RAM bị hỏng khi scale ngang?**
- Mỗi container/instance có vùng nhớ RAM riêng biệt. Nếu `conversation_history` nằm trong biến dict toàn cục: request lượt 1 của User A rơi vào Instance 1 (lưu vào RAM Instance 1), request lượt 2 rơi vào Instance 2 sẽ không thấy lịch sử hội thoại cũ → mất ngữ cảnh/session; đồng thời mọi restart/deploy đều xóa sạch dữ liệu.
- **Giải pháp trong `05-scaling-reliability/production/app.py`:** tách toàn bộ session ra Redis chung bằng `save_session()` (`_redis.setex(f"session:{session_id}", 3600, serialized)`) và `load_session()` (`_redis.get(...)`), giới hạn 20 messages gần nhất và tự hết hạn sau 1 giờ. Nhờ đó mọi instance đều hoàn toàn giống nhau và có thể scale ngang hoặc thay thế tự do.

---

### Exercise 5.4 & 5.5: Load Balancing (Nginx + 3 Agent Instances) & `test_stateless.py`

Khởi chạy stack 3 instance agent + Redis + Nginx với `-p k5-day14-scaling` (`touch .env.local`; trên máy hiện port 8080 bị tiến trình khác chiếm nên dùng override tạm map Nginx sang `18080:80` để test mà không sửa file gốc trong repo):

```bash
cd 05-scaling-reliability/production
touch .env.local
docker compose -p k5-day14-scaling up -d --build --scale agent=3
docker compose -p k5-day14-scaling ps
```

**Trạng thái các container (`docker compose ps`):**

```text
NAME                       IMAGE                    SERVICE   STATUS                    PORTS
k5-day14-scaling-agent-1   k5-day14-scaling-agent   agent     Up 39 seconds (healthy)   8000/tcp
k5-day14-scaling-agent-2   k5-day14-scaling-agent   agent     Up 39 seconds (healthy)   8000/tcp
k5-day14-scaling-agent-3   k5-day14-scaling-agent   agent     Up 39 seconds (healthy)   8000/tcp
k5-day14-scaling-nginx-1   nginx:alpine             nginx     Up 3 seconds              0.0.0.0:18080->80/tcp
k5-day14-scaling-redis-1   redis:7-alpine           redis     Up 49 seconds (healthy)   6379/tcp
```

**Kết quả chạy `test_stateless.py`:**

```text
Session ID: 721125d6-d829-457b-83bd-86bcdaab04fe

Request 1: [instance-1f600c]  Q: What is Docker?
Request 2: [instance-e5d9f5]  Q: Why do we need containers?
Request 3: [instance-b92e5a]  Q: What is Kubernetes?
Request 4: [instance-1f600c]  Q: How does load balancing work?
Request 5: [instance-e5d9f5]  Q: What is Redis used for?

Total requests: 5
Instances used: {'instance-e5d9f5', 'instance-b92e5a', 'instance-1f600c'}
✅ All requests served despite different instances!

--- Conversation History ---
Total messages: 10
✅ Session history preserved across all instances via Redis!
```

**Kiểm tra phân tải round-robin của Nginx (`X-Served-By`) và khả năng chịu lỗi (failover):**

```text
Req 1: X-Served-By: 172.20.0.3:8000 | instance=instance-1f600c redis=True
Req 2: X-Served-By: 172.20.0.5:8000 | instance=instance-e5d9f5 redis=True
Req 3: X-Served-By: 172.20.0.4:8000 | instance=instance-b92e5a redis=True
Req 4: X-Served-By: 172.20.0.3:8000 | instance=instance-1f600c redis=True
Req 5: X-Served-By: 172.20.0.5:8000 | instance=instance-e5d9f5 redis=True
Req 6: X-Served-By: 172.20.0.4:8000 | instance=instance-b92e5a redis=True
```

- **Giải thích kết quả:** 5 câu hỏi trong cùng một `session_id` được Nginx chia đều round-robin qua cả 3 instance khác nhau (`instance-1f600c`, `instance-e5d9f5`, `instance-b92e5a`), nhưng toàn bộ 10 tin nhắn (5 user + 5 assistant) vẫn được bảo toàn liên tục nhờ lưu chung trên Redis.
- **Kiểm thử chịu lỗi bổ sung:** Khi dừng đột ngột 1 container (`docker stop k5-day14-scaling-agent-1`), nhờ cấu hình `proxy_next_upstream error timeout http_503; proxy_next_upstream_tries 3;` trong `nginx.conf`, 3 request liên tiếp gửi ngay sau đó vẫn trả `200 OK` qua 2 instance còn lại (`instance-1f600c`, `instance-b92e5a`).
- Sau khi test đã dọn sạch stack bằng `docker compose -p k5-day14-scaling down -v` và xóa `.env.local` tạm.

## Part 6: Final Project (`check_production_ready.py`)

Đã hoàn thiện toàn bộ mã nguồn và cấu hình trong `06-lab-complete/`:
- `app/config.py`: đọc cấu hình từ biến môi trường (`PORT`, `ENVIRONMENT`, `APP_VERSION`, `LOG_LEVEL`, `AGENT_API_KEY`, `REDIS_URL`, `RATE_LIMIT_PER_MINUTE`, `DAILY_BUDGET_USD`, `MONTHLY_BUDGET_USD`).
- `app/redis_client.py`: kết nối Redis lazy (không ping khi import để container vẫn khởi động được khi chưa có Redis) + `redis_healthy()`.
- `app/auth.py`: kiểm tra header `X-API-Key` bằng `secrets.compare_digest`, thiếu/sai → `401`.
- `app/rate_limiter.py`: sliding window 60s nguyên tử bằng Lua script trên Redis Sorted Set (`ZREMRANGEBYSCORE` → `ZCARD` → `ZADD` → `EXPIRE`), vượt ngưỡng → `429` kèm `Retry-After`, bảo toàn state sau khi restart agent.
- `app/cost_guard.py`: theo dõi chi phí token theo ngày và tháng trong Redis (`INCRBYFLOAT` + `EXPIRE`), vượt `DAILY_BUDGET_USD` hoặc `MONTHLY_BUDGET_USD` → `402`.
- `app/main.py`: `GET /health` (luôn `200`), `GET /ready` (`200` / `503` khi mất Redis), `POST /ask` nối đủ `Auth → Rate Limit → Cost Guard → LLM → Record Cost`, custom `JsonFormatter` xuất JSON hợp lệ cho mọi dòng log, middleware ẩn stack trace khi gặp lỗi bất ngờ, và `lifespan` hỗ trợ graceful shutdown.
- `Dockerfile` (multi-stage `python:3.11-slim`, non-root `appuser`, `HEALTHCHECK`, `exec uvicorn` làm PID 1 nghe theo `${PORT:-8000}`, kích thước đo thực tế **69 MB**, `docker stop` thoát với exit code `0` trong **0.8s**), `.dockerignore`, `docker-compose.yml` (`agent` + `redis`), `.env.example`, `railway.toml` và `render.yaml`.

**Kết quả chạy `python check_production_ready.py` bản đầy đủ (có Docker, chạy trong WSL2 `os.name=posix`):**

```text
================================================================
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ✅ Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 12/12 tiêu chí đạt · 43/43 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
================================================================
```

---

## AI Log

- **CP0 & Part 1:**
  - *Hỏi gì:* Nhờ AI đọc repo tóm tắt yêu cầu lab, gợi ý thứ tự làm bài theo chuẩn K5, kiểm tra môi trường WSL2/Docker và đối chiếu code `develop/app.py` vs `production/app.py`.
  - *Nhận gì:* Hướng dẫn cài `uv` và tạo venv Python 3.12 (`os.name=posix`) trong WSL2, danh sách anti-patterns kèm số dòng code và cấu trúc mục Part 1 cho `MISSION_ANSWERS.md`.
  - *Tự kiểm tra & xác minh:* Tự chạy trực tiếp cả `01-localhost-vs-production/develop/app.py` và `01-localhost-vs-production/production/app.py` trên WSL2, gọi `curl` kiểm tra thực tế các endpoint (`/`, `/ask`, `/health`, `/ready`, `/metrics`), đối chiếu log server và xóa file `.env` tạm sau khi test.
- **CP2 (Part 2 — Docker):**
  - *Hỏi gì:* Nhờ AI hỗ trợ phân tích 2 Dockerfile, `docker-compose.yml`, `nginx.conf` và chạy script build/test tự động trong WSL2.
  - *Nhận gì:* Câu trả lời 4 ý Exercise 2.1, sơ đồ kiến trúc stack Exercise 2.4 và script chạy build/test theo đúng lưu ý K5 (build từ gốc repo, dùng `-p k5-day14-docker`).
  - *Tự kiểm tra & xác minh:* Tự build 2 image thật trên Docker trong WSL2, đo dung lượng trực tiếp bằng `docker images my-agent` (`1.67GB` vs `240MB`, giảm `85.6%`), chạy stack 4 service (`nginx`, `agent`, `redis`, `qdrant`), kiểm tra HTTP 200 kèm security headers qua Nginx rồi dọn sạch bằng `docker compose -p k5-day14-docker down -v`.
- **CP2 (Part 2 — Docker):**
  - *Hỏi gì:* Nhờ AI đọc `02-docker/` để giải thích Dockerfile single-stage vs multi-stage, `docker-compose.yml`, `nginx.conf` và viết kịch bản chạy kiểm thử đúng lưu ý lớp K5 (build từ gốc repo, dùng `-p k5-day14-docker`, tạo/xóa `.env.local`).
  - *Nhận gì:* Câu trả lời lý thuyết Exercise 2.1, sơ đồ kiến trúc stack 2.4 và script tự động build, đo size, test Nginx.
  - *Tự kiểm tra & xác minh:* Đã bật WSL Integration cho `Ubuntu-24.04`, chạy `docker run --rm hello-world`, tự build hai image và đo trực tiếp bằng `docker images` (`1.67GB` vs `240MB`, giảm `85.6%`), test trực tiếp `/health` và `/ask` qua Nginx (`200 OK` kèm security headers), rồi `down -v` dọn sạch stack.
- **CP3 (Part 4 — API Security):**
  - *Hỏi gì:* Nhờ AI đọc `04-api-gateway/` (API Key, JWT, Rate Limiter, Cost Guard) và tạo kịch bản chạy kiểm thử đúng lưu ý lớp K5 (`AGENT_API_KEY=secret-key-123`, tài khoản `student/demo123` tại `/auth/token`).
  - *Nhận gì:* Script cài `pyjwt` vào venv WSL2, chạy lần lượt bản `develop` và `production`, kiểm chứng `401`/`403`/`200`/`429` và `/me/usage`, cùng phần phân tích lý thuyết cho `MISSION_ANSWERS.md`.
  - *Tự kiểm tra & xác minh:* Chạy thực tế trên WSL2, xác nhận request 1–10 trả `200`, request 11–15 trả `429` kèm header `Retry-After: 59`, đối chiếu usage `10` requests (`cost_usd: 0.000188`), che toàn bộ token/key trước khi dán vào `MISSION_ANSWERS.md` và tắt sạch server sau khi test.
- **CP4 (Part 5 — Scaling & Reliability):**
  - *Hỏi gì:* Nhờ AI đọc `05-scaling-reliability/`, hướng dẫn kiểm thử health/readiness, graceful shutdown `SIGTERM` và chạy stack 3 agent + Redis + Nginx bằng Docker Compose (`-p k5-day14-scaling`), đồng thời xử lý lỗi `429 Too Many Requests` từ Docker Hub và xung đột cổng `8080`.
  - *Nhận gì:* Cách pull mirror `public.ecr.aws/docker/library/python:3.11-slim` rồi tag `python:3.11-slim` để tránh rate limit Docker Hub, file override tạm sang cổng `18080` khi test, và kịch bản kiểm tra round-robin + failover.
  - *Tự kiểm tra & xác minh:* Tự chạy test `SIGTERM` trên WSL2 thấy request đang chạy vẫn trả `200 OK` và log shutdown sạch; chạy `test_stateless.py` xác nhận 5 request phân tán qua cả 3 instance nhưng giữ đủ 10 messages trong Redis; thử `docker stop` 1 instance vẫn phục vụ không lỗi; sau cùng `down -v` và xóa `.env.local`.
- **CP5 (Part 6 — Final Project trong `06-lab-complete/`):**
  - *Hỏi gì:* Nhờ AI phân tích yêu cầu hợp đồng trong `06-lab-complete/README.md` và `check_production_ready.py`, sau đó hỗ trợ hoàn thiện các file TODO trong `app/`, `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `.env.example`, `railway.toml`, `render.yaml`.
  - *Nhận gì:* Mã nguồn hoàn chỉnh cho 6 module trong `app/` (config env, Redis client lazy, API key auth dùng `secrets.compare_digest`, sliding-window rate limiter bằng Redis Lua script, cost guard theo ngày/tháng trên Redis, JSON logger & lifespan graceful shutdown) và cấu hình Docker/deploy multi-stage.
  - *Tự kiểm tra & xác minh:* Cài dependencies vào venv WSL2 (`os.name=posix`), chạy bản đầy đủ `python check_production_ready.py` (không sửa script chấm) đạt `PASS 12/12` (`43/43 checks passed`), xác nhận image chỉ `69 MB` và `docker stop` thoát `exit code 0` trong `0.8s`.
- **CP6 (chuẩn bị Render) & CP7 (Part 7 Bước 1 — Benchmark local):**
  - *Hỏi gì:* Nhờ AI cập nhật `render.yaml` hỗ trợ Key Value Redis, so sánh `railway.toml` vs `render.yaml`, phân tích pipeline Cloud Run, thêm metric `agent_question_length_chars`, chạy toàn bộ load test & eval local và tạo CI quality gate `.github/workflows/eval.yml`.
  - *Nhận gì:* Cấu hình `render.yaml` mới, nội dung lý thuyết Part 3, đoạn code Histogram `agent_question_length_chars`, 2 entry `KNOWLEDGE_BASE` bổ sung cho `jwt` và `hpa`, workflow CI và bản nháp `BENCHMARK_REPORT.md`.
  - *Tự kiểm tra & xác minh:* Tự tạo Render Key Value (`day14-agent-redis`) và Web Service (`06-lab-complete`, Docker, Singapore) trên Render Dashboard, sinh `AGENT_API_KEY` bảo mật trên Render, kiểm chứng đủ 4 lệnh CP6 (`200`, `200`, `401`, `200`) và chụp 3 ảnh (`dashboard.png`, `running.png`, `test.png`). Chạy thật toàn bộ 7 bài `load_test.py` và 3 bài `run_eval.py` (`eval_v2_fixed` đạt `23/23` — `100%`, `0 regression`, không sửa `golden_dataset.jsonl`), copy đủ 10 file JSON ra `reports/`.
- **CP8 (Part 7 Bước 2 — Observability stack Docker & Hoàn thiện nộp bài):**
  - *Hỏi gì:* Nhờ AI hỗ trợ dựng stack Observability (`06-lab-complete/benchmark-observability/production/`), khắc phục lỗi Docker Hub 429 & `ModuleNotFoundError: uvicorn` trong Dockerfile mẫu, chạy benchmark Locust headless `scale_1` vs `scale_3`, kiểm thử `promtool`, trích xuất slow/error trace khớp JSON log và chạy thí nghiệm fault injection kích alert.
  - *Nhận gì:* Bổ sung `ENV PYTHONUSERBASE=/home/agent/.local` vào `production/Dockerfile`, kịch bản chạy `promtool`, Locust headless (`scale_1_stats.csv`, `scale_3_stats.csv`), fault injection và hoàn thiện mục 4–6 của `BENCHMARK_REPORT.md`.
  - *Tự kiểm tra & xác minh:* Tự mở trực tiếp Prometheus, Grafana và Jaeger trên trình duyệt xác minh cả 4/4 alerts đang `FIRING`, kiểm tra biểu đồ 4 Golden Signals, đối chiếu trace `3ab837c836d258df19e94406b37856fb` (`1694.9 ms`, span `chat mock-llm-small` `1668.5 ms`) và trace lỗi `f00f184c0c420211f04510c095fa91d1`, chụp đủ 4 ảnh vào `screenshots/` và đối chiếu mọi con số trong `BENCHMARK_REPORT.md` khớp file CSV/JSON.

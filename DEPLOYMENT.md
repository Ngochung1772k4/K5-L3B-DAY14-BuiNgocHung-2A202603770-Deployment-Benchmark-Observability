# Deployment Information

## Public URL
https://k5-l3b-day14-buingochung-2a202603770.onrender.com

## Platform
**Render** (Web Service — Runtime: `Docker`, Root Directory: `06-lab-complete`, Region: `Singapore`, kết nối Render Key Value `day14-agent-redis` trên cùng region)

## Test Commands

Đặt biến môi trường trước khi chạy (thay `<YOUR_API_KEY>` bằng `AGENT_API_KEY` đặt trên Render Dashboard):

```bash
export BASE="https://k5-l3b-day14-buingochung-2a202603770.onrender.com"
export AGENT_API_KEY="<YOUR_API_KEY>"
```

### 1. Bộ 4 lệnh tự kiểm tra (CP6)

```bash
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"     # 200
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"      # 200
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"question":"Hello"}'   # 401
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'   # 200
```

### 2. Kiểm tra chi tiết response

```bash
# Health check (Liveness)
curl -sS "$BASE/health"
# Expected: {"status":"ok","uptime_seconds":...,"environment":"production","version":"1.0.0"}

# Readiness check (Redis connected)
curl -sS "$BASE/ready"
# Expected: {"status":"ready","redis":"connected"}

# API Test (không có key → 401)
curl -sS -i -X POST "$BASE/ask" \
  -H "Content-Type: application/json" \
  -d '{"question": "Hello"}'
# Expected: HTTP/1.1 401 Unauthorized {"detail":"Invalid or missing API key"}

# API Test (có API key → 200)
curl -sS -i -X POST "$BASE/ask" \
  -H "X-API-Key: $AGENT_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"user_id": "test", "question": "What is deployment?"}'
# Expected: HTTP/1.1 200 OK {"question":"What is deployment?","answer":...,"cost_usd":...,"requests_remaining":...}
```

## Environment Variables Set (trên Render Dashboard — không lưu trong Git)

- `PORT` *(Render tự động inject)*
- `ENVIRONMENT` (`production`)
- `AGENT_API_KEY` *(secret sinh ngẫu nhiên trên Render Dashboard)*
- `REDIS_URL` *(Internal Key Value URL của `day14-agent-redis` trong cùng region Singapore)*
- `RATE_LIMIT_PER_MINUTE` (`10`)
- `DAILY_BUDGET_USD` (`1.0`)
- `MONTHLY_BUDGET_USD` (`10.0`)
- `LOG_LEVEL` (`INFO`)

## Screenshots

- [Deployment dashboard](screenshots/dashboard.png)
- [Service running](screenshots/running.png)
- [Test results](screenshots/test.png)

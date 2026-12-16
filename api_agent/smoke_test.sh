#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
AUTH_TOKEN="${API_AGENT_AUTH_TOKEN:?Задай API_AGENT_AUTH_TOKEN}"
LLM_BASE_URL="${LLM_BASE_URL:?Задай LLM_BASE_URL}"
LLM_API_KEY="${LLM_API_KEY:?Задай LLM_API_KEY}"
LLM_MODEL="${LLM_MODEL:-qwen3.5-2b}"

RUN_ID="$(date +%s)"
USER_A="alice_${RUN_ID}"
USER_B="bob_${RUN_ID}"
TMP_RESP="$(mktemp)"
trap 'rm -f "$TMP_RESP"' EXIT

check_status() {
  local expected="$1"
  shift
  local code
  code=$(curl -sS -o "$TMP_RESP" -w "%{http_code}" "$@")
  if [[ "$code" != "$expected" ]]; then
    echo "FAIL: ожидался HTTP $expected, получен $code"
    cat "$TMP_RESP"; echo
    exit 1
  fi
}

py_eval() {
  python3 -c "$1" "$TMP_RESP"
}

echo "=== 1. Проверка /docs и авторизации ==="
check_status 200 "$BASE_URL/docs"
check_status 401 "$BASE_URL/chats"
check_status 401 -H "X-Auth-Token: wrong-token" -H "X-User-Id: $USER_A" "$BASE_URL/chats"
check_status 401 -H "X-Auth-Token: $AUTH_TOKEN" "$BASE_URL/chats"
echo "[PASS] Авторизация работает"

echo "=== 2. Добавление LLM-конфига, создание чата и изоляция ==="
LLM_JSON=$(python3 -c 'import json, sys; print(json.dumps({"base_url": sys.argv[1], "api_key": sys.argv[2], "model": sys.argv[3]}))' \
  "$LLM_BASE_URL" "$LLM_API_KEY" "$LLM_MODEL")

check_status 201 \
  -X POST "$BASE_URL/llm-configs" \
  -H "Content-Type: application/json" \
  -H "X-Auth-Token: $AUTH_TOKEN" \
  -H "X-User-Id: $USER_A" \
  -d "$LLM_JSON"

check_status 201 \
  -X POST "$BASE_URL/chats" \
  -H "Content-Type: application/json" \
  -H "X-Auth-Token: $AUTH_TOKEN" \
  -H "X-User-Id: $USER_A" \
  -d '{"title": "smoke-test"}'
CHAT_ID=$(py_eval 'import json, sys; print(json.load(open(sys.argv[1]))["id"])')

# Второй пользователь не должен видеть чаты первого
check_status 200 -H "X-Auth-Token: $AUTH_TOKEN" -H "X-User-Id: $USER_B" "$BASE_URL/chats"
py_eval 'import json, sys; assert json.load(open(sys.argv[1])) == []'
check_status 404 -H "X-Auth-Token: $AUTH_TOKEN" -H "X-User-Id: $USER_B" "$BASE_URL/chats/$CHAT_ID"
echo "[PASS] Изоляция пользователей работает (chat_id=$CHAT_ID)"

echo "=== 3. Обычный чат без MCP ==="
check_status 200 \
  -X POST "$BASE_URL/chats/$CHAT_ID/messages" \
  -H "Content-Type: application/json" \
  -H "X-Auth-Token: $AUTH_TOKEN" \
  -H "X-User-Id: $USER_A" \
  -d '{"content": "Привет! Ответь одним словом: ОК"}'
py_eval 'import json, sys; d = json.load(open(sys.argv[1])); assert d["reply"].strip(); print("  LLM:", d["reply"])'

check_status 200 -H "X-Auth-Token: $AUTH_TOKEN" -H "X-User-Id: $USER_A" "$BASE_URL/chats/$CHAT_ID/messages"
py_eval 'import json, sys; msgs = json.load(open(sys.argv[1])); assert [m["role"] for m in msgs] == ["user", "assistant"]'
echo "[PASS] Чат без MCP и история работают"

echo "=== 4. Подключение встроенного арифметического MCP ==="
check_status 200 -H "X-Auth-Token: $AUTH_TOKEN" -H "X-User-Id: $USER_A" "$BASE_URL/mcps"
py_eval 'import json, sys; ids = [m["id"] for m in json.load(open(sys.argv[1]))]; assert "builtin-arithmetic" in ids'

check_status 200 \
  -X POST "$BASE_URL/chats/$CHAT_ID/mcps/builtin-arithmetic" \
  -H "X-Auth-Token: $AUTH_TOKEN" \
  -H "X-User-Id: $USER_A"
py_eval 'import json, sys; assert "builtin-arithmetic" in json.load(open(sys.argv[1]))["connected_mcp_ids"]'

check_status 200 \
  -X POST "$BASE_URL/chats/$CHAT_ID/messages" \
  -H "Content-Type: application/json" \
  -H "X-Auth-Token: $AUTH_TOKEN" \
  -H "X-User-Id: $USER_A" \
  -d '{"content": "Обязательно вызови инструменты multiply_by_two и divide: сначала умножь 21 на 2, затем раздели результат на 6. В ответе напиши итоговое число."}'
py_eval '
import json, sys
d = json.load(open(sys.argv[1]))
roles = [m["role"] for m in d["messages"]]
assert "tool" in roles, f"Ожидался вызов tool, роли: {roles}"
assert "7" in d["reply"], f"В ответе нет 7: {d.get('reply')}"
print("  LLM (c MCP):", d["reply"])
'
echo "[PASS] Встроенный арифметический MCP вызывается и пишется в историю"

echo "=== 5. Отключение MCP ==="
check_status 200 \
  -X DELETE "$BASE_URL/chats/$CHAT_ID/mcps/builtin-arithmetic" \
  -H "X-Auth-Token: $AUTH_TOKEN" \
  -H "X-User-Id: $USER_A"
py_eval 'import json, sys; assert json.load(open(sys.argv[1]))["connected_mcp_ids"] == []'

check_status 200 \
  -X POST "$BASE_URL/chats/$CHAT_ID/messages" \
  -H "Content-Type: application/json" \
  -H "X-Auth-Token: $AUTH_TOKEN" \
  -H "X-User-Id: $USER_A" \
  -d '{"content": "Умножь 15 на 2 с помощью доступных инструментов."}'
py_eval '
import json, sys
d = json.load(open(sys.argv[1]))
roles = [m["role"] for m in d["messages"]]
assert "tool" not in roles, f"После отключения MCP тулы не должны вызываться: {roles}"
print("  LLM (без MCP):", d["reply"])
'
echo "[PASS] После отключения MCP тулы недоступны"

echo "ВСЕ СЦЕНАРИИ ПРОШЛИ"
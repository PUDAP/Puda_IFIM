#!/bin/sh
# Create a last-value cache on telemetry keyed by machine_id once that table exists.
# Grafana: SELECT * FROM last_cache('telemetry', 'telemetry_last')
set -eu

HOST="${INFLUXDB3_HOST_URL:-http://influxdb:8181}"
TOKEN="${INFLUXDB_TOKEN:?INFLUXDB_TOKEN is required}"
DB="${INFLUXDB_DATABASE:-puda}"
CACHE_NAME="${INFLUXDB_LAST_CACHE_NAME:-telemetry_last}"
TTL="${INFLUXDB_LAST_CACHE_TTL:-10min}"

export INFLUXDB3_AUTH_TOKEN="$TOKEN"
export INFLUXDB3_HOST_URL="$HOST"

echo "Waiting for InfluxDB at $HOST"

i=0
while [ "$i" -lt 60 ]; do
  if influxdb3 ping --host "$HOST" >/dev/null 2>&1; then
    break
  fi
  # ping may not exist on 3.9; HTTP health is enough
  if command -v curl >/dev/null 2>&1; then
    curl -sf "$HOST/health" >/dev/null && break || true
  elif command -v python3 >/dev/null 2>&1; then
    python3 -c "import urllib.request; urllib.request.urlopen('$HOST/health', timeout=2)" 2>/dev/null && break || true
  fi
  i=$((i + 1))
  sleep 2
done

echo "Ensuring database $DB exists"
influxdb3 create database "$DB" --host "$HOST" --token "$TOKEN" 2>/dev/null || true

echo "Waiting for table telemetry in $DB (first logger health write)"
i=0
until influxdb3 query --host "$HOST" --token "$TOKEN" --database "$DB" \
  "SELECT machine_id FROM telemetry LIMIT 1" >/dev/null 2>&1
do
  i=$((i + 1))
  if [ "$i" -ge 180 ]; then
    echo "telemetry table not ready; check the logger and InfluxDB connection" >&2
    exit 1
  fi
  sleep 10
done

# A successful query confirms the requested cache exists even when it is empty.
if influxdb3 query --host "$HOST" --token "$TOKEN" --database "$DB" \
  "SELECT 1 FROM last_cache('telemetry', '$CACHE_NAME') LIMIT 1" >/dev/null 2>&1
then
  echo "Last-value cache $CACHE_NAME already exists"
  exit 0
fi

echo "Creating last-value cache $CACHE_NAME on $DB.telemetry (key=machine_id, ttl=$TTL)"
if influxdb3 create last_cache \
  --host "$HOST" \
  --token "$TOKEN" \
  --database "$DB" \
  --table telemetry \
  --key-columns machine_id \
  --count 1 \
  --ttl "$TTL" \
  "$CACHE_NAME"
then
  echo "Last-value cache $CACHE_NAME ready"
  exit 0
fi

echo "Could not create last-value cache $CACHE_NAME" >&2
exit 1

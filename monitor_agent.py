import requests
import time
import os

# Prometheus is the source of truth
PROMETHEUS_URL = "http://localhost:9090/api/v1/query"

def check_system_health():
    # 1. Query: Error Rate % (500s vs Total)
    error_query = '(sum(rate(http_requests_total{status="500"}[2m])) / sum(rate(http_requests_total[2m]))) * 100'
    
    # 2. Query: Leaked DB Connections (Our custom Gauge)
    db_leak_query = 'db_active_connections'

    try:
        # Fetch data from Prometheus
        err_resp = requests.get(PROMETHEUS_URL, params={'query': error_query}).json()
        db_resp = requests.get(PROMETHEUS_URL, params={'query': db_leak_query}).json()

        # Parse Error Rate
        errors = float(err_resp['data']['result'][0]['value'][1]) if err_resp['data']['result'] else 0.0
        
        # Parse DB Connections
        db_conns = float(db_resp['data']['result'][0]['value'][1]) if db_resp['data']['result'] else 0.0

        # Logic for Status
        if errors > 5.0 or db_conns > 10:
            status = "🔴 CRITICAL"
        elif errors > 0 or db_conns > 0:
            status = "🟡 WARNING"
        else:
            status = "🟢 HEALTHY"

        print("\n" + "="*30)
        print(f"SRE MONITORING DASHBOARD")
        print("="*30)
        print(f"Status:       {status}")
        print(f"Error Rate:   {errors:.2f}%")
        print(f"Active Leaks: {int(db_conns)} connections")
        print("-" * 30)

    except Exception as e:
        print(f"⚠️ Dashboard Sync Error: {e}")
        print("Check if Prometheus is running at :9090 and App at :8000")

if __name__ == "__main__":
    print("🕵️ Monitor Agent Active... (Polling every 5s)")
    while True:
        check_system_health()
        time.sleep(5)
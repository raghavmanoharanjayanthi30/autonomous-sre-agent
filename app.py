import os, time, psycopg2
from fastapi import FastAPI, Response
from prometheus_client import Counter, Gauge, make_asgi_app

app = FastAPI()

# --- METRICS ---
HTTP_REQS = Counter("http_requests_total", "Total requests", ["method", "endpoint", "status"])
DB_CONN_GAUGE = Gauge("db_active_connections", "Current leaked connections")

# --- DATABASE SETUP ---
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://sre_user:sre_password@db:5432/sre_db")
LEAKED_CONNS = []

def get_db():
    # In a real app, we use a 'with' block. Here, we manually control it to simulate leaks.
    return psycopg2.connect(DATABASE_URL)

@app.post("/orders")
def create_order():
    """Simulates writing an order to the DB."""
    try:
        conn = get_db()
        cur = conn.cursor()
        # Simulate work
        cur.execute("SELECT 1")
        
        # --- THE FAILURE LOGIC ---
        mode = os.getenv("CHAOS_MODE", "none")
        
        if mode == "leak":
            # WE "FORGET" TO CLOSE THE CONNECTION
            LEAKED_CONNS.append(conn)
            DB_CONN_GAUGE.set(len(LEAKED_CONNS))
        elif mode == "latency":
            # Simulate a slow database disk/query
            time.sleep(5)
            conn.close()
        else:
            # Normal healthy behavior
            conn.close()

        HTTP_REQS.labels(method="POST", endpoint="/orders", status="201").inc()
        return {"message": "Order Created"}
    except Exception as e:
        HTTP_REQS.labels(method="POST", endpoint="/orders", status="500").inc()
        return Response(content="DB Error", status_code=500)

# --- REPAIR ENDPOINTS (The 'Arms' of the Agent) ---
@app.post("/remedy/drain-connections")
def drain():
    global LEAKED_CONNS
    for c in LEAKED_CONNS: c.close()
    LEAKED_CONNS = []
    DB_CONN_GAUGE.set(0)
    return {"status": "Connections closed"}

@app.post("/remedy/reset-flags")
def reset():
    # In a real world, this might restart the service or clear a cache
    os.environ["CHAOS_MODE"] = "none"
    return {"status": "Flags cleared"}

import time

@app.get("/heavy-query")
def heavy_query():
    conn = get_db()
    cur = conn.cursor()
    # Simulates a complex analytical query that hangs the connection
    cur.execute("SELECT pg_sleep(60);") 
    conn.commit()
    cur.close()
    conn.close()
    return {"status": "Complete"}

@app.get("/simulate-deadlock")
def simulate_deadlock():
    # This will block the entire single-threaded event loop 
    # effectively "freezing" the container.
    import time
    while True:
        time.sleep(10)

app.mount("/metrics", make_asgi_app())
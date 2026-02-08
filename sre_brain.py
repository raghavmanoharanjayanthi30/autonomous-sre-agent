import os
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent

# --- TOOLS ---

@tool
def get_system_metrics():
    """Checks high-level HTTP error rates from Prometheus."""
    import requests
    url = "http://localhost:9090/api/v1/query"
    query = '(sum(rate(http_requests_total{status="500"}[2m])) / sum(rate(http_requests_total[2m]))) * 100'
    try:
        res = requests.get(url, params={'query': query}).json()
        result = res['data']['result']
        error_rate = result[0]['value'][1] if result else "0"
        return f"Current Error Rate: {error_rate}%"
    except Exception as e:
        return f"Error: {e}"

@tool
def investigate_db_internals():
    """Checks for leaked database connections if the error rate is high."""
    import requests
    url = "http://localhost:9090/api/v1/query"
    query = 'db_active_connections' # The custom gauge we made in app.py
    try:
        res = requests.get(url, params={'query': query}).json()
        result = res['data']['result']
        count = result[0]['value'][1] if result else "0"
        return f"Diagnostic: Found {count} leaked DB connections."
    except Exception as e:
        return f"Error checking DB: {e}"

@tool
def fix_db_leak():
    """Drains leaked database connections to stabilize the system."""
    import requests
    try:
        # Calling our new remedy endpoint
        resp = requests.post("http://localhost:8000/remedy/drain-connections")
        return f"Remediation Successful: {resp.json()}"
    except Exception as e:
        return f"Remediation Failed: {e}"

@tool
def postgres_inspector():
    """Logs into Postgres and retrieves raw process data from pg_stat_activity."""
    import psycopg2
    try:
        # Note: Use localhost:5432 if running script from Mac
        conn = psycopg2.connect("postgresql://sre_user:sre_password@localhost:5432/sre_db")
        cur = conn.cursor()
        
        # This query finds queries running longer than 5 seconds
        cur.execute("""
            SELECT pid, now() - query_start AS duration, query, state 
            FROM pg_stat_activity 
            WHERE state != 'idle' AND (now() - query_start) > interval '5 seconds';
        """)
        rows = cur.fetchall()
        cur.close()
        conn.close()
        
        if not rows:
            return "Postgres Check: No long-running queries found."
        
        report = "CRITICAL: Found long-running queries!\n"
        for row in rows:
            report += f"PID: {row[0]} | Duration: {row[1]} | Query: {row[2]}\n"
        return report
    except Exception as e:
        return f"DB Connection Failed: {e}"

@tool
def terminate_db_process(pid: int):
    """Terminates a specific backend process in Postgres by PID."""
    import psycopg2
    try:
        conn = psycopg2.connect("postgresql://sre_user:sre_password@localhost:5432/sre_db")
        conn.autocommit = True
        cur = conn.cursor()
        cur.execute(f"SELECT pg_terminate_backend({pid});")
        cur.close()
        conn.close()
        return f"Successfully killed PID {pid}. System should recover."
    except Exception as e:
        return f"Failed to kill PID {pid}: {e}"

@tool
def manage_container(action: str, container_name: str = "app2-web-1"):
    """
    Restarts or stops a container. 
    Use 'restart' if the app is unresponsive but the DB is healthy.
    """
    import docker
    client = docker.from_env()
    try:
        container = client.containers.get(container_name)
        if action == "restart":
            container.restart()
            return f"Container {container_name} restarted successfully."
        elif action == "stop":
            container.stop()
            return f"Container {container_name} stopped."
    except Exception as e:
        return f"Docker action failed: {e}"

# --- AGENT SETUP ---
#llm = ChatGoogleGenerativeAI(model="gemini-2.5-flash")  # or your preferred model
#llm = ChatGoogleGenerativeAI(model="gemma-3-4b-it")  # More deterministic for SRE tasks
llm = ChatGoogleGenerativeAI(model="gemini-3-flash")  # or your preferred model
tools = [get_system_metrics, investigate_db_internals, fix_db_leak, terminate_db_process, postgres_inspector, manage_container]
agent_executor = create_react_agent(llm, tools)

if __name__ == "__main__":
    print("🤖 AI SRE is analyzing the cluster...")
    # prompt = (
    #     "Check the system health. If errors are found, investigate the database. "
    #     "If there are leaked connections, apply the fix and report back."
    # )

    # prompt = (
    #     "Perform a full system audit. 1. Check the HTTP error rate. "
    #     "2. Regardless of the error rate, check the database internals for leaks. "
    #     "If leaks are found, fix them and report your findings."
    # )
    prompt = (
        "1. Check high-level metrics (Prometheus) to see if the system is stressed. "
        "2. If there are no obvious errors but latency is high, use the postgres_inspector. "
        "3. If you find a query running for more than 10 seconds, identify its PID. "
        "4. Terminate only the problematic PID to save the system. "
        "5. Confirm the system is clear afterward."
        "6. Also check for any leaked connections and fix them if found using the fix_db_leak tool. "
        "7. If the system is still unresponsive, consider restarting the container using manage_container."
        "8. If you cant do anything like check metrics etc because system is unresponsive, just restart the container and report that you had to do that. "
        "9. Provide a detailed report of your findings and actions taken."
    )
    
    response = agent_executor.invoke({"messages": [("user", prompt)]})
    for message in response["messages"]:
        message.pretty_print()
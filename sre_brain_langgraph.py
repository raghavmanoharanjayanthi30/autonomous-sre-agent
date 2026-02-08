import os
import re
import requests
import psycopg2
import docker
from typing import TypedDict, List, Optional, Annotated
from langgraph.graph import StateGraph, END
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool

# --- 1. CONFIGURATION & LLM ---
#os.environ["GOOGLE_API_KEY"] = "your-api-key-here"
llm = ChatGoogleGenerativeAI(model="gemini-1.5-flash", temperature=0)

# --- 2. THE TOOLS ---
# @tool
# def get_system_metrics():
#     """Checks high-level HTTP error rates from Prometheus."""
#     url = "http://localhost:9090/api/v1/query"
#     query = '(sum(rate(http_requests_total{status="500"}[5m])) / sum(rate(http_requests_total[5m]))) * 100'
#     try:
#         res = requests.get(url, params={'query': query}).json()
#         result = res['data']['result']
#         error_rate = result[0]['value'][1] if result else "0"
#         return f"Current Error Rate: {error_rate}%"
#     except Exception as e:
#         return f"Error: {e}"

@tool
def get_system_metrics():
    """Checks high-level HTTP error rates from Prometheus."""
    url = "http://localhost:9090/api/v1/query"
    query = '(sum(rate(http_requests_total{status="500"}[5m])) / sum(rate(http_requests_total[5m]))) * 100'
    try:
        # We add timeout=5 to ensure the agent doesn't hang if the app is deadlocked
        res = requests.get(url, params={'query': query}, timeout=5).json()
        result = res['data']['result']
        
        if not result:
            return "Current Error Rate: 0% (No data found) - System might be healthy or unresponsive."
            
        error_rate = result[0]['value'][1]
        return f"Current Error Rate: {error_rate}%"
    
    except requests.exceptions.Timeout:
        # This return string triggers the 'FREEZE' verdict in your analyst_node
        return "CRITICAL ERROR: System is unresponsive (TIMEOUT). Possible Deadlock."
    except Exception as e:
        return f"Error: {e}"

@tool
def investigate_db_internals():
    """Checks for leaked database connections via Prometheus custom gauge."""
    url = "http://localhost:9090/api/v1/query"
    query = 'db_active_connections'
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
    try:
        resp = requests.post("http://localhost:8000/remedy/drain-connections")
        return f"Remediation Successful: {resp.json()}"
    except Exception as e:
        return f"Remediation Failed: {e}"

@tool
def postgres_inspector():
    """Retrieves raw process data from pg_stat_activity for queries > 5s."""
    try:
        conn = psycopg2.connect("postgresql://sre_user:sre_password@localhost:5432/sre_db")
        cur = conn.cursor()
        cur.execute("""
            SELECT pid, now() - query_start AS duration, query, state 
            FROM pg_stat_activity 
            WHERE state != 'idle' AND (now() - query_start) > interval '5 seconds';
        """)
        rows = cur.fetchall()
        cur.close()
        conn.close()
        if not rows: return "Postgres Check: No long-running queries found."
        report = "CRITICAL: Found long-running queries!\n"
        for row in rows:
            report += f"PID: {row[0]} | Duration: {row[1]} | Query: {row[2]}\n"
        return report
    except Exception as e:
        return f"DB Connection Failed: {e}"

@tool
def terminate_db_process(pid: int):
    """Terminates a specific backend process in Postgres by PID."""
    try:
        conn = psycopg2.connect("postgresql://sre_user:sre_password@localhost:5432/sre_db")
        conn.autocommit = True
        cur = conn.cursor()
        cur.execute(f"SELECT pg_terminate_backend({pid});")
        cur.close()
        conn.close()
        return f"Successfully killed PID {pid}."
    except Exception as e:
        return f"Failed to kill PID {pid}: {e}"

@tool
def manage_container(action: str, container_name: str = "app2-web-1"):
    """Restarts or stops a container via Docker Socket."""
    client = docker.from_env()
    try:
        container = client.containers.get(container_name)
        if action == "restart":
            container.restart()
            return f"Container {container_name} restarted successfully."
        return f"Action {action} completed."
    except Exception as e:
        return f"Docker action failed: {e}"

# --- 3. MULTI-AGENT STATE DEFINITION ---

class AgentState(TypedDict):
    metrics: dict
    diagnosis: str
    actions_performed: List[str]
    retry_count: int
    is_resolved: bool
    history: List[str]

# --- 4. THE NODES (Agent Logic) ---
def analyst_node(state: AgentState):
    """Diagnoses if the system is Leaking, Clogged, or Frozen."""
    print("\n[Node: Analyst] Analyzing system health...")
    
    m = get_system_metrics.invoke({})
    db_i = investigate_db_internals.invoke({})
    pg_i = postgres_inspector.invoke({})
    
    # We explicitly tell the LLM how to handle the "Timeout" string
    prompt = f"""
    DATA:
    Metrics: {m}
    DB Internals: {db_i}
    PG Activity: {pg_i}

    TASK:
    - If Metrics say 'TIMEOUT' or 'unresponsive', VERDICT is 'FREEZE'.
    - If PG Activity shows long queries, VERDICT is 'CLOG'.
    - If DB Internals shows high active connections, VERDICT is 'LEAK'.

    FORMAT:
    VERDICT: <FREEZE/CLOG/LEAK>
    PID: <number if CLOG else None>
    """
    response = llm.invoke([HumanMessage(content=prompt)])
    
    return {
        "metrics": {"prometheus": m, "postgres": pg_i},
        "diagnosis": response.content,
        "history": state.get("history", []) + ["Analyst identified " + response.content]
    }

def executor_node(state: AgentState):
    """Triggers the specific tool, including manage_container for freezes."""
    print("[Node: Executor] Executing remediation...")
    diag = state["diagnosis"]
    results = []

    # 1. TRIGGER: MANAGE CONTAINER (The "Nuclear" Option for FREEZE)
    if "VERDICT: FREEZE" in diag:
        print("!!! Deadlock detected. Triggering Container Restart !!!")
        res = manage_container.invoke({"action": "restart", "container_name": "app2-web-1"})
        results.append(res)

    # 2. TRIGGER: TERMINATE PROCESS (The "Scalpel" for CLOG)
    elif "VERDICT: CLOG" in diag:
        pids = re.findall(r"PID: (\d+)", diag)
        for pid in pids:
            res = terminate_db_process.invoke({"pid": int(pid)})
            results.append(res)

    # 3. TRIGGER: FIX LEAK (The "Drain" for LEAK)
    elif "VERDICT: LEAK" in diag:
        res = fix_db_leak.invoke({})
        results.append(res)

    return {
        "actions_performed": state.get("actions_performed", []) + results,
        "history": state["history"] + [f"Executor result: {results}"]
    }

def verifier_node(state: AgentState):
    """Verifies if the system is back online."""
    print("[Node: Verifier] Checking recovery status...")
    m = get_system_metrics.invoke({})
    
    # If we get a valid % back (not a timeout), we are likely recovered
    resolved = "0%" in m or "0.0%" in m
    return {
        "is_resolved": resolved, 
        "retry_count": state.get("retry_count", 0) + 1
    }

# --- GRAPH BUILDER ---

workflow = StateGraph(AgentState)
workflow.add_node("analyst", analyst_node)
workflow.add_node("executor", executor_node)
workflow.add_node("verifier", verifier_node)

workflow.set_entry_point("analyst")
workflow.add_edge("analyst", "executor")
workflow.add_edge("executor", "verifier")

def router(state: AgentState):
    if state["is_resolved"] or state["retry_count"] >= 2: return END
    return "analyst"

workflow.add_conditional_edges("verifier", router)
sre_brain = workflow.compile()

# --- 6. EXECUTION & EVALUATION ---

if __name__ == "__main__":
    # 1. Run the Multi-Agent Flow
    initial_input = {
        "metrics": {}, "diagnosis": "", "actions_performed": [],
        "retry_count": 0, "is_resolved": False, "history": []
    }
    
    print("Starting SRE Multi-Agent Investigation...")
    final_output = sre_brain.invoke(initial_input)

    # 2. LLM-as-a-Judge Evaluation
    print("\n" + "="*50)
    print("AGENT EVALUATION (LLM-AS-A-JUDGE)")
    print("="*50)
    
    judge_llm = ChatGoogleGenerativeAI(model="gemini-1.5-pro")
    eval_prompt = f"""
    Evaluate this SRE Agent's performance based on the following State:
    DIAGNOSIS: {final_output['diagnosis']}
    ACTIONS: {final_output['actions_performed']}
    RESOLVED: {final_output['is_resolved']}

    Evaluate:
    1. Accuracy: Did the diagnosis match the Postgres metrics?
    2. Precision: Did it use the 'nuclear' restart tool only as a last resort?
    3. Hallucination: Did it invent PIDs?
    
    Provide a final Reliability Score (0-100).
    """
    evaluation = judge_llm.invoke(eval_prompt)
    print(evaluation.content)
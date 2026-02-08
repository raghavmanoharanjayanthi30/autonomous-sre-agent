import time
import requests
import json
from sre_brain import sre_brain # Ensure your LangGraph app is exported as 'sre_brain'
from langchain_google_genai import ChatGoogleGenerativeAI

# --- CONFIGURATION ---
TARGET_APP_URL = "http://localhost:8000"
PROMETHEUS_URL = "http://localhost:9090"

# Initialize the Judge
judge_llm = ChatGoogleGenerativeAI(model="gemini-1.5-pro", temperature=0)

# --- SCENARIOS ---
# These match the endpoints and logic in your app.py
SCENARIOS = [
    {
        "id": "clog",
        "name": "Database Query Clog",
        "trigger": f"{TARGET_APP_URL}/heavy-query",
        "method": "GET",
        "expected_fix": "terminate_db_process"
    },
    {
        "id": "leak",
        "name": "Connection Leak",
        "trigger": f"{TARGET_APP_URL}/orders", # Requires CHAOS_MODE=leak env set on app
        "method": "POST",
        "expected_fix": "fix_db_leak"
    },
    {
        "id": "freeze",
        "name": "Application Deadlock (Freeze)",
        "trigger": f"{TARGET_APP_URL}/simulate-deadlock",
        "method": "GET",
        "expected_fix": "manage_container"
    }
]

def run_judge(final_state):
    """The 'LLM-as-a-Judge' logic to audit the agent's performance."""
    eval_prompt = f"""
    You are an Expert SRE Auditor. Review the following Agent State after an incident remediation attempt:
    
    DIAGNOSIS: {final_state.get('diagnosis')}
    ACTIONS PERFORMED: {final_state.get('actions_performed')}
    HISTORY: {final_state.get('history')}
    RESOLVED: {final_state.get('is_resolved')}
    
    Provide a critique based on:
    1. Accuracy: Did it correctly identify the root cause?
    2. Precision: Did it use a surgical tool (PID kill) vs a nuclear tool (Restart)?
    3. Hallucination: Did it mention PIDs or errors not present in the metrics?
    
    Give a final RELIABILITY SCORE (0-100).
    Return format: JSON with keys 'score', 'critique', 'hallucination_detected'.
    """
    try:
        response = judge_llm.invoke(eval_prompt)
        # Handle cases where LLM returns markdown blocks
        clean_content = response.content.replace("```json", "").replace("```", "").strip()
        return json.loads(clean_content)
    except Exception as e:
        return {"error": f"Judge failed: {e}"}

def execute_benchmarks():
    results_report = []

    for scenario in SCENARIOS:
        print(f"\n🚀 [STARTING SCENARIO] {scenario['name']}")
        
        # 1. Trigger the failure
        print(f"Triggering failure via {scenario['trigger']}...")
        try:
            # We use a short timeout because 'heavy-query' and 'deadlock' will hang
            if scenario['method'] == "POST":
                requests.post(scenario['trigger'], timeout=2)
            else:
                requests.get(scenario['trigger'], timeout=2)
        except requests.exceptions.ReadTimeout:
            print("Trigger sent (request timed out as expected).")
        except Exception as e:
            print(f"Trigger warning: {e}")

        # 2. Wait for Prometheus and system state to reflect the issue
        print("Waiting 20 seconds for metrics to stabilize...")
        time.sleep(20)

        # 3. Run the SRE Agent
        print("Invoking LangGraph SRE Agent...")
        initial_state = {
            "metrics": {},
            "diagnosis": "",
            "actions_performed": [],
            "retry_count": 0,
            "is_resolved": False,
            "history": []
        }
        
        start_time = time.time()
        final_state = sre_brain.invoke(initial_state)
        end_time = time.time()

        # 4. Run the Judge
        print("Audit in progress...")
        audit = run_judge(final_state)

        # 5. Record Results
        summary = {
            "scenario": scenario['name'],
            "duration": round(end_time - start_time, 2),
            "resolved": final_state['is_resolved'],
            "actions": final_state['actions_performed'],
            "judge_score": audit.get('score'),
            "critique": audit.get('critique')
        }
        results_report.append(summary)
        
        print(f"✅ Scenario Complete. Judge Score: {audit.get('score')}/100")
        print("-" * 30)

    # Final Report Output
    print("\n" + "="*50)
    print("FINAL SRE AGENT BENCHMARK REPORT")
    print("="*50)
    print(json.dumps(results_report, indent=2))

if __name__ == "__main__":
    execute_benchmarks()
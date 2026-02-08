# Autonomous SRE Agent: Multi-Agent Remediation System

An intelligent Site Reliability Engineering (SRE) agent built with **LangGraph** and **Gemini 1.5 Flash**. The system autonomously diagnoses and repairs common infrastructure failures using a structured multi-agent state machine.

## 🏗️ Architecture: The "State Machine" Approach
Unlike standard ReAct agents, this system uses a **StateGraph** to enforce deterministic logic and safety:

1.  **Analyst Node**: Gathers evidence from Prometheus and Postgres. It identifies the failure mode (Leak, Clog, or Freeze).
2.  **Executor Node**: Maps the Analyst's verdict to specific Python-native tools (PID termination, Connection draining, or Container restart).
3.  **Verifier Node**: Validates system recovery. If the fix fails, the state loops back for a re-diagnosis with an incremented `retry_count`.
4.  **LLM-as-a-Judge**: A separate "Auditor" LLM evaluates the entire `AgentState` for precision, hallucination, and surgical accuracy.

## 🧪 Failure Scenarios Handled
| Scenario | Detection Signal | Remediation |
| :--- | :--- | :--- |
| **SQL Clog** | `pg_stat_activity` analysis | Surgical PID Termination |
| **Connection Leak** | Prometheus Gauge Spike | Automated Connection Draining |
| **Deadlock/Freeze** | Request Timeout Logic | Docker Container Restart |

## 🛠️ Tech Stack
- **Orchestration**: LangGraph (StateGraph)
- **Brain**: Google Gemini 1.5 Flash & Pro
- **Observability**: Prometheus & LangSmith
- **Infrastructure**: Docker, FastAPI, PostgreSQL

## Getting Started

1. **Clone & Install**:
   ```bash
   pip install -r requirements.txt

2. **Setup Environment in terminal**:
export GOOGLE_API_KEY='your_key'

3. **Run the Lab: Ensure your Docker containers (Prometheus, Postgres, App) are running, then:**
python sre_brain_langgraph.py
# Vani: C4 architecture

Paste either block into https://mermaid.live, or view this file on GitHub (it renders Mermaid).

## Level 1: System context

```mermaid
C4Context
  title Vani: system context
  Person(user, "User", "Speaks to Vani in English or Hindi")
  System(vani, "Vani", "Voice assistant that runs the Windows PC")
  System_Ext(win, "Windows PC", "Apps, Chrome, terminal, sound, tray, camera")
  System_Ext(gemini, "Google Gemini Live", "Real-time voice conversation")
  System_Ext(openai, "OpenAI GPT-6.3 Astra", "Decides every action, reads pictures")
  System_Ext(pinecone, "Pinecone", "Search past steps and jobs by meaning")
  System_Ext(firebase, "Firebase", "Google sign-in, Firestore personal memory")
  System_Ext(langfuse, "Langfuse", "Traces, cost, evaluation")

  Rel(user, vani, "Talks to", "microphone / speaker")
  Rel(vani, win, "Reads and controls", "UI Automation, extension, PowerShell")
  Rel(vani, gemini, "Streams voice", "WebSocket")
  Rel(vani, openai, "Asks for the next action", "Responses API")
  Rel(vani, pinecone, "Stores and searches memory", "HTTPS")
  Rel(vani, firebase, "Signs in, syncs memory", "REST")
  Rel(vani, langfuse, "Sends traces and costs", "OTLP / HTTPS")
```

## Level 2: Containers

```mermaid
C4Container
  title Vani: containers
  Person(user, "User", "Speaks to Vani")

  System_Boundary(pc, "Vani on the Windows PC (Python 3.12, installed by VaniSetup.exe)") {
    Container(sup, "Supervisor", "pythonw -m vani --supervise", "Keeps one copy running, restarts in 3 s")
    Container(tray, "Tray app + wake word", "PySide6, faster-whisper (CUDA)", "Listens for 'Vani' on the PC, free")
    Container(talk, "Conversation", "conversation.py", "One Gemini Live session; tools start, update and stop jobs")
    Container(guard, "Dispatcher + guardrail", "app.py", "Job only for words really heard; one thread per job")
    Container(harness, "Job harness", "LangGraph: harness.py", "recall, budget, act, verify, remember")
    Container(agent, "Agent loop", "agent.py", "Read state, one action, check, repeat")
    Container(cost, "Cost guard", "usage.py", "$3 a day, $1 an hour, prices every call")
    ContainerDb(local, "Local cache", "JSON in %LOCALAPPDATA%\\Vani", "App memory, page programs, cost.csv, diary")
    Container(hands, "Hands", "desktop.py, everyday_chrome.py, system.py, eyes.py", "UI Automation, Chrome bridge, terminal, Windows, camera")
  }

  System_Ext(win, "Windows apps", "VS Code, Claude, Notepad, Filmora, Chrome, Settings ...")
  System_Ext(gemini, "Gemini Live", "Voice")
  System_Ext(openai, "GPT-6.3 Astra", "Decisions and pictures")
  SystemDb_Ext(pinecone, "Pinecone", "vani-memory: per-app steps, past jobs")
  SystemDb_Ext(firestore, "Firestore", "users/{uid}: app_memory, jobs, activity")
  System_Ext(langfuse, "Langfuse", "Traces")

  Rel(user, tray, "Says 'Vani'")
  Rel(tray, talk, "Opens")
  Rel(talk, gemini, "Audio both ways", "WebSocket")
  Rel(talk, guard, "start_task")
  Rel(guard, harness, "Runs job")
  Rel(harness, cost, "Checks budget")
  Rel(harness, local, "Recall first")
  Rel(harness, pinecone, "Recall similar jobs, remember")
  Rel(harness, firestore, "Remember job")
  Rel(harness, agent, "Act")
  Rel(agent, openai, "Next action", "Responses API, prompt cache")
  Rel(agent, hands, "Do action")
  Rel(hands, win, "Read tree, act", "UI Automation")
  Rel(harness, langfuse, "Trace per job")
  Rel(sup, tray, "Restarts")
```

# Vani: C4 architecture

Paste either block into https://mermaid.live, or view this file on GitHub (it renders Mermaid).
Drawn as Mermaid flowcharts in C4 style: rounded = people, double border = the system,
cylinders = data stores, slanted = what goes in and comes out, dashed box = what runs on the PC.

Colours: **navy** = people, **blue** = Vani and its steps, **red** = AI and guards,
**yellow** = data and memory, **grey** = outside services and Windows.

## Level 1: System context

```mermaid
flowchart TD
  user(["User<br/>speaks English or Hindi"])
  apps["Windows apps<br/>VS Code · Claude · Chrome ·<br/>Filmora · terminal · Settings"]

  vani[["Vani<br/>voice assistant that<br/>runs your Windows PC"]]

  gemini["Google Gemini Live<br/>real-time voice"]
  astra["OpenAI GPT-6.3 Astra<br/>decides every action"]
  pinecone[("Pinecone<br/>memory search<br/>by meaning")]
  firebase[("Firebase<br/>Google sign-in +<br/>Firestore memory")]
  langfuse["Langfuse<br/>traces + cost"]

  user -->|talks to| vani
  apps <-->|reads & controls| vani
  vani -->|voice| gemini
  vani -->|next action| astra
  vani -->|remembers + searches| pinecone
  vani -->|signs in + syncs| firebase
  vani -->|traces| langfuse

  classDef person fill:#14213D,stroke:#14213D,color:#FFFFFF
  classDef core fill:#1D4ED8,stroke:#14213D,stroke-width:3px,color:#FFFFFF
  classDef ai fill:#E63946,stroke:#9B1C24,color:#FFFFFF
  classDef data fill:#FFC93C,stroke:#B8860B,color:#14213D
  classDef ext fill:#EEF0F4,stroke:#6B7280,color:#14213D
  class user person
  class vani core
  class astra,langfuse ai
  class pinecone,firebase data
  class gemini,apps ext
```

## Level 2: Containers (one request, start to finish)

```mermaid
flowchart TD
  said[/"You: 'Vani, open PLAN.md in VS Code'"/]

  subgraph PC["Vani on your Windows PC · Python 3.12 · VaniSetup.exe"]
    ears["Wake word<br/>faster-whisper, on the PC, free"]
    talk["Conversation<br/>Gemini Live session"]
    guard["Dispatcher + guardrail<br/>only words really heard"]
    subgraph JOB["Job harness · LangGraph"]
      recall["recall<br/>cache first"]
      budget["budget<br/>$3 a day · $1 an hour"]
      act["act<br/>agent loop: read, act, check"]
      verify["verify<br/>honest outcome"]
      remember["remember<br/>save what worked"]
    end
    cache[("Local cache<br/>JSON, read first")]
    hands["Hands<br/>UI Automation ·<br/>Chrome bridge · terminal"]
  end

  gemini["Gemini Live<br/>voice"]
  astra["GPT-6.3 Astra<br/>next action"]
  apps["Windows apps"]
  pinecone[("Pinecone<br/>steps + jobs")]
  firestore[("Firestore<br/>users/uid")]
  langfuse["Langfuse<br/>traces + cost"]
  answer[/"Spoken answer: 'PLAN.md is open'"/]

  said --> ears
  ears -->|opens| talk
  talk <-->|audio| gemini
  talk -->|start_task| guard
  guard --> recall
  recall --> budget --> act --> verify --> remember
  recall <--> cache
  recall -.->|no local match| pinecone
  act -->|state| astra
  act --> hands
  hands -->|read tree, act| apps
  remember --> cache
  remember --> firestore
  remember --> pinecone
  JOB -.->|trace per job| langfuse
  remember --> answer

  classDef person fill:#14213D,stroke:#14213D,color:#FFFFFF
  classDef core fill:#1D4ED8,stroke:#14213D,color:#FFFFFF
  classDef step fill:#DBEAFE,stroke:#1D4ED8,stroke-width:2px,color:#14213D
  classDef ai fill:#E63946,stroke:#9B1C24,color:#FFFFFF
  classDef data fill:#FFC93C,stroke:#B8860B,color:#14213D
  classDef ext fill:#EEF0F4,stroke:#6B7280,color:#14213D
  classDef io fill:#FFFFFF,stroke:#1D4ED8,stroke-width:2px,color:#14213D
  class said,answer io
  class ears,talk,hands core
  class guard,budget,astra,langfuse ai
  class recall,act,verify,remember step
  class cache,pinecone,firestore data
  class gemini,apps ext
  style PC fill:#F3F6FD,stroke:#1D4ED8,stroke-width:2px,stroke-dasharray:6 4,color:#1D4ED8
  style JOB fill:#FFF8E1,stroke:#E0A800,stroke-width:2px,color:#14213D
```

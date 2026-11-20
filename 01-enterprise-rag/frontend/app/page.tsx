import Chat from "@/components/Chat";

export default function Page() {
  return (
    <div className="app">
      <header className="header">
        <div className="brand">
          <div className="logo">R</div>
          <div>
            <h1>Enterprise RAG — ICICI Policy Assistant</h1>
            <p>Cited answers · department-scoped retrieval · hybrid search + reranking</p>
          </div>
        </div>
        <span className="badge">AgentCore · Bedrock KB</span>
      </header>
      <Chat />
    </div>
  );
}

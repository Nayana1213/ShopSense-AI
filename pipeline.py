import os
import time
import json
from triage import triage_ticket
from rag import PurePythonRAGStore, generate_grounded_response
from agent import run_agent_layer

def run_pipeline(
    ticket_text: str, 
    use_llm: bool = False, 
    db_path: str = "data/orders.json", 
    kb_path: str = "data/knowledge_base.json"
) -> dict:
    """
    Fully integrated ShopSense AI Customer Support Intelligence Pipeline.
    Chains Ticket Triage -> RAG Knowledge Retrieval -> Agentic Decision & Actions.
    
    Returns a structured dictionary representing the step-by-step trace of the execution.
    """
    start_time = time.time()
    
    # Absolute paths
    db_path = os.path.abspath(db_path)
    kb_path = os.path.abspath(kb_path)
    
    # -------------------------------------------------------------
    # Phase 1: Ticket Triage & Classification
    # -------------------------------------------------------------
    triage_start = time.time()
    triage_results = triage_ticket(ticket_text, use_llm=use_llm)
    triage_duration = time.time() - triage_start
    
    # -------------------------------------------------------------
    # Phase 2: RAG-Powered Knowledge Retrieval
    # -------------------------------------------------------------
    rag_start = time.time()
    # Instantiate or load KB Store
    rag_store = PurePythonRAGStore(kb_path)
    
    # Query formulated from the customer's query.
    # In some advanced pipelines, we could re-write the query, but searching with the raw text
    # or the classified intent works incredibly well.
    search_query = f"{triage_results['intent']} {ticket_text}"
    retrieved_articles = rag_store.search(search_query, top_k=2)
    
    # Generate grounded response grounded in the articles
    kb_draft, kb_citation = generate_grounded_response(
        query=ticket_text,
        retrieved_articles=retrieved_articles,
        use_llm=use_llm,
        sentiment=triage_results["sentiment"]
    )
    rag_duration = time.time() - rag_start
    
    # -------------------------------------------------------------
    # Phase 3: Agentic Decision & Action Layer
    # -------------------------------------------------------------
    agent_start = time.time()
    agent_results = run_agent_layer(
        db_path=db_path,
        triage_results=triage_results,
        kb_citation=kb_citation,
        kb_draft=kb_draft,
        use_llm=use_llm
    )
    agent_duration = time.time() - agent_start
    
    # -------------------------------------------------------------
    # Final Synthesis & Metadata compilation
    # -------------------------------------------------------------
    total_duration = time.time() - start_time
    
    return {
        "input_ticket": ticket_text,
        "use_llm": use_llm,
        "metadata": {
            "total_duration_sec": round(total_duration, 4),
            "phase_durations": {
                "triage_sec": round(triage_duration, 4),
                "rag_sec": round(rag_duration, 4),
                "agent_sec": round(agent_duration, 4)
            },
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
        },
        "phase1_triage": triage_results,
        "phase2_rag": {
            "search_query": search_query,
            "retrieved_articles": retrieved_articles,
            "kb_citation": kb_citation,
            "kb_draft": kb_draft
        },
        "phase3_agent": agent_results
    }


if __name__ == "__main__":
    test_ticket = "Hello! My order #1003 is still processing, but I've changed my mind and need to cancel it. Can I get a full refund? Thanks, Alice."
    print("Executing End-to-End ShopSense AI Pipeline:")
    pipeline_trace = run_pipeline(test_ticket, use_llm=False)
    print(json.dumps(pipeline_trace, indent=2))

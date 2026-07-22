import json
import os
import math
import re
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Setup API clients if keys are present
openai_client = None
if os.getenv("OPENAI_API_KEY"):
    from openai import OpenAI
    openai_client = OpenAI()

gemini_configured = False
if os.getenv("GEMINI_API_KEY"):
    import google.generativeai as genai
    genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
    gemini_configured = True


class PurePythonRAGStore:
    """
    A pure-Python TF-IDF based vector store for indexing and retrieving Knowledge Base documents.
    Zero-dependencies, robust, and lightning fast.
    """
    def __init__(self, kb_path: str):
        self.kb_path = kb_path
        self.documents = []
        self.vocab = set()
        self.doc_vectors = []
        self.idf = {}
        self.load_and_index()

    def _tokenize(self, text: str) -> list[str]:
        # Convert to lowercase and find all word tokens
        return re.findall(r"\b\w{3,}\b", text.lower())

    def load_and_index(self):
        """Loads and indexes the documents from knowledge_base.json using TF-IDF."""
        if not os.path.exists(self.kb_path):
            raise FileNotFoundError(f"Knowledge base file not found at {self.kb_path}")
            
        with open(self.kb_path, "r", encoding="utf-8") as f:
            self.documents = json.load(f)

        # 1. Tokenize all docs and gather vocabulary
        tokenized_docs = []
        for doc in self.documents:
            # Index on title, category, and content
            full_text = f"{doc['title']} {doc['category']} {doc['content']}"
            tokens = self._tokenize(full_text)
            tokenized_docs.append(tokens)
            self.vocab.update(tokens)

        # 2. Compute IDF
        num_docs = len(self.documents)
        doc_frequencies = {word: 0 for word in self.vocab}
        for tokens in tokenized_docs:
            unique_tokens = set(tokens)
            for token in unique_tokens:
                if token in doc_frequencies:
                    doc_frequencies[token] += 1

        for word, df in doc_frequencies.items():
            # Standard IDF with smoothing
            self.idf[word] = math.log((num_docs + 1) / (df + 1)) + 1.0

        # 3. Create document TF-IDF vectors
        self.doc_vectors = []
        for tokens in tokenized_docs:
            vector = {}
            doc_len = len(tokens)
            if doc_len > 0:
                for word in tokens:
                    vector[word] = vector.get(word, 0) + 1
                # Normalize TF and apply IDF
                for word in vector:
                    vector[word] = (vector[word] / doc_len) * self.idf[word]
            self.doc_vectors.append(vector)

    def search(self, query: str, top_k: int = 2) -> list[dict]:
        """
        Search for top_k most similar documents using Cosine Similarity.
        """
        query_tokens = self._tokenize(query)
        if not query_tokens:
            # If query is empty or too short, return the first top_k documents
            return self.documents[:top_k]

        # Compute query vector
        query_vector = {}
        for word in query_tokens:
            if word in self.vocab:
                query_vector[word] = query_vector.get(word, 0) + 1
        
        query_len = len(query_tokens)
        for word in query_vector:
            query_vector[word] = (query_vector[word] / query_len) * self.idf[word]

        # Compute cosine similarity
        results = []
        query_norm = math.sqrt(sum(v ** 2 for v in query_vector.values()))
        
        if query_norm == 0:
            return self.documents[:top_k]

        for idx, doc_vector in enumerate(self.doc_vectors):
            dot_product = 0.0
            doc_norm = math.sqrt(sum(v ** 2 for v in doc_vector.values()))
            
            for word, val in query_vector.items():
                if word in doc_vector:
                    dot_product += val * doc_vector[word]
                    
            if doc_norm > 0:
                similarity = dot_product / (query_norm * doc_norm)
            else:
                similarity = 0.0
                
            results.append((similarity, self.documents[idx]))

        # Sort by similarity descending
        results.sort(key=lambda x: x[0], reverse=True)
        return [doc for sim, doc in results[:top_k]]


def generate_grounded_response_heuristics(query: str, retrieved_articles: list[dict], sentiment: str = "neutral") -> tuple[str, str]:
    """
    Synthesize a highly professional customer support answer grounded in retrieved articles.
    Generates proper citations and responds empathetically to the customer's sentiment.
    """
    if not retrieved_articles:
        return "I'm sorry, I couldn't find a specific policy in our system regarding your inquiry. Let me look into this further.", ""

    primary_article = retrieved_articles[0]
    citation = f"[{primary_article['id']}: {primary_article['title']}]"

    # Tone/Empathy selection
    if sentiment == "frustrated":
        opening = "I completely understand your frustration, and I am very sorry for any inconvenience caused. Let me help you resolve this right away."
    elif sentiment == "negative":
        opening = "I'm really sorry to hear that you're having trouble. I'd be glad to help resolve this for you."
    elif sentiment == "positive":
        opening = "Thank you so much for your kind message! We love hearing from our customers. I'm happy to help you with your question."
    else:
        opening = "Thank you for reaching out to us. I'd be happy to assist you with your inquiry."

    # Grounded synthesis based on primary article matching
    kb_id = primary_article["id"]
    content = primary_article["content"]
    
    body = f"\n\nRegarding your inquiry, here is our official policy {citation}: {content}\n\n"

    closing = "Please let me know if there's anything else I can do to make this right!"
    
    return opening + body + closing, citation


def generate_grounded_response_llm(query: str, retrieved_articles: list[dict], sentiment: str = "neutral") -> tuple[str, str]:
    """
    Generate a grounded response using an LLM (OpenAI/Gemini).
    """
    context = ""
    for idx, doc in enumerate(retrieved_articles):
        context += f"Source [{doc['id']}]: Title: {doc['title']}\nContent: {doc['content']}\n\n"

    prompt = f"""
    You are an AI customer support specialist for ShopSense AI.
    Your task is to draft a polite, professional, and accurate email response to the customer's query.
    Your response must be STRICTLY grounded in the provided Source Documents and match the customer's sentiment.
    
    CUSTOMER QUERY:
    \"{query}\"
    
    CUSTOMER SENTIMENT: {sentiment}
    
    SOURCE DOCUMENTS:
    {context}
    
    CONSTRAINTS:
    1. Ground all claims in the Source Documents.
    2. Explicitly cite the sources used in your text using square brackets, e.g., [KB-101].
    3. Match the tone to the customer's sentiment (be highly empathetic and apologetic if frustrated/negative).
    4. Keep the draft concise, under 150 words.
    5. Do not include placeholders or fake facts.
    """

    # Try OpenAI
    if openai_client:
        try:
            response = openai_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": "You are a professional customer support representative who writes grounded replies with proper source citations."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.3
            )
            draft = response.choices[0].message.content.strip()
            # Try to extract the first citation
            citation_match = re.search(r"\[(KB-\d+)\]", draft)
            citation = citation_match.group(0) if citation_match else f"[{retrieved_articles[0]['id']}]"
            return draft, citation
        except Exception as e:
            print(f"[Warning] OpenAI grounded response failed: {e}. Falling back to Gemini or Heuristics.")

    # Try Gemini
    if gemini_configured:
        try:
            model = genai.GenerativeModel("gemini-1.5-flash")
            response = model.generate_content(prompt)
            draft = response.text.strip()
            citation_match = re.search(r"\[(KB-\d+)\]", draft)
            citation = citation_match.group(0) if citation_match else f"[{retrieved_articles[0]['id']}]"
            return draft, citation
        except Exception as e:
            print(f"[Warning] Gemini grounded response failed: {e}. Falling back to Heuristics.")

    # Heuristic fallback
    return generate_grounded_response_heuristics(query, retrieved_articles, sentiment)


def generate_grounded_response(query: str, retrieved_articles: list[dict], use_llm: bool = False, sentiment: str = "neutral") -> tuple[str, str]:
    """
    Main entry point for grounded response generation.
    """
    if use_llm:
        return generate_grounded_response_llm(query, retrieved_articles, sentiment)
    else:
        return generate_grounded_response_heuristics(query, retrieved_articles, sentiment)


# Quick verification
if __name__ == "__main__":
    rag = PurePythonRAGStore(os.path.join("data", "knowledge_base.json"))
    query = "What is your refund policy? How many days?"
    results = rag.search(query, top_k=2)
    print("Search Results for query:", query)
    print(json.dumps(results, indent=2))
    
    print("\nDraft Response:")
    draft, citation = generate_grounded_response(query, results, use_llm=False, sentiment="frustrated")
    print(draft)
    print("Citation:", citation)

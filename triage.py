import re
import json
import os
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


def triage_ticket_heuristics(ticket_text: str) -> dict:
    """
    Classify tickets using rule-based heuristics and regular expressions.
    This acts as a robust, free, offline fallback and baseline.
    """
    text_lower = ticket_text.lower()
    
    # 1. Intent Classification
    intent = "other"
    if any(k in text_lower for k in ["shattered", "damaged", "broken", "cracked", "defective", "torn", "scratched", "faulty", "ruined"]):
        intent = "damaged_item"
    elif any(k in text_lower for k in ["cancel", "stop order", "don't want", "changed my mind", "abort"]):
        intent = "cancel_order"
    elif any(k in text_lower for k in ["refund", "money back", "returned", "credit back", "reimburse", "reimbursement"]):
        intent = "refund"
    elif any(k in text_lower for k in ["tracking", "track", "where is", "shipped", "transit", "delivery status", "carrier", "delivered"]):
        intent = "shipping_status"
    elif any(k in text_lower for k in ["how to", "warranty", "manual", "specifications", "features", "compatible", "compatibility"]):
        intent = "product_question"

    # 2. Sentiment Classification
    sentiment = "neutral"
    if any(k in text_lower for k in ["frustrated", "disappointed", "unacceptable", "terrible", "waste", "angry", "furious", "horrible"]):
        sentiment = "frustrated"
    elif any(k in text_lower for k in ["broken", "wrong", "bad", "slow", "delay", "damaged", "hate", "unhappy"]):
        sentiment = "negative"
    elif any(k in text_lower for k in ["thanks", "great", "love", "good", "perfect", "awesome"]):
        sentiment = "positive"

    # 3. Urgency Classification
    urgency = "low"
    if intent in ["damaged_item"] or any(k in text_lower for k in ["urgent", "emergency", "asap", "ruined", "shattered"]):
        urgency = "critical"
    elif sentiment in ["frustrated"] or intent in ["cancel_order", "refund"]:
        urgency = "high"
    elif any(k in text_lower for k in ["tracking", "track", "delivery", "status"]):
        urgency = "medium"

    # 4. Entity Extraction
    # Order ID regex (typically 4 digits like 1001-1006)
    order_id_match = re.search(r"\b(1\d{3})\b", ticket_text) or re.search(r"order\s*#?\s*(\d+)", text_lower)
    order_id = order_id_match.group(1) if order_id_match else None
    
    # Tracking number regex
    tracking_match = re.search(r"\b(TRK\d+)\b", ticket_text) or re.search(r"tracking\s*#?\s*([a-zA-Z0-9]+)", text_lower)
    tracking_number = tracking_match.group(1).upper() if tracking_match else None

    # Email regex
    email_match = re.search(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", ticket_text)
    email = email_match.group(0) if email_match else None

    # Product extraction
    products = {
        "yoga mat": "Eco-Friendly Yoga Mat",
        "earbud": "Premium Wireless Earbuds",
        "chair": "Ergonomic Office Chair",
        "bottle": "Stainless Steel Water Bottle",
        "backpack": "Leather Travel Backpack",
        "toothbrush": "Sonic Electric Toothbrush"
    }
    extracted_product = None
    for key, val in products.items():
        if key in text_lower:
            extracted_product = val
            break

    return {
        "intent": intent,
        "urgency": urgency,
        "sentiment": sentiment,
        "entities": {
            "order_id": order_id,
            "tracking_number": tracking_number,
            "email": email,
            "product_name": extracted_product
        },
        "method": "heuristic_fallback"
    }


def triage_ticket_llm(ticket_text: str) -> dict:
    """
    Classify tickets using an LLM (OpenAI or Gemini) for advanced semantic parsing.
    Falls back to heuristics if API is unavailable or errors out.
    """
    prompt = f"""
    You are an expert customer support triager for ShopSense AI, a D2C e-commerce platform.
    Analyze the customer support ticket text below and return a valid JSON object.
    
    TICKET TEXT:
    \"\"\"{ticket_text}\"\"\"
    
    Your JSON response MUST contain exactly these keys:
    1. "intent": One of ["refund", "shipping_status", "product_question", "cancel_order", "damaged_item", "other"]
    2. "urgency": One of ["low", "medium", "high", "critical"]
    3. "sentiment": One of ["positive", "neutral", "negative", "frustrated"]
    4. "entities": A nested object containing:
       - "order_id": String (e.g. "1002") or null
       - "tracking_number": String (e.g. "TRK123456789") or null
       - "email": String or null
       - "product_name": String or null
    
    Ensure your response is valid JSON and contains ONLY the JSON. Do not include markdown code block formatting or any explanation.
    """
    
    # Try OpenAI
    if openai_client:
        try:
            response = openai_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": "You are a professional, accurate D2C customer support classifier that outputs raw JSON only."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.0,
                response_format={"type": "json_object"}
            )
            result = json.loads(response.choices[0].message.content.strip())
            result["method"] = "openai_gpt4o"
            return result
        except Exception as e:
            print(f"[Warning] OpenAI triage failed: {e}. Falling back to Gemini or Heuristics.")

    # Try Gemini
    if gemini_configured:
        try:
            model = genai.GenerativeModel("gemini-1.5-flash")
            response = model.generate_content(prompt)
            raw_text = response.text.strip()
            # Clean possible markdown block formatting
            if raw_text.startswith("```json"):
                raw_text = raw_text[7:]
            if raw_text.endswith("```"):
                raw_text = raw_text[:-3]
            result = json.loads(raw_text.strip())
            result["method"] = "gemini_flash"
            return result
        except Exception as e:
            print(f"[Warning] Gemini triage failed: {e}. Falling back to Heuristics.")

    # Fallback
    return triage_ticket_heuristics(ticket_text)


def triage_ticket(ticket_text: str, use_llm: bool = False) -> dict:
    """
    Main entry point for ticket triage.
    """
    if use_llm:
        return triage_ticket_llm(ticket_text)
    else:
        return triage_ticket_heuristics(ticket_text)


# Quick verification
if __name__ == "__main__":
    test_ticket = "Hello, my order #1002 arrived shattered! I'm so frustrated. Please refund me. My email is john.smith@example.com."
    print("Test Heuristic Triage Output:")
    print(json.dumps(triage_ticket(test_ticket, use_llm=False), indent=2))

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


def load_orders(db_path: str) -> list[dict]:
    """Loads current mock orders from orders.json."""
    if not os.path.exists(db_path):
        return []
    with open(db_path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_orders(db_path: str, orders: list[dict]):
    """Saves updated mock orders to orders.json."""
    with open(db_path, "w", encoding="utf-8") as f:
        json.dump(orders, f, indent=2)


def get_order_by_id_or_email(db_path: str, order_id: str = None, email: str = None) -> dict | None:
    """Helper to look up an order by ID or Email."""
    orders = load_orders(db_path)
    for order in orders:
        if order_id and str(order["order_id"]) == str(order_id):
            return order
        if email and order["customer_email"].lower() == email.lower():
            return order
    return None


def update_order_status(db_path: str, order_id: str, updates: dict) -> bool:
    """Helper to update details of a specific order in the mock database."""
    orders = load_orders(db_path)
    updated = False
    for order in orders:
        if str(order["order_id"]) == str(order_id):
            for key, val in updates.items():
                order[key] = val
            updated = True
            break
    if updated:
        save_orders(db_path, orders)
    return updated


def process_agent_decision_heuristics(
    db_path: str, 
    triage_results: dict, 
    kb_citation: str, 
    kb_draft: str
) -> dict:
    """
    Agentic decision and action layer using deterministic rules.
    Acts as the robust, highly detailed, and offline fallback.
    """
    intent = triage_results["intent"]
    sentiment = triage_results["sentiment"]
    urgency = triage_results["urgency"]
    entities = triage_results.get("entities", {})
    order_id = entities.get("order_id")
    email = entities.get("email")

    # 1. Order Lookup
    matched_order = get_order_by_id_or_email(db_path, order_id, email)
    lookup_success = matched_order is not None

    decision = "escalate_to_human"
    action_taken = "No action taken. Escalated to support team."
    final_reply = kb_draft

    # If no order matches but customer has order ID, or no ID was provided
    if not lookup_success:
        decision = "escalate_to_human"
        action_taken = "Unable to locate order in database. Escalated to support team."
        final_reply = (
            f"Dear Customer,\n\n"
            f"Thank you for contacting ShopSense AI support. I've analyzed your request regarding "
            f"your inquiries, but I was unable to locate your order in our database. "
            f"Could you please verify and provide your Order ID or the email address associated with your purchase?\n\n"
            f"In the meantime, I've escalated your ticket to our senior customer support team "
            f"who will follow up within 24 hours.\n\n"
            f"Best regards,\nShopSense AI Agent"
        )
        return {
            "lookup_success": False,
            "matched_order": None,
            "decision": decision,
            "action_taken": action_taken,
            "final_reply": final_reply,
            "method": "heuristic_rules"
        }

    # Order details
    o_id = matched_order["order_id"]
    customer_name = matched_order["customer_name"]
    shipping_status = matched_order["shipping_status"]
    payment_status = matched_order["payment_status"]
    product_name = matched_order["product_name"]

    # 2. Intent-Based Decision Logic
    if intent == "cancel_order":
        if shipping_status == "processing":
            # Eligible for cancellation
            update_order_status(db_path, o_id, {"shipping_status": "canceled", "payment_status": "refunded"})
            decision = "resolve_and_cancel"
            action_taken = f"Successfully canceled order #{o_id} and initiated a full refund."
            final_reply = (
                f"Dear {customer_name},\n\n"
                f"Great news! Since your order #{o_id} for the {product_name} was still processing "
                f"at our warehouse, I have successfully canceled it for you. We have initiated a full "
                f"refund of ${matched_order['order_value']:.2f} back to your original payment method.\n\n"
                f"According to our Refund Policy, you can expect the funds to post to your account in "
                f"5-7 business days {kb_citation}.\n\n"
                f"If you ever want to re-order in the future, we'd love to have you back!\n\n"
                f"Best regards,\nShopSense AI Agent"
            )
        else:
            # Already shipped, cannot cancel
            decision = "refuse_cancel_already_shipped"
            action_taken = f"Refused order cancellation. Order #{o_id} has already been shipped."
            tracking_info = f" (Tracking: {matched_order['tracking_number']} via {matched_order['carrier']})" if matched_order['tracking_number'] else ""
            final_reply = (
                f"Dear {customer_name},\n\n"
                f"I received your request to cancel order #{o_id} for the {product_name}. "
                f"Unfortunately, since your order has already been shipped{tracking_info}, we are "
                f"unable to cancel it at this stage {kb_citation}.\n\n"
                f"However, you can still receive a full refund! Once the package arrives, please feel free "
                f"to initiate a free return on our online returns portal within 30 days of delivery. "
                f"We will process a full refund once our warehouse inspects the return.\n\n"
                f"Thank you for your understanding, and let us know if you have any questions.\n\n"
                f"Best regards,\nShopSense AI Agent"
            )

    elif intent == "damaged_item":
        # Damaged item gets auto-refunded or auto-replaced per policy. Let's refund and update payment status.
        update_order_status(db_path, o_id, {"payment_status": "refunded", "shipping_status": "returned"})
        decision = "resolve_and_refund_damaged"
        action_taken = f"Flagged order #{o_id} as damaged/defective and issued an immediate full refund."
        final_reply = (
            f"Dear {customer_name},\n\n"
            f"I am incredibly sorry to hear that your {product_name} arrived damaged! "
            f"We stand by our products with a 100% satisfaction guarantee. I have issued an "
            f"immediate full refund of ${matched_order['order_value']:.2f} back to your original payment method.\n\n"
            f"As per our Damaged Goods Policy {kb_citation}, you do not need to return the broken item "
            f"to us. Please dispose of it safely. Your refund will be processed and should reflect "
            f"in your account within 5-7 business days.\n\n"
            f"We sincerely apologize for this experience and hope to serve you better next time.\n\n"
            f"Warm regards,\nShopSense AI Agent"
        )

    elif intent == "refund":
        if shipping_status == "delivered":
            decision = "resolve_and_approve_return"
            action_taken = f"Approved return request for order #{o_id}. Sent return instructions."
            final_reply = (
                f"Dear {customer_name},\n\n"
                f"I'd be glad to help you return your {product_name} from order #{o_id}. "
                f"Since your order was delivered, you are fully eligible for a free return within "
                f"30 days of delivery {kb_citation}.\n\n"
                f"To complete your return:\n"
                f"1. Visit our online returns portal and enter your order ID #{o_id}.\n"
                f"2. Print the prepaid shipping label and attach it to your package.\n"
                f"3. Drop the package off at any local FedEx collection box.\n\n"
                f"Once our warehouse receives and inspects the item (usually 2 business days), we will issue "
                f"your full refund back to your original payment card, which takes 5-7 business days to clear.\n\n"
                f"Best regards,\nShopSense AI Agent"
            )
        else:
            decision = "escalate_to_human"
            action_taken = f"Refund requested but order is in state '{shipping_status}'. Escalated to support."
            final_reply = (
                f"Dear {customer_name},\n\n"
                f"I have received your refund request for your order #{o_id} of the {product_name}. "
                f"Because your order is currently in '{shipping_status}' status and has not yet been fully delivered, "
                f"I have escalated this ticket to our customer support desk to ensure your request is "
                f"handled manually and resolved accurately.\n\n"
                f"One of our human agents will review this and contact you with a direct solution shortly.\n\n"
                f"Best regards,\nShopSense AI Agent"
            )

    elif intent == "shipping_status":
        if shipping_status == "shipped" and matched_order["tracking_number"]:
            decision = "provide_tracking_info"
            action_taken = f"Retrieved tracking info for order #{o_id} and provided to customer."
            final_reply = (
                f"Dear {customer_name},\n\n"
                f"I've looked up order #{o_id} for your {product_name}. It has been shipped and is "
                f"currently in transit. Here is your tracking information {kb_citation}:\n\n"
                f"- Carrier: {matched_order['carrier']}\n"
                f"- Tracking Number: {matched_order['tracking_number']}\n"
                f"- Status: In Transit\n\n"
                f"You can track your package on the carrier's website directly for the latest updates. "
                f"Most standard deliveries take 3-5 business days.\n\n"
                f"Best regards,\nShopSense AI Agent"
            )
        elif shipping_status == "delivered":
            # If they are asking for shipping status but order is already delivered, they might be missing it.
            decision = "escalate_lost_delivery"
            action_taken = f"Order #{o_id} marked as delivered, but customer checking status. Escalated as potential lost delivery."
            final_reply = (
                f"Dear {customer_name},\n\n"
                f"I see that your order #{o_id} for the {product_name} was marked as delivered on "
                f"{matched_order.get('delivery_date', 'recently')} via {matched_order['carrier']}.\n\n"
                f"If you have not received your package, please verify your shipping address, check around "
                f"your porch or entry gate, and consult with neighbors. Sometimes, carrier agents mark packages "
                f"as delivered up to 36 hours before they physically arrive {kb_citation}.\n\n"
                f"If your package is still missing after 3 business days of the marked delivery, please let us know. "
                f"I have opened an escalation ticket with our lost package unit to begin a carrier investigation.\n\n"
                f"Best regards,\nShopSense AI Agent"
            )
        else:
            decision = "provide_processing_info"
            action_taken = f"Order #{o_id} is in 'processing' status. Provided update."
            final_reply = (
                f"Dear {customer_name},\n\n"
                f"Thank you for checking in on your order #{o_id} for the {product_name}.\n\n"
                f"Your order is currently being prepared at our fulfillment warehouse. Standard "
                f"processing takes 1-2 business days before shipping out {kb_citation}. "
                f"As soon as the shipping label is generated, you will receive an automated email "
                f"with your tracking number.\n\n"
                f"Let me know if there's anything else I can do to help!\n\n"
                f"Best regards,\nShopSense AI Agent"
            )

    else:
        # Product questions or fallback
        decision = "resolve_and_answer_question"
        action_taken = "Answered customer's policy/product question based on knowledge base."
        final_reply = (
            f"Dear {customer_name},\n\n"
            f"{kb_draft}\n\n"
            f"Best regards,\nShopSense AI Agent"
        )

    return {
        "lookup_success": True,
        "matched_order": matched_order,
        "decision": decision,
        "action_taken": action_taken,
        "final_reply": final_reply,
        "method": "heuristic_rules"
    }


def process_agent_decision_llm(
    db_path: str, 
    triage_results: dict, 
    kb_citation: str, 
    kb_draft: str
) -> dict:
    """
    Agentic decision and action layer using an LLM (OpenAI/Gemini).
    The LLM reasons about the order details, the business policies, and outputs a structured decision.
    """
    intent = triage_results["intent"]
    entities = triage_results.get("entities", {})
    order_id = entities.get("order_id")
    email = entities.get("email")

    # 1. Order Lookup
    matched_order = get_order_by_id_or_email(db_path, order_id, email)
    
    prompt = f"""
    You are an advanced Customer Support AI Agent for ShopSense AI, a D2C e-commerce platform.
    Your task is to review the customer's triage report, the retrieved business policy context, and their mock order status.
    Then, you must make an agentic decision (resolve, cancel, refund, refuse, or escalate), specify the action, and draft a final personalized email reply.
    
    TRIAGE DETAILS:
    - Intent: {intent}
    - Sentiment: {triage_results["sentiment"]}
    - Urgency: {triage_results["urgency"]}
    
    ORDER DATABASE LOOKUP:
    - Found: {matched_order is not None}
    - Order Details: {json.dumps(matched_order, indent=2) if matched_order else "None"}
    
    RETRIEVED KNOWLEDGE BASE CONTEXT & CITATION:
    - Citation: {kb_citation}
    - KB Reference Draft: {kb_draft}
    
    BUSINESS RULES:
    1. Order cancellations are ONLY approved if the order shipping_status is 'processing'.
    2. Damaged/defective items (intent: 'damaged_item') are immediately fully refunded or replaced. No return required, but photo must be logged. Update database!
    3. Normal refund requests are eligible for returns within 30 days of delivery.
    4. If the package is delivered but customer can't find it, follow carrier investigation procedure (wait 36 hours, look around, escalate).
    5. If order is not found, politely ask for order verification and escalate.
    
    OUTPUT FORMAT:
    You must output a single valid JSON object containing exactly these fields (no other text, no markdown blocks):
    {{
      "lookup_success": true/false,
      "decision": "one of [resolve_and_cancel, resolve_and_refund_damaged, resolve_and_approve_return, provide_tracking_info, escalate_lost_delivery, escalate_to_human, provide_processing_info]",
      "action_taken": "Detailed description of the exact database updates or actions performed",
      "db_updates": {{ "key_to_update": "new_value" }} or null,
      "final_reply": "A polished, compassionate, highly-professional drafted email to the customer starting with 'Dear [Name],' and signed by 'Best regards, ShopSense AI Agent'. Incorporate the KB citation {kb_citation} naturally."
    }}
    """

    # Try OpenAI
    if openai_client:
        try:
            response = openai_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": "You are a logical customer support agent that makes decisions based on policy and logs DB updates in JSON."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.1,
                response_format={"type": "json_object"}
            )
            result = json.loads(response.choices[0].message.content.strip())
            result["method"] = "openai_gpt4o"
            
            # Apply DB updates if needed
            if result.get("db_updates") and matched_order:
                update_order_status(db_path, matched_order["order_id"], result["db_updates"])
            elif result["decision"] == "resolve_and_cancel" and matched_order:
                update_order_status(db_path, matched_order["order_id"], {"shipping_status": "canceled", "payment_status": "refunded"})
            elif result["decision"] == "resolve_and_refund_damaged" and matched_order:
                update_order_status(db_path, matched_order["order_id"], {"payment_status": "refunded", "shipping_status": "returned"})
                
            result["matched_order"] = get_order_by_id_or_email(db_path, order_id, email)
            return result
        except Exception as e:
            print(f"[Warning] OpenAI agent decision failed: {e}. Falling back to heuristics.")

    # Try Gemini
    if gemini_configured:
        try:
            model = genai.GenerativeModel("gemini-1.5-flash")
            response = model.generate_content(prompt)
            raw_text = response.text.strip()
            if raw_text.startswith("```json"):
                raw_text = raw_text[7:]
            if raw_text.endswith("```"):
                raw_text = raw_text[:-3]
            result = json.loads(raw_text.strip())
            result["method"] = "gemini_flash"
            
            if result.get("db_updates") and matched_order:
                update_order_status(db_path, matched_order["order_id"], result["db_updates"])
            elif result["decision"] == "resolve_and_cancel" and matched_order:
                update_order_status(db_path, matched_order["order_id"], {"shipping_status": "canceled", "payment_status": "refunded"})
            elif result["decision"] == "resolve_and_refund_damaged" and matched_order:
                update_order_status(db_path, matched_order["order_id"], {"payment_status": "refunded", "shipping_status": "returned"})
                
            result["matched_order"] = get_order_by_id_or_email(db_path, order_id, email)
            return result
        except Exception as e:
            print(f"[Warning] Gemini agent decision failed: {e}. Falling back to heuristics.")

    # Heuristic fallback
    return process_agent_decision_heuristics(db_path, triage_results, kb_citation, kb_draft)


def run_agent_layer(
    db_path: str, 
    triage_results: dict, 
    kb_citation: str, 
    kb_draft: str, 
    use_llm: bool = False
) -> dict:
    """
    Main entry point for agent decisions and actions.
    """
    if use_llm:
        return process_agent_decision_llm(db_path, triage_results, kb_citation, kb_draft)
    else:
        return process_agent_decision_heuristics(db_path, triage_results, kb_citation, kb_draft)


# Quick verification
if __name__ == "__main__":
    db_file = os.path.join("data", "orders.json")
    triage_info = {
        "intent": "cancel_order",
        "urgency": "high",
        "sentiment": "neutral",
        "entities": {
            "order_id": "1003",
            "tracking_number": None,
            "email": "alice.j@example.com",
            "product_name": "Ergonomic Office Chair"
        }
    }
    citation = "[KB-105: Order Cancellations]"
    draft_kb = "Customers can cancel an order for a full refund only if the order is still in the 'processing' status..."
    
    print("Testing Cancel Order (processing status) with Heuristics:")
    agent_output = run_agent_layer(db_file, triage_info, citation, draft_kb, use_llm=False)
    print(json.dumps(agent_output, indent=2))

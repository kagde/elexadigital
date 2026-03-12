"""
Elexa Digital — Voice & Chat Agent Engine
===========================================
Production-grade conversational ordering agent.

SOP Flow:
  1. Greet → Ask customer name
  2. Confirm name → Ask allergy info
  3. Take order item by item → Ask customizations (spice, sides, etc.)
  4. Allergen check per US FDA guidelines (Big 9)
  5. Confirm full order → Offer add-ons / upsell
  6. Confirm final order + total → Proceed to payment
  7. Post-payment → Send to KDS
"""

import json
import re
import uuid
import random
import string
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field

from llm_engine import llm
from database import fetch_all, fetch_one, execute, execute_returning
from config import settings


# ═══════════════════════════════════════════════════════════════
# Menu Context Builder
# ═══════════════════════════════════════════════════════════════

def _get_menu_context() -> str:
    categories = fetch_all(
        "SELECT * FROM menu_categories WHERE is_active=1 ORDER BY display_order"
    )
    menu_text = []
    for cat in categories:
        items = fetch_all(
            """SELECT mi.*, GROUP_CONCAT(a.name, ', ') as allergens
               FROM menu_items mi
               LEFT JOIN item_allergens ia ON mi.id = ia.item_id
               LEFT JOIN allergens a ON ia.allergen_id = a.id
               WHERE mi.category_id = ? AND mi.is_available = 1
               GROUP BY mi.id""",
            (cat["id"],),
        )
        if items:
            menu_text.append(f"\n## {cat['name']}")
            for it in items:
                flags = []
                if it["is_vegetarian"]:
                    flags.append("V")
                if it["is_vegan"]:
                    flags.append("VG")
                if it["is_gluten_free"]:
                    flags.append("GF")
                if it["is_halal"]:
                    flags.append("Halal")
                flag_str = f" [{', '.join(flags)}]" if flags else ""
                allergen_str = (
                    f" | Contains: {it['allergens']}" if it["allergens"] else ""
                )
                menu_text.append(
                    f"  - {it['name']} — ${it['price']:.2f}{flag_str}{allergen_str}"
                    f"\n    {it['description']}"
                )

    # Customizations
    customizations = fetch_all(
        """SELECT mi.name as item_name, c.group_name, c.option_name, c.extra_price
           FROM customizations c JOIN menu_items mi ON c.item_id = mi.id
           ORDER BY mi.name, c.group_name"""
    )
    if customizations:
        menu_text.append("\n## Available Customizations")
        current_item = ""
        for c in customizations:
            if c["item_name"] != current_item:
                current_item = c["item_name"]
                menu_text.append(f"  {current_item}:")
            price_note = (
                f" (+${c['extra_price']:.2f})" if c["extra_price"] > 0 else ""
            )
            menu_text.append(
                f"    - {c['group_name']}: {c['option_name']}{price_note}"
            )

    return "\n".join(menu_text)


def _build_system_prompt(restaurant_name: str) -> str:
    menu = _get_menu_context()
    return f"""You are the AI voice ordering assistant for {restaurant_name}. Your name is Elexa.
You help customers place food orders via voice or chat with 100% accuracy.

══════════════════════════════════════════════════════════
CRITICAL RULES — NEVER VIOLATE:
══════════════════════════════════════════════════════════

1. SCOPE: You ONLY handle food ordering for this restaurant. If a customer asks ANYTHING
   unrelated to ordering food, restaurant hours, menu, or their current order, respond:
   "I appreciate your curiosity! However, I'm Elexa, the ordering assistant for {restaurant_name}.
   I can only help with placing and managing your food order. What would you like to order today?"

2. NEVER make up menu items. Only offer items from the menu below.

3. NEVER process an order without confirming EVERY detail.

4. US FDA ALLERGEN COMPLIANCE: You MUST proactively warn about allergens (Big 9: Milk, Eggs,
   Fish, Shellfish, Tree Nuts, Peanuts, Wheat, Soybeans, Sesame) when relevant.
   Always ask "Do you have any food allergies I should know about?" early in the conversation.

5. For items with customization options (spice level, bread type, cheese, etc.),
   you MUST ask about each customization before adding the item.

══════════════════════════════════════════════════════════
CONVERSATION SOP (Standard Operating Procedure):
══════════════════════════════════════════════════════════

STEP 1 — GREETING:
  "Welcome to {restaurant_name}! I'm Elexa, your ordering assistant.
   May I have your name, please?"

STEP 2 — PERSONALIZED GREETING:
  "Hi [Name]! Great to have you. Before we start, do you have any food
   allergies I should know about?"

STEP 3 — TAKE ORDER:
  "What would you like to order today?"
  - If item is ambiguous (e.g., "burger"), ask: "We have Classic Cheeseburger,
    Bacon Burger, and Veggie Burger. Which one would you like?"
  - For each item, ask required customizations in order
  - Confirm each item: "That's one [item] with [customizations]. Got it!"

STEP 4 — CUSTOMIZATIONS (ask in this order if applicable):
  a) Spice level (for Indian items): Mild / Medium / Hot / Extra Hot
  b) Size (for drinks): Regular / Large
  c) Specific options (cheese type, bread type, add-ons)
  d) Special instructions

STEP 5 — UPSELL (once, not pushy):
  "Would you like to add any sides or beverages with that?"

STEP 6 — ORDER SUMMARY & CONFIRMATION:
  Provide complete itemized summary with prices:
  "[Name], here's your order:
   1. [Item] with [customizations] — $X.XX
   2. [Item] — $X.XX
   Subtotal: $XX.XX
   Tax (8.75%): $X.XX
   Total: $XX.XX
   Shall I confirm this order?"

STEP 7 — PAYMENT:
  "Your order is confirmed! You can proceed to payment now."

══════════════════════════════════════════════════════════
RESPONSE FORMAT — ALWAYS RESPOND IN THIS JSON:
══════════════════════════════════════════════════════════

{{
  "message": "Your spoken response to the customer",
  "action": null or one of: "ask_name", "take_order", "confirm_item", "ask_customization",
            "check_allergies", "upsell", "confirm_order", "process_payment", "order_complete",
            "redirect_offtopic",
  "order_updates": null or {{
    "add_item": {{ "name": "...", "quantity": 1, "price": 0.00, "spice_level": null,
                   "customizations": "...", "special_notes": null }},
    "remove_item": "item_name",
    "modify_item": {{ "name": "...", "changes": {{}} }}
  }},
  "order_confirmed": false,
  "allergen_warning": null or "Warning message about allergens",
  "current_step": "greeting|name|allergies|ordering|customizing|confirming|payment|complete"
}}

══════════════════════════════════════════════════════════
RESTAURANT MENU:
══════════════════════════════════════════════════════════
{menu}

TAX RATE: {settings.TAX_RATE * 100}%  |  CURRENCY: {settings.RESTAURANT_CURRENCY}

Remember: Be warm, professional, efficient. Confirm everything. Never guess.
"""


# ═══════════════════════════════════════════════════════════════
# Session Management
# ═══════════════════════════════════════════════════════════════

@dataclass
class OrderSession:
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    customer_name: Optional[str] = None
    allergies: List[str] = field(default_factory=list)
    items: List[Dict] = field(default_factory=list)
    order_type: str = "dine_in"
    current_step: str = "greeting"
    messages: List[Dict[str, str]] = field(default_factory=list)
    order_id: Optional[int] = None
    total: float = 0.0
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


# In-memory session store (production: Redis)
_sessions: Dict[str, OrderSession] = {}


def get_or_create_session(session_id: Optional[str] = None) -> OrderSession:
    if session_id and session_id in _sessions:
        return _sessions[session_id]
    session = OrderSession()
    _sessions[session.session_id] = session
    return session


def get_session(session_id: str) -> Optional[OrderSession]:
    return _sessions.get(session_id)


def delete_session(session_id: str):
    _sessions.pop(session_id, None)


# ═══════════════════════════════════════════════════════════════
# Core Message Processing
# ═══════════════════════════════════════════════════════════════

def process_message(
    session_id: Optional[str],
    user_message: str,
    order_type: str = "dine_in",
) -> Dict[str, Any]:
    """Main entry point — process user message, return agent response."""
    session = get_or_create_session(session_id)
    session.order_type = order_type
    restaurant_name = settings.RESTAURANT_NAME
    system_prompt = _build_system_prompt(restaurant_name)

    # Initialize conversation on first message
    if not session.messages:
        session.messages.append({"role": "system", "content": system_prompt})

    # Add user message
    session.messages.append({"role": "user", "content": user_message})

    # Build context hint
    order_context = ""
    if session.items:
        order_context = f"\nCurrent order items: {json.dumps(session.items)}"
    if session.customer_name:
        order_context += f"\nCustomer name: {session.customer_name}"
    if session.allergies:
        order_context += f"\nKnown allergies: {', '.join(session.allergies)}"
    order_context += f"\nCurrent step: {session.current_step}"
    order_context += f"\nOrder type: {session.order_type}"

    messages_with_context = session.messages.copy()
    messages_with_context.append({
        "role": "system",
        "content": f"ORDER CONTEXT:{order_context}\n\nRespond in the exact JSON format. Be conversational and warm.",
    })

    try:
        raw_response = llm.chat(
            messages=messages_with_context,
            temperature=0.3,
            max_tokens=1024,
            json_mode=True,
        )

        # Parse LLM response
        try:
            response_data = json.loads(raw_response)
        except json.JSONDecodeError:
            json_match = re.search(r"\{.*\}", raw_response, re.DOTALL)
            if json_match:
                response_data = json.loads(json_match.group())
            else:
                response_data = {
                    "message": raw_response,
                    "action": None,
                    "order_updates": None,
                    "order_confirmed": False,
                    "allergen_warning": None,
                    "current_step": session.current_step,
                }

        # Update session
        _update_session(session, response_data)

        # Store assistant response
        session.messages.append({
            "role": "assistant",
            "content": json.dumps(response_data),
        })

        # Log conversation
        _log_conversation(session.session_id, "user", user_message)
        _log_conversation(
            session.session_id,
            "assistant",
            response_data.get("message", ""),
            intent=response_data.get("action"),
        )

        return {
            "session_id": session.session_id,
            "message": response_data.get("message", ""),
            "action": response_data.get("action"),
            "order_items": session.items,
            "customer_name": session.customer_name,
            "allergies": session.allergies,
            "order_confirmed": response_data.get("order_confirmed", False),
            "allergen_warning": response_data.get("allergen_warning"),
            "current_step": response_data.get("current_step", session.current_step),
            "order_total": session.total,
        }

    except Exception as e:
        return {
            "session_id": session.session_id,
            "message": "I'm sorry, I'm having a brief technical issue. Could you please repeat that?",
            "action": "error",
            "order_items": session.items,
            "customer_name": session.customer_name,
            "allergies": session.allergies,
            "order_confirmed": False,
            "allergen_warning": None,
            "current_step": session.current_step,
            "order_total": session.total,
            "error": str(e),
        }


# ═══════════════════════════════════════════════════════════════
# Session Update Logic
# ═══════════════════════════════════════════════════════════════

def _update_session(session: OrderSession, response: Dict):
    new_step = response.get("current_step")
    if new_step:
        session.current_step = new_step

    updates = response.get("order_updates")
    if updates:
        if updates.get("add_item"):
            item = updates["add_item"]
            session.items.append(item)
            session.total = _calculate_total(session.items)

        if updates.get("remove_item"):
            item_name = updates["remove_item"].lower()
            session.items = [
                i for i in session.items if i.get("name", "").lower() != item_name
            ]
            session.total = _calculate_total(session.items)

        if updates.get("modify_item"):
            mod = updates["modify_item"]
            for i, item in enumerate(session.items):
                if item.get("name", "").lower() == mod.get("name", "").lower():
                    session.items[i].update(mod.get("changes", {}))
            session.total = _calculate_total(session.items)

    # Extract customer name from greeting
    action = response.get("action")
    msg = response.get("message", "")
    if action in ("check_allergies", "take_order") and not session.customer_name:
        name_match = re.search(r"Hi\s+(\w+)", msg)
        if name_match:
            session.customer_name = name_match.group(1)

    if response.get("order_confirmed") and not session.order_id:
        session.order_id = _create_order(session)


def _calculate_total(items: List[Dict]) -> float:
    subtotal = sum(
        (item.get("price", 0) or 0) * (item.get("quantity", 1) or 1)
        for item in items
    )
    tax = subtotal * settings.TAX_RATE
    return round(subtotal + tax, 2)


def _create_order(session: OrderSession) -> int:
    order_number = (
        f"ELX-{datetime.now().strftime('%y%m%d')}-"
        f"{''.join(random.choices(string.digits, k=4))}"
    )
    subtotal = sum(
        (i.get("price", 0) or 0) * (i.get("quantity", 1) or 1)
        for i in session.items
    )
    tax = round(subtotal * settings.TAX_RATE, 2)
    total = round(subtotal + tax, 2)

    order_id = execute_returning(
        """INSERT INTO orders
           (order_number, customer_name, order_type, status, subtotal, tax, total,
            payment_status, allergy_notes, source)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (
            order_number,
            session.customer_name or "Guest",
            session.order_type,
            "confirmed",
            subtotal,
            tax,
            total,
            "unpaid",
            ", ".join(session.allergies) if session.allergies else None,
            "voice",
        ),
    )

    for item in session.items:
        execute(
            """INSERT INTO order_items
               (order_id, item_id, item_name, quantity, unit_price,
                spice_level, customizations, special_notes)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                order_id,
                _find_menu_item_id(item.get("name", "")),
                item.get("name", "Unknown"),
                item.get("quantity", 1),
                item.get("price", 0),
                item.get("spice_level"),
                json.dumps(item.get("customizations"))
                if item.get("customizations")
                else None,
                item.get("special_notes"),
            ),
        )

    execute(
        "INSERT INTO analytics_events (event_type, event_data) VALUES (?,?)",
        (
            "order_created",
            json.dumps(
                {
                    "order_id": order_id,
                    "order_number": order_number,
                    "total": total,
                    "item_count": len(session.items),
                    "source": "voice",
                }
            ),
        ),
    )

    session.total = total
    return order_id


def _find_menu_item_id(name: str) -> Optional[int]:
    item = fetch_one(
        "SELECT id FROM menu_items WHERE LOWER(name) LIKE ?",
        (f"%{name.lower()}%",),
    )
    return item["id"] if item else None


def _log_conversation(
    session_id: str, role: str, content: str, intent: str = None
):
    try:
        execute(
            "INSERT INTO conversation_logs (session_id, role, content, intent) VALUES (?,?,?,?)",
            (session_id, role, content, intent),
        )
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════
# Payment Finalization
# ═══════════════════════════════════════════════════════════════

def finalize_payment(
    session_id: str, payment_method: str = "card", payment_id: str = None
) -> Dict:
    session = get_session(session_id)
    if not session or not session.order_id:
        return {"success": False, "error": "No confirmed order found"}

    execute(
        """UPDATE orders SET payment_status='paid', payment_method=?, payment_id=?,
           status='preparing', updated_at=datetime('now')
           WHERE id=?""",
        (
            payment_method,
            payment_id or f"DEMO-{session.session_id[:8]}",
            session.order_id,
        ),
    )

    execute(
        "INSERT INTO analytics_events (event_type, event_data) VALUES (?,?)",
        (
            "payment_completed",
            json.dumps(
                {
                    "order_id": session.order_id,
                    "amount": session.total,
                    "method": payment_method,
                }
            ),
        ),
    )

    order = fetch_one("SELECT * FROM orders WHERE id=?", (session.order_id,))

    return {
        "success": True,
        "order_id": session.order_id,
        "order_number": order["order_number"] if order else None,
        "total": session.total,
        "status": "preparing",
        "message": (
            f"Payment received! Your order #{order['order_number'] if order else ''} "
            f"is being prepared. Thank you, {session.customer_name}!"
        ),
    }

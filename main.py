"""
Elexa Digital — Main API Server (Flask)
=========================================
All routes for auth, menu, agent, orders, KDS, analytics, payment.

Endpoints:
  /api/auth/*         — Authentication & user management
  /api/menu/*         — Menu CRUD
  /api/agent/*        — Voice/Chat agent
  /api/orders/*       — Order management
  /api/kds/*          — Kitchen Display System
  /api/analytics/*    — Admin dashboard data
  /api/payment/*      — Payment processing
"""

import json
import os
import random
import string
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, request, jsonify, send_from_directory, abort

from config import settings
from database import init_database, fetch_all, fetch_one, execute, execute_returning, get_db
from auth import (
    authenticate_user, decode_token, hash_password,
    has_permission, create_token,
)
from voice_agent import (
    process_message, finalize_payment,
    get_session, get_or_create_session, delete_session,
)

# ═══════════════════════════════════════════════════════════════
# App Init
# ═══════════════════════════════════════════════════════════════

app = Flask(__name__, static_folder=None)

FRONTEND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "frontend")


@app.after_request
def add_cors(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    if request.method == "OPTIONS":
        response.status_code = 204
    return response


# ═══════════════════════════════════════════════════════════════
# Auth Helpers
# ═══════════════════════════════════════════════════════════════

def get_current_user():
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None
    token = auth.replace("Bearer ", "")
    return decode_token(token)


def require_auth(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user:
            return jsonify({"detail": "Authentication required"}), 401
        request.user = user
        return f(*args, **kwargs)
    return wrapper


def require_role(*roles):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            user = get_current_user()
            if not user:
                return jsonify({"detail": "Authentication required"}), 401
            if user["role"] not in roles:
                return jsonify({"detail": "Insufficient permissions"}), 403
            request.user = user
            return f(*args, **kwargs)
        return wrapper
    return decorator


# ═══════════════════════════════════════════════════════════════
# AUTH ROUTES
# ═══════════════════════════════════════════════════════════════

@app.route("/api/auth/login", methods=["POST"])
def login():
    data = request.get_json()
    result = authenticate_user(data.get("username", ""), data.get("password", ""))
    if not result:
        return jsonify({"detail": "Invalid credentials"}), 401
    return jsonify(result)


@app.route("/api/auth/me")
@require_auth
def get_me():
    return jsonify(request.user)


@app.route("/api/auth/users", methods=["POST"])
@require_role("admin")
def create_user():
    data = request.get_json()
    try:
        user_id = execute_returning(
            "INSERT INTO users (username, password_hash, full_name, role) VALUES (?,?,?,?)",
            (data["username"], hash_password(data["password"]), data["full_name"], data["role"]),
        )
        return jsonify({"id": user_id, "username": data["username"], "role": data["role"]})
    except Exception as e:
        return jsonify({"detail": str(e)}), 400


@app.route("/api/auth/users")
@require_role("admin", "manager")
def list_users():
    users = fetch_all(
        "SELECT id, username, full_name, role, is_active, created_at, last_login FROM users"
    )
    return jsonify(users)


# ═══════════════════════════════════════════════════════════════
# MENU ROUTES
# ═══════════════════════════════════════════════════════════════

@app.route("/api/menu")
def get_menu():
    categories = fetch_all(
        "SELECT * FROM menu_categories WHERE is_active=1 ORDER BY display_order"
    )
    result = []
    for cat in categories:
        items = fetch_all(
            """SELECT mi.*,
                      GROUP_CONCAT(DISTINCT a.name) as allergens,
                      GROUP_CONCAT(DISTINCT a.icon) as allergen_icons
               FROM menu_items mi
               LEFT JOIN item_allergens ia ON mi.id = ia.item_id
               LEFT JOIN allergens a ON ia.allergen_id = a.id
               WHERE mi.category_id = ? AND mi.is_available = 1
               GROUP BY mi.id""",
            (cat["id"],),
        )
        for item in items:
            customs = fetch_all(
                "SELECT * FROM customizations WHERE item_id=?", (item["id"],)
            )
            item["customizations"] = customs
            item["allergens"] = item["allergens"].split(",") if item["allergens"] else []
            item["allergen_icons"] = (
                item["allergen_icons"].split(",") if item["allergen_icons"] else []
            )
        result.append({"category": dict(cat), "items": items})
    return jsonify(result)


@app.route("/api/menu/items/<int:item_id>", methods=["PUT"])
@require_role("admin", "manager")
def update_menu_item(item_id):
    data = request.get_json()
    updates = []
    params = []
    for key, value in data.items():
        if value is not None:
            if key == "is_available":
                updates.append(f"{key}=?")
                params.append(1 if value else 0)
            else:
                updates.append(f"{key}=?")
                params.append(value)
    if not updates:
        return jsonify({"detail": "No updates provided"}), 400
    params.append(item_id)
    execute(f"UPDATE menu_items SET {', '.join(updates)} WHERE id=?", tuple(params))
    return jsonify({"success": True})


@app.route("/api/menu/allergens")
def get_allergens():
    return jsonify(fetch_all("SELECT * FROM allergens"))


# ═══════════════════════════════════════════════════════════════
# VOICE / CHAT AGENT ROUTES
# ═══════════════════════════════════════════════════════════════

@app.route("/api/agent/message", methods=["POST"])
def agent_message():
    if not settings.active_api_key:
        return jsonify({
            "detail": "LLM API key not configured. Set GROQ_API_KEY in .env file."
        }), 503
    data = request.get_json()
    result = process_message(
        data.get("session_id"),
        data.get("message", ""),
        data.get("order_type", "dine_in"),
    )
    return jsonify(result)


@app.route("/api/agent/new-session", methods=["POST"])
def new_agent_session():
    session = get_or_create_session()
    return jsonify({"session_id": session.session_id})


@app.route("/api/agent/session/<session_id>", methods=["DELETE"])
def end_session(session_id):
    delete_session(session_id)
    return jsonify({"success": True})


# ═══════════════════════════════════════════════════════════════
# MANUAL ORDER ROUTES
# ═══════════════════════════════════════════════════════════════

@app.route("/api/orders/manual", methods=["POST"])
def create_manual_order():
    data = request.get_json()
    order_number = (
        f"ELX-{datetime.now().strftime('%y%m%d')}-"
        f"{''.join(random.choices(string.digits, k=4))}"
    )

    subtotal = 0.0
    order_items_data = []
    for oi in data.get("items", []):
        item = fetch_one("SELECT * FROM menu_items WHERE id=?", (oi["item_id"],))
        if not item:
            return jsonify({"detail": f"Menu item {oi['item_id']} not found"}), 404
        if not item["is_available"]:
            return jsonify({"detail": f"{item['name']} is unavailable"}), 400
        line_total = item["price"] * oi.get("quantity", 1)
        subtotal += line_total
        order_items_data.append({
            "item_id": item["id"],
            "item_name": item["name"],
            "quantity": oi.get("quantity", 1),
            "unit_price": item["price"],
            "spice_level": oi.get("spice_level"),
            "customizations": oi.get("customizations"),
            "special_notes": oi.get("special_notes"),
        })

    tax = round(subtotal * settings.TAX_RATE, 2)
    total = round(subtotal + tax, 2)

    order_id = execute_returning(
        """INSERT INTO orders (order_number, customer_name, order_type, status,
           subtotal, tax, total, payment_status, allergy_notes, source, special_instructions)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (
            order_number,
            data.get("customer_name", "Guest"),
            data.get("order_type", "dine_in"),
            "pending",
            subtotal,
            tax,
            total,
            "unpaid",
            data.get("allergy_notes"),
            "manual",
            data.get("special_instructions"),
        ),
    )

    for oid in order_items_data:
        execute(
            """INSERT INTO order_items (order_id, item_id, item_name, quantity,
               unit_price, spice_level, customizations, special_notes)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                order_id, oid["item_id"], oid["item_name"], oid["quantity"],
                oid["unit_price"], oid["spice_level"], oid["customizations"],
                oid["special_notes"],
            ),
        )

    return jsonify({
        "order_id": order_id,
        "order_number": order_number,
        "subtotal": subtotal,
        "tax": tax,
        "total": total,
    })


# ═══════════════════════════════════════════════════════════════
# ORDER MANAGEMENT ROUTES
# ═══════════════════════════════════════════════════════════════

@app.route("/api/orders")
@require_auth
def list_orders():
    status = request.args.get("status")
    source = request.args.get("source")
    limit = int(request.args.get("limit", 50))
    offset = int(request.args.get("offset", 0))

    query = "SELECT * FROM orders WHERE 1=1"
    params = []
    if status:
        query += " AND status=?"
        params.append(status)
    if source:
        query += " AND source=?"
        params.append(source)
    query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    orders = fetch_all(query, tuple(params))
    for order in orders:
        items = fetch_all("SELECT * FROM order_items WHERE order_id=?", (order["id"],))
        order["items"] = items

    count_query = "SELECT COUNT(*) as count FROM orders WHERE 1=1"
    count_params = []
    if status:
        count_query += " AND status=?"
        count_params.append(status)
    if source:
        count_query += " AND source=?"
        count_params.append(source)
    total_count = fetch_one(count_query, tuple(count_params))

    return jsonify({
        "orders": orders,
        "total": total_count["count"] if total_count else 0,
        "limit": limit,
        "offset": offset,
    })


@app.route("/api/orders/<int:order_id>")
@require_auth
def get_order(order_id):
    order = fetch_one("SELECT * FROM orders WHERE id=?", (order_id,))
    if not order:
        return jsonify({"detail": "Order not found"}), 404
    items = fetch_all("SELECT * FROM order_items WHERE order_id=?", (order_id,))
    order["items"] = items
    return jsonify(order)


@app.route("/api/orders/<int:order_id>/status", methods=["PATCH"])
@require_role("admin", "manager", "kds_staff", "cashier")
def update_order_status(order_id):
    data = request.get_json()
    status = data.get("status")
    valid = ["pending", "confirmed", "preparing", "ready", "served", "completed", "cancelled"]
    if status not in valid:
        return jsonify({"detail": f"Invalid status. Must be: {valid}"}), 400

    completed_at = "datetime('now')" if status in ("completed", "cancelled") else "NULL"
    execute(
        f"UPDATE orders SET status=?, updated_at=datetime('now'), completed_at={completed_at} WHERE id=?",
        (status, order_id),
    )
    return jsonify({"success": True, "order_id": order_id, "status": status})


# ═══════════════════════════════════════════════════════════════
# PAYMENT ROUTES
# ═══════════════════════════════════════════════════════════════

@app.route("/api/payment/process", methods=["POST"])
def payment_process():
    data = request.get_json()

    if data.get("session_id"):
        result = finalize_payment(
            data["session_id"], data.get("payment_method", "card")
        )
        return jsonify(result)

    if data.get("order_id"):
        order = fetch_one("SELECT * FROM orders WHERE id=?", (data["order_id"],))
        if not order:
            return jsonify({"detail": "Order not found"}), 404

        tip = data.get("tip_amount", 0)
        new_total = order["total"] + tip
        execute(
            """UPDATE orders SET payment_status='paid', payment_method=?,
               tip=?, total=?, status='preparing', updated_at=datetime('now')
               WHERE id=?""",
            (data.get("payment_method", "card"), tip, new_total, data["order_id"]),
        )
        return jsonify({
            "success": True,
            "order_id": data["order_id"],
            "order_number": order["order_number"],
            "total": new_total,
            "message": f"Payment of ${new_total:.2f} received!",
        })

    return jsonify({"detail": "Provide session_id or order_id"}), 400


# ═══════════════════════════════════════════════════════════════
# KDS ROUTES (polling-based for Flask compatibility)
# ═══════════════════════════════════════════════════════════════

@app.route("/api/kds/orders")
@require_role("admin", "manager", "kds_staff")
def get_kds_orders():
    orders = fetch_all(
        """SELECT * FROM orders
           WHERE status IN ('confirmed','preparing','ready')
           AND payment_status='paid'
           ORDER BY created_at ASC"""
    )
    for order in orders:
        items = fetch_all("SELECT * FROM order_items WHERE order_id=?", (order["id"],))
        order["items"] = items
    return jsonify(orders)


# ═══════════════════════════════════════════════════════════════
# ANALYTICS ROUTES
# ═══════════════════════════════════════════════════════════════

@app.route("/api/analytics/dashboard")
@require_role("admin", "manager")
def get_dashboard():
    today = datetime.now().strftime("%Y-%m-%d")
    today_orders = fetch_one(
        "SELECT COUNT(*) as count, COALESCE(SUM(total),0) as revenue FROM orders WHERE date(created_at)=?",
        (today,),
    )
    total_orders = fetch_one(
        "SELECT COUNT(*) as count, COALESCE(SUM(total),0) as revenue FROM orders"
    )
    avg_order = fetch_one(
        "SELECT COALESCE(AVG(total),0) as avg_total FROM orders WHERE total > 0"
    )
    by_status = fetch_all(
        "SELECT status, COUNT(*) as count FROM orders GROUP BY status"
    )
    by_source = fetch_all(
        "SELECT source, COUNT(*) as count, COALESCE(SUM(total),0) as revenue FROM orders GROUP BY source"
    )
    top_items = fetch_all(
        """SELECT item_name, SUM(quantity) as total_qty, SUM(quantity * unit_price) as total_revenue
           FROM order_items GROUP BY item_name ORDER BY total_qty DESC LIMIT 10"""
    )
    hourly = fetch_all(
        """SELECT strftime('%H', created_at) as hour, COUNT(*) as count
           FROM orders GROUP BY hour ORDER BY hour"""
    )
    daily_revenue = fetch_all(
        """SELECT date(created_at) as day, COUNT(*) as orders,
                  COALESCE(SUM(total),0) as revenue
           FROM orders WHERE created_at >= date('now', '-7 days')
           GROUP BY day ORDER BY day"""
    )

    total_rev = total_orders["revenue"] if total_orders else 0
    est_cost = total_rev * 0.35
    est_margin = total_rev - est_cost

    return jsonify({
        "today": {
            "orders": today_orders["count"] if today_orders else 0,
            "revenue": today_orders["revenue"] if today_orders else 0,
        },
        "all_time": {
            "orders": total_orders["count"] if total_orders else 0,
            "revenue": total_rev,
            "avg_order_value": round(avg_order["avg_total"], 2) if avg_order else 0,
        },
        "margins": {
            "total_revenue": round(total_rev, 2),
            "estimated_cost": round(est_cost, 2),
            "estimated_profit": round(est_margin, 2),
            "margin_percentage": round((est_margin / total_rev * 100), 1) if total_rev > 0 else 0,
        },
        "by_status": by_status,
        "by_source": by_source,
        "top_items": top_items,
        "hourly_distribution": hourly,
        "daily_revenue": daily_revenue,
    })


@app.route("/api/analytics/conversations")
@require_role("admin", "manager")
def get_conversation_analytics():
    total_sessions = fetch_one(
        "SELECT COUNT(DISTINCT session_id) as count FROM conversation_logs"
    )
    avg_messages = fetch_one(
        """SELECT AVG(msg_count) as avg FROM
           (SELECT session_id, COUNT(*) as msg_count FROM conversation_logs GROUP BY session_id)"""
    )
    recent_logs = fetch_all(
        """SELECT session_id, role, content, intent, created_at
           FROM conversation_logs ORDER BY created_at DESC LIMIT 100"""
    )
    return jsonify({
        "total_sessions": total_sessions["count"] if total_sessions else 0,
        "avg_messages_per_session": (
            round(avg_messages["avg"], 1) if avg_messages and avg_messages["avg"] else 0
        ),
        "recent_logs": recent_logs,
    })


# ═══════════════════════════════════════════════════════════════
# STATIC / FRONTEND
# ═══════════════════════════════════════════════════════════════

@app.route("/")
def serve_frontend():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/static/<path:path>")
def serve_static(path):
    return send_from_directory(FRONTEND_DIR, path)


# ═══════════════════════════════════════════════════════════════
# HEALTH CHECK
# ═══════════════════════════════════════════════════════════════

@app.route("/api/health")
def health():
    return jsonify({
        "status": "healthy",
        "service": "Elexa Digital",
        "version": "1.0.0",
        "llm_provider": settings.LLM_PROVIDER,
        "llm_configured": bool(settings.active_api_key),
    })


# ═══════════════════════════════════════════════════════════════
# RUN
# ═══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    init_database()
    print()
    print("  ╔══════════════════════════════════════════╗")
    print("  ║     ELEXA DIGITAL — AI Restaurant OS     ║")
    print("  ║          Powered by Elexa-X               ║")
    print("  ╚══════════════════════════════════════════╝")
    print()
    print(f"  LLM Provider:  {settings.LLM_PROVIDER}")
    print(f"  Model:         {settings.LLM_MODEL}")
    print(f"  API Key Set:   {'Yes' if settings.active_api_key else 'NO — Set GROQ_API_KEY'}")
    print()
    print(f"  🌐 Customer:   http://localhost:{settings.PORT}")
    print(f"  🔐 Admin:      http://localhost:{settings.PORT}/#/login")
    print(f"  📋 KDS:        http://localhost:{settings.PORT}/#/kds")
    print()
    app.run(host=settings.HOST, port=settings.PORT, debug=settings.DEBUG)

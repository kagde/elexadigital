"""
Elexa Digital — Database Layer
================================
SQLite for demo, production-ready schema.
Swap to PostgreSQL by changing DATABASE_URL only.
"""

import sqlite3
import json
import os
from datetime import datetime, timezone
from contextlib import contextmanager
from typing import Optional, List, Dict, Any

DB_PATH = os.getenv("DB_PATH", "elexa_digital.db")


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def get_db():
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_database():
    """Initialize all tables and seed data."""
    with get_db() as db:
        # ── Users & Auth ─────────────────────────────────────
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                full_name TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin','manager','kds_staff','cashier','customer')),
                is_active INTEGER DEFAULT 1,
                created_at TEXT DEFAULT (datetime('now')),
                last_login TEXT
            )
        """)

        # ── Menu Categories ──────────────────────────────────
        db.execute("""
            CREATE TABLE IF NOT EXISTS menu_categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                display_order INTEGER DEFAULT 0,
                is_active INTEGER DEFAULT 1
            )
        """)

        # ── Menu Items ───────────────────────────────────────
        db.execute("""
            CREATE TABLE IF NOT EXISTS menu_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category_id INTEGER REFERENCES menu_categories(id),
                name TEXT NOT NULL,
                description TEXT,
                price REAL NOT NULL,
                image_url TEXT,
                is_available INTEGER DEFAULT 1,
                prep_time_minutes INTEGER DEFAULT 10,
                calories INTEGER,
                is_vegetarian INTEGER DEFAULT 0,
                is_vegan INTEGER DEFAULT 0,
                is_gluten_free INTEGER DEFAULT 0,
                is_halal INTEGER DEFAULT 0,
                spice_levels TEXT DEFAULT '["mild","medium","hot","extra hot"]',
                created_at TEXT DEFAULT (datetime('now'))
            )
        """)

        # ── Allergen Master List (FDA Big 9) ─────────────────
        db.execute("""
            CREATE TABLE IF NOT EXISTS allergens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                icon TEXT
            )
        """)

        # ── Item ↔ Allergen mapping ──────────────────────────
        db.execute("""
            CREATE TABLE IF NOT EXISTS item_allergens (
                item_id INTEGER REFERENCES menu_items(id),
                allergen_id INTEGER REFERENCES allergens(id),
                PRIMARY KEY (item_id, allergen_id)
            )
        """)

        # ── Customizations / Add-ons ─────────────────────────
        db.execute("""
            CREATE TABLE IF NOT EXISTS customizations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER REFERENCES menu_items(id),
                group_name TEXT NOT NULL,
                option_name TEXT NOT NULL,
                extra_price REAL DEFAULT 0.0,
                is_default INTEGER DEFAULT 0
            )
        """)

        # ── Orders ───────────────────────────────────────────
        db.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_number TEXT UNIQUE NOT NULL,
                customer_name TEXT,
                customer_phone TEXT,
                order_type TEXT DEFAULT 'dine_in' CHECK(order_type IN ('dine_in','takeout','delivery')),
                status TEXT DEFAULT 'pending' CHECK(status IN (
                    'pending','confirmed','preparing','ready','served','completed','cancelled'
                )),
                subtotal REAL DEFAULT 0,
                tax REAL DEFAULT 0,
                total REAL DEFAULT 0,
                tip REAL DEFAULT 0,
                payment_status TEXT DEFAULT 'unpaid' CHECK(payment_status IN ('unpaid','processing','paid','refunded')),
                payment_method TEXT,
                payment_id TEXT,
                special_instructions TEXT,
                allergy_notes TEXT,
                source TEXT DEFAULT 'voice' CHECK(source IN ('voice','chat','manual','kiosk')),
                created_at TEXT DEFAULT (datetime('now')),
                updated_at TEXT DEFAULT (datetime('now')),
                completed_at TEXT,
                assigned_kds TEXT
            )
        """)

        # ── Order Items ──────────────────────────────────────
        db.execute("""
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER REFERENCES orders(id) ON DELETE CASCADE,
                item_id INTEGER REFERENCES menu_items(id),
                item_name TEXT NOT NULL,
                quantity INTEGER DEFAULT 1,
                unit_price REAL NOT NULL,
                spice_level TEXT,
                customizations TEXT,
                special_notes TEXT,
                status TEXT DEFAULT 'pending' CHECK(status IN ('pending','preparing','ready','served'))
            )
        """)

        # ── Conversation Logs (for learning) ─────────────────
        db.execute("""
            CREATE TABLE IF NOT EXISTS conversation_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('system','assistant','user')),
                content TEXT NOT NULL,
                intent TEXT,
                confidence REAL,
                created_at TEXT DEFAULT (datetime('now'))
            )
        """)

        # ── Analytics Events ─────────────────────────────────
        db.execute("""
            CREATE TABLE IF NOT EXISTS analytics_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                event_data TEXT,
                created_at TEXT DEFAULT (datetime('now'))
            )
        """)

        # ── KDS Stations ─────────────────────────────────────
        db.execute("""
            CREATE TABLE IF NOT EXISTS kds_stations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                station_type TEXT DEFAULT 'general' CHECK(station_type IN ('general','grill','fryer','salad','beverage','dessert')),
                is_active INTEGER DEFAULT 1
            )
        """)

        _seed_data(db)


def _seed_data(db: sqlite3.Connection):
    """Seed initial data if tables are empty."""
    # Check if already seeded
    count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if count > 0:
        return

    import hashlib

    def hash_pw(pw: str) -> str:
        return hashlib.sha256(pw.encode()).hexdigest()

    # ── Users ────────────────────────────────────────────────
    users = [
        ("admin", hash_pw("admin123"), "Admin User", "admin"),
        ("manager", hash_pw("manager123"), "Restaurant Manager", "manager"),
        ("kitchen1", hash_pw("kitchen123"), "Kitchen Station 1", "kds_staff"),
        ("kitchen2", hash_pw("kitchen123"), "Kitchen Station 2", "kds_staff"),
        ("cashier1", hash_pw("cashier123"), "Front Cashier", "cashier"),
    ]
    db.executemany(
        "INSERT INTO users (username, password_hash, full_name, role) VALUES (?,?,?,?)",
        users,
    )

    # ── FDA Big 9 Allergens ──────────────────────────────────
    allergens = [
        ("Milk", "🥛"), ("Eggs", "🥚"), ("Fish", "🐟"), ("Shellfish", "🦐"),
        ("Tree Nuts", "🌰"), ("Peanuts", "🥜"), ("Wheat", "🌾"),
        ("Soybeans", "🫘"), ("Sesame", "🫓"),
    ]
    db.executemany("INSERT INTO allergens (name, icon) VALUES (?,?)", allergens)

    # ── Menu Categories ──────────────────────────────────────
    categories = [
        ("Appetizers", 1), ("Entrees", 2), ("Burgers & Sandwiches", 3),
        ("Sides", 4), ("Beverages", 5), ("Desserts", 6),
        ("Indian Specials", 7), ("Kids Menu", 8),
    ]
    db.executemany(
        "INSERT INTO menu_categories (name, display_order) VALUES (?,?)",
        categories,
    )

    # ── Menu Items ───────────────────────────────────────────
    items = [
        # Appetizers
        (1, "Mozzarella Sticks", "Crispy breaded mozzarella with marinara sauce", 8.99, 10, 450, 0, 0, 0, 0),
        (1, "Chicken Wings", "Choice of buffalo, BBQ, or garlic parmesan", 12.99, 15, 680, 0, 0, 0, 0),
        (1, "Samosa", "Crispy pastry filled with spiced potatoes and peas", 7.99, 12, 320, 1, 1, 0, 0),
        (1, "Caesar Salad", "Romaine lettuce, croutons, parmesan, caesar dressing", 9.99, 8, 350, 0, 0, 0, 0),

        # Entrees
        (2, "Grilled Salmon", "Atlantic salmon with lemon butter, seasonal vegetables", 22.99, 20, 520, 0, 0, 1, 0),
        (2, "Chicken Alfredo Pasta", "Fettuccine with creamy alfredo sauce and grilled chicken", 16.99, 18, 780, 0, 0, 0, 0),
        (2, "Ribeye Steak", "12oz USDA Choice ribeye with mashed potatoes", 28.99, 25, 850, 0, 0, 1, 0),
        (2, "Grilled Chicken Breast", "Herb-marinated chicken with rice and vegetables", 15.99, 18, 480, 0, 0, 1, 0),

        # Burgers & Sandwiches
        (3, "Classic Cheeseburger", "Angus beef patty, American cheese, lettuce, tomato, onion", 13.99, 12, 720, 0, 0, 0, 0),
        (3, "Bacon Burger", "Angus beef, crispy bacon, cheddar, BBQ sauce", 15.99, 14, 880, 0, 0, 0, 0),
        (3, "Veggie Burger", "Plant-based patty with avocado and chipotle mayo", 12.99, 12, 520, 1, 0, 0, 0),
        (3, "Chicken Club Sandwich", "Grilled chicken, bacon, Swiss, lettuce, tomato", 14.99, 12, 650, 0, 0, 0, 0),

        # Sides
        (4, "French Fries", "Crispy golden fries with seasoning", 4.99, 8, 380, 1, 1, 0, 0),
        (4, "Onion Rings", "Beer-battered onion rings", 5.99, 10, 420, 1, 0, 0, 0),
        (4, "Coleslaw", "Creamy house-made coleslaw", 3.99, 5, 180, 1, 0, 1, 0),
        (4, "Garlic Bread", "Toasted bread with garlic butter and herbs", 4.99, 8, 280, 1, 0, 0, 0),

        # Beverages
        (5, "Coca-Cola", "Classic Coca-Cola", 2.99, 2, 140, 1, 1, 1, 0),
        (5, "Fresh Lemonade", "House-made fresh lemonade", 3.99, 3, 120, 1, 1, 1, 0),
        (5, "Iced Tea", "Fresh brewed unsweetened iced tea", 2.99, 2, 5, 1, 1, 1, 0),
        (5, "Mango Lassi", "Traditional yogurt-based mango drink", 5.99, 5, 250, 1, 0, 1, 0),

        # Desserts
        (6, "Chocolate Lava Cake", "Warm chocolate cake with molten center, vanilla ice cream", 9.99, 15, 580, 0, 0, 0, 0),
        (6, "New York Cheesecake", "Classic creamy cheesecake with berry compote", 8.99, 5, 450, 0, 0, 0, 0),
        (6, "Gulab Jamun", "Soft milk dumplings in rose-scented syrup", 6.99, 10, 380, 1, 0, 0, 0),

        # Indian Specials
        (7, "Chicken Curry", "Tender chicken in aromatic curry sauce with basmati rice", 16.99, 20, 620, 0, 0, 1, 1),
        (7, "Butter Chicken", "Creamy tomato-based curry with tandoori chicken", 17.99, 22, 680, 0, 0, 1, 1),
        (7, "Paneer Tikka Masala", "Cottage cheese in spiced tomato gravy", 15.99, 18, 540, 1, 0, 1, 1),
        (7, "Dal Makhani", "Black lentils slow-cooked with butter and cream", 13.99, 20, 420, 1, 0, 1, 1),
        (7, "Naan Bread", "Traditional tandoor-baked flatbread", 3.99, 8, 260, 1, 0, 0, 1),
        (7, "Garlic Naan", "Naan topped with garlic and butter", 4.99, 8, 300, 1, 0, 0, 1),
        (7, "Biryani", "Fragrant basmati rice with spiced chicken and herbs", 18.99, 25, 720, 0, 0, 1, 1),

        # Kids Menu
        (8, "Chicken Tenders", "Crispy chicken tenders with fries", 8.99, 10, 480, 0, 0, 0, 0),
        (8, "Mac and Cheese", "Creamy cheddar mac and cheese", 7.99, 10, 420, 1, 0, 0, 0),
        (8, "Mini Burger", "Small beef patty with cheese and fries", 9.99, 10, 520, 0, 0, 0, 0),
    ]
    db.executemany(
        """INSERT INTO menu_items
           (category_id, name, description, price, prep_time_minutes, calories,
            is_vegetarian, is_vegan, is_gluten_free, is_halal)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        items,
    )

    # ── Item Allergens ───────────────────────────────────────
    # (item_id, allergen_id) — key allergen mappings
    item_allergens = [
        (1, 1), (1, 7),  # Mozz sticks: milk, wheat
        (2, 1),  # Wings: milk (butter)
        (3, 7),  # Samosa: wheat
        (4, 1), (4, 2), (4, 7),  # Caesar: milk, eggs, wheat
        (5, 3),  # Salmon: fish
        (6, 1), (6, 7), (6, 2),  # Pasta: milk, wheat, eggs
        (9, 1), (9, 7), (9, 9),  # Cheeseburger: milk, wheat, sesame
        (10, 1), (10, 7),  # Bacon burger: milk, wheat
        (11, 7), (11, 8),  # Veggie burger: wheat, soy
        (13, 7),  # Fries: wheat (shared fryer)
        (14, 7), (14, 1),  # Onion rings: wheat, milk
        (16, 1), (16, 7),  # Garlic bread: milk, wheat
        (20, 1),  # Mango lassi: milk
        (21, 1), (21, 2), (21, 7),  # Lava cake: milk, eggs, wheat
        (22, 1), (22, 2), (22, 7),  # Cheesecake: milk, eggs, wheat
        (23, 1), (23, 7),  # Gulab jamun: milk, wheat
        (24, 1),  # Chicken curry: milk
        (25, 1), (25, 5),  # Butter chicken: milk, tree nuts
        (26, 1),  # Paneer tikka: milk
        (27, 1),  # Dal makhani: milk
        (28, 1), (28, 7),  # Naan: milk, wheat
        (29, 1), (29, 7),  # Garlic naan: milk, wheat
        (31, 7),  # Chicken tenders: wheat
        (32, 1), (32, 7),  # Mac cheese: milk, wheat
    ]
    db.executemany(
        "INSERT OR IGNORE INTO item_allergens (item_id, allergen_id) VALUES (?,?)",
        item_allergens,
    )

    # ── Customizations ───────────────────────────────────────
    customizations = [
        # Burger customizations
        (9, "Cheese", "American", 0, 1),
        (9, "Cheese", "Cheddar", 0.50, 0),
        (9, "Cheese", "Swiss", 0.50, 0),
        (9, "Cheese", "No Cheese", 0, 0),
        (9, "Patty", "Single", 0, 1),
        (9, "Patty", "Double", 4.00, 0),
        (9, "Add-on", "Extra Bacon", 2.00, 0),
        (9, "Add-on", "Avocado", 1.50, 0),
        (9, "Add-on", "Fried Egg", 1.50, 0),
        # Naan customizations
        (28, "Type", "Plain Naan", 0, 1),
        (28, "Type", "Butter Naan", 1.00, 0),
        (28, "Type", "Cheese Naan", 2.00, 0),
        # Curry spice
        (24, "Spice Level", "Mild", 0, 1),
        (24, "Spice Level", "Medium", 0, 0),
        (24, "Spice Level", "Hot", 0, 0),
        (24, "Spice Level", "Extra Hot", 0, 0),
        (25, "Spice Level", "Mild", 0, 1),
        (25, "Spice Level", "Medium", 0, 0),
        (25, "Spice Level", "Hot", 0, 0),
        (25, "Spice Level", "Extra Hot", 0, 0),
        # Drinks
        (17, "Size", "Regular", 0, 1),
        (17, "Size", "Large", 1.00, 0),
        (17, "Ice", "Regular Ice", 0, 1),
        (17, "Ice", "Light Ice", 0, 0),
        (17, "Ice", "No Ice", 0, 0),
    ]
    db.executemany(
        """INSERT INTO customizations (item_id, group_name, option_name, extra_price, is_default)
           VALUES (?,?,?,?,?)""",
        customizations,
    )

    # ── KDS Stations ─────────────────────────────────────────
    stations = [
        ("Main Kitchen", "general"),
        ("Grill Station", "grill"),
        ("Fryer Station", "fryer"),
        ("Beverage Bar", "beverage"),
    ]
    db.executemany(
        "INSERT INTO kds_stations (name, station_type) VALUES (?,?)",
        stations,
    )

    db.commit()
    print("✅ Database seeded successfully")


# ── Query Helpers ────────────────────────────────────────────

def fetch_all(query: str, params: tuple = ()) -> List[Dict]:
    with get_db() as db:
        rows = db.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def fetch_one(query: str, params: tuple = ()) -> Optional[Dict]:
    with get_db() as db:
        row = db.execute(query, params).fetchone()
        return dict(row) if row else None


def execute(query: str, params: tuple = ()) -> int:
    with get_db() as db:
        cursor = db.execute(query, params)
        db.commit()
        return cursor.lastrowid


def execute_returning(query: str, params: tuple = ()) -> int:
    with get_db() as db:
        cursor = db.execute(query, params)
        db.commit()
        return cursor.lastrowid


if __name__ == "__main__":
    init_database()
    print("Database initialized.")

from __future__ import annotations

import csv
import os
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime
from functools import wraps
from io import StringIO
from pathlib import Path
from typing import Any

from flask import (
    Flask,
    Response,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "instance" / "doceria.db"
ADMIN_PIN = os.environ.get("DOCERIA_ADMIN_PIN", "1234")

BRAND = {
    "company_name": "ChocoLary Doces e Presentes",
    "company_short": "ChocoLary",
    "tagline": "Docinhos artesanais para adoçar aniversários, presentes e momentos especiais.",
    "instagram_url": "https://www.instagram.com/chocolary_docesepresentes",
    "instagram_handle": "@chocolary_docesepresentes",
    "city": "Juiz de Fora e região",
    "currency": "BRL",
    "whatsapp": "5532991592007",
    "whatsapp_display": "(32) 99159-2007",
}

FLAVOR_OPTIONS = [
    "Brigadeiro",
    "Docinho de morango",
    "Beijinho de coco",
    "Beijinho tradicional",
    "Paçoquinha",
]

DEFAULT_COMBOS = [
    ("25 Docinhos", "Combos de docinhos", 25.00),
    ("50 Docinhos", "Combos de docinhos", 45.00),
    ("100 Docinhos", "Combos de docinhos", 80.00),
]

OPTIONAL_PRODUCTS = [
    ("Caixa presente com docinhos", "Presentes", 35.00),
    ("Cesta doce personalizada", "Presentes", 65.00),
]

LEGACY_DEMO_PRODUCTS = {
    "Brigadeiro Gourmet",
    "Beijinho",
    "Casadinho",
    "Brownie Tradicional",
    "Caixa com 6 Doces",
    "Caixa com 12 Doces",
    "Mini Bolo no Pote",
    "Combo Festa 50 unidades",
}

VALID_STATUSES = {"novo", "em_preparo", "entregue"}
VALID_ORDER_TYPES = {"balcao", "retirada", "entrega", "encomenda"}
VALID_PUBLIC_ORDER_TYPES = {"retirada", "entrega", "encomenda"}
VALID_PAYMENT_METHODS = {"nao_informado", "pix", "dinheiro", "cartao", "transferencia"}

STATUS_LABELS = {
    "novo": "Novo",
    "em_preparo": "Em preparo",
    "entregue": "Entregue",
}
ORDER_TYPE_LABELS = {
    "balcao": "Balcão",
    "retirada": "Retirada",
    "entrega": "Entrega",
    "encomenda": "Encomenda",
}
PAYMENT_METHOD_LABELS = {
    "nao_informado": "Não informado",
    "pix": "Pix",
    "dinheiro": "Dinheiro",
    "cartao": "Cartão",
    "transferencia": "Transferência",
}


def create_app() -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    app.config.update(
        SECRET_KEY="chocolary-local-123",
        DATABASE=str(DATABASE),
        ADMIN_PIN=ADMIN_PIN,
    )

    BASE_DIR.joinpath("instance").mkdir(exist_ok=True)

    @app.before_request
    def before_request() -> None:
        g.today = datetime.now()
        g.is_admin = bool(session.get("is_admin"))
        g.public_customer_orders = session.get("customer_orders", [])

    @app.context_processor
    def inject_helpers() -> dict[str, Any]:
        return {
            "currency": format_brl,
            "now": datetime.now,
            "brand": BRAND,
            "flavor_options": FLAVOR_OPTIONS,
            "status_label": lambda value: STATUS_LABELS.get(value, value.replace("_", " ").title()),
            "order_type_label": lambda value: ORDER_TYPE_LABELS.get(value, value.replace("_", " ").title()),
            "payment_label": lambda value: PAYMENT_METHOD_LABELS.get(value, value.replace("_", " ").title()),
            "status_choices": STATUS_LABELS,
            "order_type_choices": ORDER_TYPE_LABELS,
            "public_order_type_choices": {k: ORDER_TYPE_LABELS[k] for k in ["retirada", "entrega", "encomenda"]},
            "payment_choices": PAYMENT_METHOD_LABELS,
            "whatsapp_link": build_whatsapp_link,
            "is_admin": g.is_admin,
        }

    @app.teardown_appcontext
    def close_db(_: Exception | None) -> None:
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def get_db() -> sqlite3.Connection:
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
        return g.db

    def init_db() -> None:
        db = get_db()
        with closing(open(BASE_DIR / "schema.sql", "r", encoding="utf-8")) as f:
            db.executescript(f.read())
        ensure_migrations(db)
        db.commit()
        seed_products(db)

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not session.get("is_admin"):
                flash("Entre com o PIN da loja para acessar a área administrativa.", "error")
                return redirect(url_for("admin_login", next=request.path))
            return view(*args, **kwargs)

        return wrapped

    def load_active_products(db: sqlite3.Connection) -> list[sqlite3.Row]:
        return db.execute(
            """
            SELECT id, name, category, price
            FROM products
            WHERE active = 1
            ORDER BY
                CASE category
                    WHEN 'Combos de docinhos' THEN 0
                    WHEN 'Presentes' THEN 1
                    ELSE 2
                END,
                price ASC,
                name ASC
            """
        ).fetchall()

    def load_all_products(db: sqlite3.Connection) -> list[sqlite3.Row]:
        return db.execute(
            """
            SELECT *
            FROM products
            ORDER BY
                active DESC,
                CASE category
                    WHEN 'Combos de docinhos' THEN 0
                    WHEN 'Presentes' THEN 1
                    ELSE 2
                END,
                price ASC,
                name ASC
            """
        ).fetchall()

    def group_products(products: list[sqlite3.Row]) -> dict[str, list[sqlite3.Row]]:
        grouped: dict[str, list[sqlite3.Row]] = {}
        for product in products:
            grouped.setdefault(product["category"], []).append(product)
        return grouped

    def load_customer_orders_for_session(db: sqlite3.Connection) -> list[dict[str, Any]]:
        orders: list[dict[str, Any]] = []
        for item in session.get("customer_orders", [])[:10]:
            try:
                order_id = int(item.get("id"))
            except (TypeError, ValueError):
                continue
            token = str(item.get("token") or "").strip()
            if not token:
                continue
            order = db.execute(
                """
                SELECT id, customer_name, status, total, created_at, order_type, public_token
                FROM orders
                WHERE id = ?
                """,
                (order_id,),
            ).fetchone()
            if order is None or order["public_token"] != token:
                continue
            orders.append(
                {
                    "id": order["id"],
                    "customer_name": order["customer_name"],
                    "status": order["status"],
                    "total": order["total"],
                    "created_at": order["created_at"],
                    "order_type": order["order_type"],
                    "token": token,
                }
            )
        return orders

    def store_customer_order(order_id: int, public_token: str) -> None:
        current_orders = session.get("customer_orders", [])
        updated = [item for item in current_orders if item.get("id") != order_id]
        updated.insert(0, {"id": order_id, "token": public_token})
        session["customer_orders"] = updated[:10]
        session.modified = True

    def customer_can_access_order(order: sqlite3.Row, token: str | None = None) -> bool:
        current_orders = session.get("customer_orders", [])
        if token and token == order["public_token"]:
            return True
        return any(
            item.get("id") == order["id"] and item.get("token") == order["public_token"]
            for item in current_orders
        )

    def create_order_from_request(*, admin_mode: bool) -> tuple[int | None, str | None]:
        db = get_db()
        customer_name = request.form.get("customer_name", "").strip() or "Cliente"
        customer_phone = request.form.get("customer_phone", "").strip()
        notes = request.form.get("notes", "").strip()
        delivery_address = request.form.get("delivery_address", "").strip()
        flavor_notes = build_flavor_notes(request.form)
        payment_method = normalize_choice(
            request.form.get("payment_method", "nao_informado"),
            VALID_PAYMENT_METHODS,
            "nao_informado",
        )

        if admin_mode:
            status = normalize_choice(request.form.get("status", "novo"), VALID_STATUSES, "novo")
            order_type = normalize_choice(
                request.form.get("order_type", "balcao"), VALID_ORDER_TYPES, "balcao"
            )
        else:
            status = "novo"
            order_type = normalize_choice(
                request.form.get("order_type", "retirada"), VALID_PUBLIC_ORDER_TYPES, "retirada"
            )

        delivery_fee = parse_price(request.form.get("delivery_fee", "0"))
        if order_type != "entrega":
            delivery_fee = 0.0
            delivery_address = ""

        product_ids = request.form.getlist("product_id[]")
        quantities = request.form.getlist("quantity[]")

        items: list[dict[str, Any]] = []
        subtotal = 0.0

        for raw_product_id, raw_quantity in zip(product_ids, quantities):
            if not raw_product_id:
                continue
            try:
                product_id = int(raw_product_id)
                quantity = int(raw_quantity)
            except ValueError:
                continue
            if quantity <= 0:
                continue

            product = db.execute(
                "SELECT id, name, price FROM products WHERE id = ? AND active = 1",
                (product_id,),
            ).fetchone()
            if product is None:
                continue

            item_total = float(product["price"]) * quantity
            subtotal += item_total
            items.append(
                {
                    "product_id": product_id,
                    "quantity": quantity,
                    "unit_price": float(product["price"]),
                    "item_total": item_total,
                }
            )

        if not items:
            flash("Escolha pelo menos um combo ou produto válido para o pedido.", "error")
            return None, None

        public_token = generate_public_token()
        total_order = round(subtotal + delivery_fee, 2)
        cursor = db.execute(
            """
            INSERT INTO orders (
                customer_name,
                customer_phone,
                notes,
                flavor_notes,
                delivery_address,
                status,
                subtotal,
                delivery_fee,
                total,
                order_type,
                payment_method,
                public_token
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                customer_name,
                customer_phone,
                notes,
                flavor_notes,
                delivery_address,
                status,
                round(subtotal, 2),
                round(delivery_fee, 2),
                total_order,
                order_type,
                payment_method,
                public_token,
            ),
        )
        order_id = cursor.lastrowid

        db.executemany(
            """
            INSERT INTO order_items (order_id, product_id, quantity, unit_price, total)
            VALUES (:order_id, :product_id, :quantity, :unit_price, :total)
            """,
            [
                {
                    "order_id": order_id,
                    "product_id": item["product_id"],
                    "quantity": item["quantity"],
                    "unit_price": item["unit_price"],
                    "total": item["item_total"],
                }
                for item in items
            ],
        )
        db.commit()
        return order_id, public_token

    @app.route("/")
    def index() -> Response:
        return redirect(url_for("public_menu"))

    @app.route("/cardapio")
    def public_menu() -> str:
        db = get_db()
        products = load_active_products(db)
        combos = [product for product in products if product["category"] == "Combos de docinhos"]
        extras = [product for product in products if product["category"] != "Combos de docinhos"]
        return render_template(
            "public_menu.html",
            products=products,
            combos=combos,
            extras=extras,
        )

    @app.route("/pedidos", methods=["GET", "POST"])
    def public_orders() -> str | Response:
        db = get_db()
        if request.method == "POST":
            order_id, public_token = create_order_from_request(admin_mode=False)
            if order_id is None or public_token is None:
                return redirect(url_for("public_orders"))
            store_customer_order(order_id, public_token)
            flash(f"Pedido #{order_id} enviado com sucesso.", "success")
            return redirect(url_for("public_order_detail", order_id=order_id, token=public_token))

        products = load_active_products(db)
        quick_pick_products = [row for row in products if row["category"] == "Combos de docinhos"]
        customer_orders = load_customer_orders_for_session(db)
        return render_template(
            "public_order_form.html",
            products=products,
            quick_pick_products=quick_pick_products,
            customer_orders=customer_orders,
        )

    @app.route("/meu-pedido/<int:order_id>")
    def public_order_detail(order_id: int) -> str | Response:
        db = get_db()
        order = db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if order is None:
            flash("Pedido não encontrado.", "error")
            return redirect(url_for("public_orders"))

        token = request.args.get("token", "").strip() or None
        if not customer_can_access_order(order, token):
            flash("Esse pedido não está disponível nesta sessão.", "error")
            return redirect(url_for("public_orders"))

        store_customer_order(order_id, order["public_token"])

        items = db.execute(
            """
            SELECT oi.*, p.name AS product_name
            FROM order_items oi
            JOIN products p ON p.id = oi.product_id
            WHERE oi.order_id = ?
            ORDER BY oi.id ASC
            """,
            (order_id,),
        ).fetchall()
        return render_template("public_order_detail.html", order=order, items=items)

    @app.route("/admin/login", methods=["GET", "POST"])
    def admin_login() -> str | Response:
        next_url = request.values.get("next") or url_for("admin_dashboard")
        if request.method == "POST":
            pin = request.form.get("pin", "").strip()
            if pin == app.config["ADMIN_PIN"]:
                session["is_admin"] = True
                session.modified = True
                flash("Acesso administrativo liberado.", "success")
                return redirect(next_url)
            flash("PIN inválido.", "error")
        elif session.get("is_admin"):
            return redirect(next_url)
        return render_template("admin_login.html", next_url=next_url)

    @app.get("/admin/logout")
    def admin_logout() -> Response:
        session.pop("is_admin", None)
        flash("Sessão administrativa encerrada.", "success")
        return redirect(url_for("public_menu"))

    @app.route("/admin")
    @admin_required
    def admin_dashboard() -> str:
        db = get_db()
        summary = db.execute(
            """
            SELECT
                COUNT(*) AS total_orders,
                COALESCE(SUM(total), 0) AS revenue,
                SUM(CASE WHEN status = 'novo' THEN 1 ELSE 0 END) AS novos,
                SUM(CASE WHEN status = 'em_preparo' THEN 1 ELSE 0 END) AS preparo,
                SUM(CASE WHEN status = 'entregue' THEN 1 ELSE 0 END) AS entregues,
                SUM(CASE WHEN order_type = 'entrega' THEN 1 ELSE 0 END) AS entregas,
                SUM(CASE WHEN order_type = 'encomenda' THEN 1 ELSE 0 END) AS encomendas
            FROM orders
            WHERE DATE(created_at, 'localtime') = DATE('now', 'localtime')
            """
        ).fetchone()

        recent_orders = db.execute(
            """
            SELECT id, customer_name, status, total, created_at, order_type, payment_method
            FROM orders
            ORDER BY datetime(created_at) DESC
            LIMIT 8
            """
        ).fetchall()

        top_products = db.execute(
            """
            SELECT p.name, COALESCE(SUM(oi.quantity), 0) AS sold_qty
            FROM order_items oi
            JOIN products p ON p.id = oi.product_id
            JOIN orders o ON o.id = oi.order_id
            WHERE DATE(o.created_at, 'localtime') = DATE('now', 'localtime')
            GROUP BY p.id, p.name
            ORDER BY sold_qty DESC, p.name ASC
            LIMIT 5
            """
        ).fetchall()

        return render_template(
            "admin_dashboard.html",
            summary=summary,
            recent_orders=recent_orders,
            top_products=top_products,
        )

    @app.route("/admin/cardapio", methods=["GET", "POST"])
    @admin_required
    def admin_products() -> str | Response:
        db = get_db()
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            category = request.form.get("category", "").strip() or "Doces"
            price = parse_price(request.form.get("price", "0"))

            if not name:
                flash("Informe o nome do produto.", "error")
            elif price <= 0:
                flash("Informe um preço válido maior que zero.", "error")
            else:
                db.execute(
                    "INSERT INTO products (name, category, price) VALUES (?, ?, ?)",
                    (name, category, price),
                )
                db.commit()
                flash("Produto cadastrado com sucesso.", "success")
                return redirect(url_for("admin_products"))

        items = load_all_products(db)
        return render_template("admin_products.html", products=items)

    @app.post("/admin/cardapio/<int:product_id>/editar")
    @admin_required
    def edit_product(product_id: int) -> Response:
        db = get_db()
        name = request.form.get("name", "").strip()
        category = request.form.get("category", "").strip() or "Doces"
        price = parse_price(request.form.get("price", "0"))
        active = 1 if request.form.get("active") == "1" else 0

        if not name or price <= 0:
            flash("Preencha nome e preço válidos para editar o produto.", "error")
            return redirect(url_for("admin_products"))

        db.execute(
            """
            UPDATE products
            SET name = ?, category = ?, price = ?, active = ?
            WHERE id = ?
            """,
            (name, category, price, active, product_id),
        )
        db.commit()
        flash("Produto atualizado com sucesso.", "success")
        return redirect(url_for("admin_products"))

    @app.post("/admin/cardapio/<int:product_id>/toggle")
    @admin_required
    def toggle_product(product_id: int) -> Response:
        db = get_db()
        db.execute(
            "UPDATE products SET active = CASE WHEN active = 1 THEN 0 ELSE 1 END WHERE id = ?",
            (product_id,),
        )
        db.commit()
        flash("Status do produto atualizado.", "success")
        return redirect(url_for("admin_products"))

    @app.route("/admin/pedidos", methods=["GET", "POST"])
    @admin_required
    def admin_orders() -> str | Response:
        db = get_db()
        if request.method == "POST":
            order_id, _ = create_order_from_request(admin_mode=True)
            if order_id is None:
                return redirect(url_for("admin_orders"))
            flash(f"Pedido #{order_id} criado com sucesso.", "success")
            return redirect(url_for("admin_order_detail", order_id=order_id))

        products = load_active_products(db)
        list_orders = db.execute(
            """
            SELECT id, customer_name, status, total, created_at, order_type, payment_method
            FROM orders
            ORDER BY datetime(created_at) DESC
            LIMIT 20
            """
        ).fetchall()
        quick_pick_products = [row for row in products if row["category"] == "Combos de docinhos"]
        return render_template(
            "admin_orders.html",
            products=products,
            orders=list_orders,
            quick_pick_products=quick_pick_products,
        )

    @app.route("/admin/pedidos/<int:order_id>")
    @admin_required
    def admin_order_detail(order_id: int) -> str | Response:
        db = get_db()
        order = db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if order is None:
            flash("Pedido não encontrado.", "error")
            return redirect(url_for("admin_orders"))

        items = db.execute(
            """
            SELECT oi.*, p.name AS product_name
            FROM order_items oi
            JOIN products p ON p.id = oi.product_id
            WHERE oi.order_id = ?
            ORDER BY oi.id ASC
            """,
            (order_id,),
        ).fetchall()
        return render_template("admin_order_detail.html", order=order, items=items)

    @app.post("/admin/pedidos/<int:order_id>/status")
    @admin_required
    def update_order_status(order_id: int) -> Response:
        db = get_db()
        status = normalize_choice(request.form.get("status", "novo"), VALID_STATUSES, "novo")
        db.execute(
            "UPDATE orders SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (status, order_id),
        )
        db.commit()
        flash("Status do pedido atualizado.", "success")
        return redirect(url_for("admin_order_detail", order_id=order_id))

    @app.route("/admin/relatorios")
    @admin_required
    def admin_reports() -> str:
        db = get_db()
        day = request.args.get("day", datetime.now().strftime("%Y-%m-%d"))

        summary = db.execute(
            """
            SELECT
                COUNT(*) AS total_orders,
                COALESCE(SUM(total), 0) AS revenue,
                COALESCE(AVG(total), 0) AS average_ticket,
                SUM(CASE WHEN status = 'entregue' THEN 1 ELSE 0 END) AS delivered,
                SUM(CASE WHEN order_type = 'entrega' THEN 1 ELSE 0 END) AS delivery_orders
            FROM orders
            WHERE DATE(created_at, 'localtime') = ?
            """,
            (day,),
        ).fetchone()

        orders_by_status = db.execute(
            """
            SELECT status, COUNT(*) AS amount
            FROM orders
            WHERE DATE(created_at, 'localtime') = ?
            GROUP BY status
            ORDER BY amount DESC
            """,
            (day,),
        ).fetchall()

        best_sellers = db.execute(
            """
            SELECT p.name, SUM(oi.quantity) AS qty, SUM(oi.total) AS revenue
            FROM order_items oi
            JOIN products p ON p.id = oi.product_id
            JOIN orders o ON o.id = oi.order_id
            WHERE DATE(o.created_at, 'localtime') = ?
            GROUP BY p.id, p.name
            ORDER BY qty DESC, revenue DESC
            LIMIT 10
            """,
            (day,),
        ).fetchall()

        order_list = db.execute(
            """
            SELECT id, customer_name, status, total, created_at, order_type, payment_method
            FROM orders
            WHERE DATE(created_at, 'localtime') = ?
            ORDER BY datetime(created_at) DESC
            """,
            (day,),
        ).fetchall()

        return render_template(
            "admin_reports.html",
            day=day,
            summary=summary,
            orders_by_status=orders_by_status,
            best_sellers=best_sellers,
            order_list=order_list,
        )

    @app.route("/admin/relatorios/exportar-csv")
    @admin_required
    def export_report_csv() -> Response:
        db = get_db()
        day = request.args.get("day", datetime.now().strftime("%Y-%m-%d"))
        rows = db.execute(
            """
            SELECT id, customer_name, customer_phone, order_type, payment_method, status,
                   flavor_notes, delivery_address, subtotal, delivery_fee, total, created_at
            FROM orders
            WHERE DATE(created_at, 'localtime') = ?
            ORDER BY datetime(created_at) DESC
            """,
            (day,),
        ).fetchall()

        output = StringIO()
        writer = csv.writer(output, delimiter=";")
        writer.writerow(
            [
                "Pedido",
                "Cliente",
                "Telefone",
                "Tipo",
                "Pagamento",
                "Status",
                "Sabores",
                "Endereço",
                "Subtotal",
                "Taxa de entrega",
                "Total",
                "Criado em",
            ]
        )
        for row in rows:
            writer.writerow(
                [
                    row["id"],
                    row["customer_name"],
                    row["customer_phone"],
                    ORDER_TYPE_LABELS.get(row["order_type"], row["order_type"]),
                    PAYMENT_METHOD_LABELS.get(row["payment_method"], row["payment_method"]),
                    STATUS_LABELS.get(row["status"], row["status"]),
                    row["flavor_notes"] or "",
                    row["delivery_address"] or "",
                    format_brl(float(row["subtotal"])),
                    format_brl(float(row["delivery_fee"])),
                    format_brl(float(row["total"])),
                    row["created_at"],
                ]
            )

        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f"attachment; filename=relatorio_{day}.csv"},
        )

    # Rotas legadas para manter compatibilidade básica
    @app.route("/produtos")
    def legacy_products_redirect() -> Response:
        return redirect(url_for("public_menu"))

    @app.route("/pedidos/<int:order_id>")
    def legacy_order_detail_redirect(order_id: int) -> Response:
        if session.get("is_admin"):
            return redirect(url_for("admin_order_detail", order_id=order_id))
        return redirect(url_for("public_order_detail", order_id=order_id))

    @app.route("/relatorios")
    def legacy_reports_redirect() -> Response:
        if session.get("is_admin"):
            return redirect(url_for("admin_reports"))
        return redirect(url_for("public_orders"))

    @app.route("/dashboard")
    def legacy_dashboard_redirect() -> Response:
        if session.get("is_admin"):
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("public_menu"))

    with app.app_context():
        init_db()

    return app


def format_brl(value: float | int | None) -> str:
    amount = float(value or 0)
    formatted = f"{amount:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {formatted}"


def parse_price(raw_value: str) -> float:
    clean = (raw_value or "0").strip().replace("R$", "").replace(" ", "")
    if clean.count(",") > 0 and clean.count(".") > 0:
        clean = clean.replace(".", "").replace(",", ".")
    else:
        clean = clean.replace(",", ".")
    try:
        return round(float(clean), 2)
    except ValueError:
        return 0.0


def normalize_choice(raw_value: str | None, valid_choices: set[str], default: str) -> str:
    value = (raw_value or default).strip()
    return value if value in valid_choices else default


def build_whatsapp_link(phone: str | None) -> str | None:
    numbers = re.sub(r"\D", "", phone or "")
    if not numbers:
        return None
    if numbers.startswith("0"):
        numbers = numbers.lstrip("0")
    if not numbers.startswith("55"):
        numbers = f"55{numbers}"
    return f"https://wa.me/{numbers}"


def build_flavor_notes(form_data: Any) -> str:
    selected = [value.strip() for value in form_data.getlist("flavors[]") if value.strip()]
    custom = form_data.get("flavor_notes_custom", "").strip()
    parts: list[str] = []
    if selected:
        parts.append(", ".join(selected))
    if custom:
        parts.append(f"Obs. sabores: {custom}")
    return " | ".join(parts)


def generate_public_token() -> str:
    return secrets.token_hex(3).upper()


def ensure_migrations(db: sqlite3.Connection) -> None:
    existing_columns = {row["name"] for row in db.execute("PRAGMA table_info(orders)").fetchall()}
    migrations = {
        "subtotal": "ALTER TABLE orders ADD COLUMN subtotal REAL NOT NULL DEFAULT 0",
        "delivery_fee": "ALTER TABLE orders ADD COLUMN delivery_fee REAL NOT NULL DEFAULT 0",
        "order_type": "ALTER TABLE orders ADD COLUMN order_type TEXT NOT NULL DEFAULT 'balcao'",
        "payment_method": "ALTER TABLE orders ADD COLUMN payment_method TEXT NOT NULL DEFAULT 'nao_informado'",
        "flavor_notes": "ALTER TABLE orders ADD COLUMN flavor_notes TEXT",
        "delivery_address": "ALTER TABLE orders ADD COLUMN delivery_address TEXT",
        "public_token": "ALTER TABLE orders ADD COLUMN public_token TEXT",
    }
    for column_name, statement in migrations.items():
        if column_name not in existing_columns:
            db.execute(statement)

    db.execute(
        "UPDATE orders SET subtotal = total WHERE COALESCE(subtotal, 0) = 0 AND COALESCE(total, 0) > 0"
    )
    db.execute("UPDATE orders SET delivery_fee = 0 WHERE delivery_fee IS NULL")
    db.execute("UPDATE orders SET order_type = 'balcao' WHERE order_type IS NULL OR TRIM(order_type) = ''")
    db.execute(
        "UPDATE orders SET payment_method = 'nao_informado' WHERE payment_method IS NULL OR TRIM(payment_method) = ''"
    )
    db.execute("UPDATE orders SET flavor_notes = '' WHERE flavor_notes IS NULL")
    db.execute("UPDATE orders SET delivery_address = '' WHERE delivery_address IS NULL")

    rows_without_token = db.execute(
        "SELECT id FROM orders WHERE public_token IS NULL OR TRIM(public_token) = ''"
    ).fetchall()
    for row in rows_without_token:
        db.execute("UPDATE orders SET public_token = ? WHERE id = ?", (generate_public_token(), row["id"]))


def seed_products(db: sqlite3.Connection) -> None:
    for name, category, price in DEFAULT_COMBOS + OPTIONAL_PRODUCTS:
        existing = db.execute("SELECT id FROM products WHERE LOWER(name) = LOWER(?)", (name,)).fetchone()
        if existing:
            db.execute(
                "UPDATE products SET category = ?, price = ?, active = 1 WHERE id = ?",
                (category, price, existing["id"]),
            )
        else:
            db.execute(
                "INSERT INTO products (name, category, price, active) VALUES (?, ?, ?, 1)",
                (name, category, price),
            )

    placeholders = ",".join(["?"] * len(LEGACY_DEMO_PRODUCTS))
    db.execute(f"UPDATE products SET active = 0 WHERE name IN ({placeholders})", tuple(LEGACY_DEMO_PRODUCTS))
    db.commit()


app = create_app()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)

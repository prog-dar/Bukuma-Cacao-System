"""Admin-only sale removal with password confirmation and a transactional audit."""
import hmac
import json
import secrets
from decimal import Decimal
from functools import wraps
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

AUDIT_SQL = '''CREATE TABLE IF NOT EXISTS sale_deletion_audit (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 order_id INT NOT NULL UNIQUE,
 admin_id INT NOT NULL,
 deleted_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 restore_stock TINYINT(1) NOT NULL,
 reason VARCHAR(250) NOT NULL,
 sale_snapshot LONGTEXT NOT NULL
) ENGINE=InnoDB'''


def delete_sale(conn, order_id, admin_id, password, restore, reason, move_stock):
    """Caller owns connection; all business writes commit or roll back together."""
    try:
        conn.begin()
        with conn.cursor() as cur:
            # Recheck role/password from the database at the time of deletion.
            cur.execute('SELECT role,password_hash FROM users WHERE id=%s FOR UPDATE', (admin_id,))
            admin = cur.fetchone()
            if not admin or admin['role'] != 'admin' or not check_password_hash(admin['password_hash'], password):
                raise ValueError('Incorrect admin password. Nothing was deleted.')
            cur.execute('SELECT * FROM orders WHERE id=%s FOR UPDATE', (order_id,))
            sale = cur.fetchone()
            if not sale or sale['status'] != 'completed':
                raise ValueError('This sale is unavailable or was already deleted.')
            cur.execute('SELECT * FROM order_items WHERE order_id=%s ORDER BY item_id,id FOR UPDATE', (order_id,))
            lines = cur.fetchall()
            quantities = {}
            for line in lines:
                qty = Decimal(str(line['qty']))
                if not qty.is_finite() or qty <= 0:
                    raise ValueError('Sale has invalid quantities. No changes made.')
                quantities[line['item_id']] = quantities.get(line['item_id'], Decimal(0)) + qty
            if restore:
                if not quantities:
                    raise ValueError('No sale items found to restore. No changes made.')
                for item_id in sorted(quantities):
                    cur.execute('SELECT id FROM items WHERE id=%s FOR UPDATE', (item_id,))
                    if not cur.fetchone():
                        raise ValueError('A product is missing. No changes made.')
                # Restore only when recorded stock deductions match the sale.
                cur.execute('SELECT item_id,SUM(change_qty) qty FROM stock_movements WHERE ref=%s AND reason=%s GROUP BY item_id', (f'order #{order_id}', 'sale'))
                deducted = {r['item_id']: -Decimal(str(r['qty'])) for r in cur.fetchall()}
                if deducted != quantities:
                    raise ValueError('Stock deductions do not match this sale. Review its stock history before deleting.')
            cur.execute('INSERT INTO sale_deletion_audit(order_id,admin_id,restore_stock,reason,sale_snapshot) VALUES(%s,%s,%s,%s,%s)',
                        (order_id,admin_id,int(restore),reason,json.dumps({'order':sale,'items':lines},default=str)))
            if restore:
                for item_id in sorted(quantities):
                    move_stock(conn,item_id,quantities[item_id],'deleted sale stock return',f'order #{order_id}',admin_id)
            cur.execute('DELETE FROM order_items WHERE order_id=%s',(order_id,))
            cur.execute('DELETE FROM orders WHERE id=%s',(order_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def register_admin_sales(app, db_connect, user_now, move_stock):
    if 'admin_sales' in app.blueprints:
        return
    bp = Blueprint('admin_sales', __name__)

    def admin_only(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            user = user_now()
            if not user:
                return redirect(url_for('login'))
            if user['role'] != 'admin':
                abort(403)
            return fn(*args, **kwargs)
        return wrapped

    def token():
        if 'delete_sale_csrf' not in session:
            session['delete_sale_csrf'] = secrets.token_urlsafe(32)
        return session['delete_sale_csrf']

    @bp.route('/admin/sales')
    @admin_only
    def sales():
        try: page = max(1,int(request.args.get('page','1')))
        except ValueError: page = 1
        conn = db_connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) n FROM orders WHERE status='completed'")
                pages = max(1,(cur.fetchone()['n']+24)//25)
                page = min(page,pages)
                cur.execute("SELECT id,customer_name,completed_at,payment_method,total FROM orders WHERE status='completed' ORDER BY completed_at DESC,id DESC LIMIT %s OFFSET %s",(25,(page-1)*25))
                rows = cur.fetchall()
            return render_template('admin_sales.html',sales=rows,page=page,pages=pages)
        finally:
            conn.close()

    @bp.route('/admin/sales/<int:order_id>/delete',methods=['GET','POST'])
    @admin_only
    def remove(order_id):
        if request.method == 'POST':
            expected = session.get('delete_sale_csrf','')
            actual = request.form.get('csrf_token','')
            if not expected or not hmac.compare_digest(expected,actual):
                abort(400,'Form expired. Refresh and try again.')
            reason = request.form.get('reason','').strip()
            restore = request.form.get('restore_stock')
            if not 3 <= len(reason) <= 250 or restore not in ('yes','no') or request.form.get('confirm_id') != str(order_id):
                flash('Enter a reason, choose the stock action, and type the sale number to confirm.','error')
                return redirect(url_for('admin_sales.remove',order_id=order_id))
            password = request.form.get('admin_password','')
            if not password or len(password)>1024:
                flash('Enter your current admin password.','error')
                return redirect(url_for('admin_sales.remove',order_id=order_id))
            conn = db_connect()
            try:
                # DDL is intentionally outside the sale transaction (MySQL implicit commit).
                with conn.cursor() as cur: cur.execute(AUDIT_SQL)
                conn.commit()
                delete_sale(conn,order_id,user_now()['id'],password,restore=='yes',reason,move_stock)
            except ValueError as exc:
                flash(str(exc),'error')
                return redirect(url_for('admin_sales.remove',order_id=order_id))
            finally:
                conn.close()
            flash(f'Sale #{order_id} deleted. '+('Items returned to stock.' if restore=='yes' else 'Stock unchanged.'))
            return redirect(url_for('admin_sales.sales'))
        conn = db_connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM orders WHERE id=%s AND status='completed'",(order_id,))
                sale = cur.fetchone()
                if not sale: abort(404)
                cur.execute('SELECT i.name,oi.qty,oi.price FROM order_items oi JOIN items i ON i.id=oi.item_id WHERE oi.order_id=%s',(order_id,))
                lines = cur.fetchall()
            return render_template('admin_sale_delete.html',sale=sale,lines=lines,delete_csrf=token())
        finally:
            conn.close()

    app.register_blueprint(bp)

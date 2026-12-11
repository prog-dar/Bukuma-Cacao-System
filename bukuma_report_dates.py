"""Date-filtered reports; completed_at follows the database's local clock."""
from datetime import date, datetime, timedelta
from flask import request, render_template, flash, redirect, url_for


def date_range(args, today):
    start_raw=args.get('start_date','').strip()
    end_raw=args.get('end_date','').strip()
    if not start_raw and not end_raw:
        start,end=today.replace(day=1),today
    else:
        try:
            start=date.fromisoformat(start_raw or end_raw)
            end=date.fromisoformat(end_raw or start_raw)
        except ValueError:
            raise ValueError('Enter valid From and To dates.') from None
    if start>end:
        raise ValueError('From date must be on or before To date.')
    if end.year>=9999 or (end-start).days>=366:
        raise ValueError('Choose a date range of up to 366 days.')
    return start,end


def render_sales_report(fetch_one, fetch_all, user_now):
    today=fetch_one('SELECT CURRENT_DATE AS report_today')['report_today']
    if isinstance(today,datetime): today=today.date()
    if isinstance(today,str): today=date.fromisoformat(today)
    try:
        start,end=date_range(request.args,today)
    except ValueError as exc:
        flash(str(exc),'error')
        return redirect(url_for('reports'))
    bounds=(start,end+timedelta(days=1))
    where="status='completed' AND completed_at >= %s AND completed_at < %s"
    sales=fetch_one('SELECT COUNT(*) n,COALESCE(SUM(total),0) total,COALESCE(AVG(total),0) average_sale FROM orders WHERE '+where,bounds)
    rows=fetch_all('SELECT DATE(completed_at) sale_day,COALESCE(SUM(total),0) revenue,COUNT(*) orders_count FROM orders WHERE '+where+' GROUP BY DATE(completed_at) ORDER BY sale_day',bounds)
    daily_map={str(r['sale_day']):r for r in rows}
    daily_series=[]
    monthly={}
    day=start
    while day<=end:
        row=daily_map.get(day.isoformat(),{})
        revenue=float(row.get('revenue') or 0)
        orders=int(row.get('orders_count') or 0)
        daily_series.append(dict(label=day.strftime('%b %d'),title=day.strftime('%b %d, %Y'),revenue=revenue,orders=orders))
        key=day.strftime('%Y-%m')
        month=monthly.setdefault(key,dict(label=day.strftime('%b %Y'),title=day.strftime('%B %Y'),revenue=0,orders=0))
        month['revenue']+=revenue;month['orders']+=orders
        day+=timedelta(days=1)
    products=fetch_all("SELECT i.name,i.unit,SUM(oi.qty) qty,SUM(oi.qty*oi.price) revenue, CASE WHEN i.cost > 0 THEN SUM(oi.qty*(oi.price-i.cost)) ELSE NULL END profit FROM order_items oi JOIN orders o ON o.id=oi.order_id JOIN items i ON i.id=oi.item_id WHERE o.status='completed' AND o.completed_at >= %s AND o.completed_at < %s GROUP BY i.id,i.name,i.unit,i.cost ORDER BY revenue DESC",bounds)
    payments=fetch_all('SELECT payment_method,COUNT(*) orders_count,COALESCE(SUM(total),0) revenue FROM orders WHERE '+where+' GROUP BY payment_method ORDER BY revenue DESC',bounds)
    pages=max(1,(int(sales['n'])+49)//50)
    try: page=max(1,min(int(request.args.get('page','1')),pages))
    except ValueError: page=1
    transactions=fetch_all('SELECT id,completed_at,customer_name,sale_type,channel,payment_method,total FROM orders WHERE '+where+' ORDER BY completed_at DESC,id DESC LIMIT %s OFFSET %s',bounds+(50,(page-1)*50))
    stock_values=[]
    if user_now()['role']=='admin':
        stock_values=fetch_all('SELECT name,category,stock,unit,cost,stock*cost value FROM items WHERE active=1 ORDER BY name')
    monthly_series=list(monthly.values())
    return render_template('reports.html',sales=sales,monthly_series=monthly_series,month_max=max((r['revenue'] for r in monthly_series),default=0),daily_series=daily_series,daily_max=max((r['revenue'] for r in daily_series),default=0),products=products,top_products=products[:5],top_max=max((float(r['revenue']) for r in products),default=0),payment_rows=payments,payment_max=max((float(r['revenue']) for r in payments),default=0),stock_values=stock_values,start_date=start.isoformat(),end_date=end.isoformat(),range_label=start.strftime('%b %d, %Y')+' – '+end.strftime('%b %d, %Y'),today_date=today.isoformat(),week_start=(today-timedelta(days=6)).isoformat(),month_start=today.replace(day=1).isoformat(),transactions=transactions,page=page,pages=pages)

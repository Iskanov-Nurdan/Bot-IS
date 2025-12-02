# admin.py
from fastapi import FastAPI, Query, Form, HTTPException
from fastapi.responses import HTMLResponse, PlainTextResponse, StreamingResponse
from typing import Optional
import io
import csv

from config import ADMIN_TOKEN
from db import (
    init_db,
    list_applications,
    get_application,
    set_decision,
    export_all,
    load_rules,
    save_rules,
)

app = FastAPI(title="Blogger Admin")

init_db()


def check_token(token: str):
    if token != ADMIN_TOKEN:
        raise HTTPException(status_code=401, detail="Invalid admin token")


def html_layout(body: str) -> HTMLResponse:
    html = f"""
    <html>
    <head>
        <meta charset="utf-8" />
        <title>Blogger Admin</title>
        <style>
            body {{ font-family: system-ui, sans-serif; max-width: 1000px; margin: 20px auto; }}
            table {{ border-collapse: collapse; width: 100%; }}
            th, td {{ border: 1px solid #ddd; padding: 6px 8px; font-size: 14px; }}
            th {{ background: #f3f3f3; }}
            a {{ color: #0066cc; text-decoration: none; }}
            .badge {{ padding: 2px 6px; border-radius: 4px; }}
            .badge.pending {{ background:#ffe5a3; }}
            .badge.approved {{ background:#c3f7c0; }}
            .badge.rejected {{ background:#ffc0c0; }}
            .badge.maybe {{ background:#d6e4ff; }}
            textarea {{ width: 100%; height: 200px; }}
            .topbar {{ display:flex; justify-content:space-between; margin-bottom:15px; }}
        </style>
    </head>
    <body>
    {body}
    </body>
    </html>
    """
    return HTMLResponse(html)


@app.get("/admin", response_class=HTMLResponse)
def admin_index(token: str = Query(...)):
    check_token(token)
    body = """
    <div class="topbar">
        <div>
            <h2>Blogger Admin</h2>
            <p><a href="/admin/apps?token=%s">Заявки</a> | 
               <a href="/admin/rules?token=%s">Правила</a> | 
               <a href="/admin/export?token=%s">Экспорт CSV</a></p>
        </div>
    </div>
    """ % (token, token, token)
    return html_layout(body)


@app.get("/admin/apps", response_class=HTMLResponse)
def admin_apps(
    token: str = Query(...),
    decision: str = Query("all"),
    offset: int = Query(0),
    limit: int = Query(100),
):
    check_token(token)
    rows = list_applications(decision=decision, limit=limit, offset=offset)

    options = ""
    for value, label in [
        ("all", "Все"),
        ("pending", "В ожидании"),
        ("approved", "Подходит"),
        ("maybe", "Под вопросом"),
        ("rejected", "Не подходит"),
    ]:
        selected = "selected" if value == decision else ""
        options += f'<option value="{value}" {selected}>{label}</option>'

    body = f"""
    <h2>Заявки</h2>
    <form method="get">
        <input type="hidden" name="token" value="{token}" />
        Статус:
        <select name="decision">{options}</select>
        <button type="submit">Фильтр</button>
    </form>
    <br />
    <table>
        <tr>
            <th>ID</th>
            <th>Дата</th>
            <th>Блог</th>
            <th>Тема</th>
            <th>Подписчики</th>
            <th>Охват</th>
            <th>ER</th>
            <th>Тариф</th>
            <th>Статус</th>
        </tr>
    """

    for r in rows:
        badge_class = f"badge {r['decision'] or 'pending'}"
        body += f"""
        <tr>
            <td><a href="/admin/app/{r['id']}?token={token}">{r['id']}</a></td>
            <td>{r['created_at']}</td>
            <td><a href="{r['link']}" target="_blank">ссылка</a></td>
            <td>{r['topic'] or ''}</td>
            <td>{r['followers'] or ''}</td>
            <td>{r['avg_reach'] or ''}</td>
            <td>{r['er'] or ''}</td>
            <td>{r['tariff'] or ''}</td>
            <td><span class="{badge_class}">{r['decision']}</span></td>
        </tr>
        """

    body += "</table>"
    return html_layout(body)


@app.get("/admin/app/{app_id}", response_class=HTMLResponse)
def admin_app_detail(app_id: int, token: str = Query(...)):
    check_token(token)
    r = get_application(app_id)
    if not r:
        raise HTTPException(404, "Application not found")

    decisions = ["pending", "approved", "maybe", "rejected"]
    options = ""
    for d in decisions:
        selected = "selected" if d == r["decision"] else ""
        options += f'<option value="{d}" {selected}>{d}</option>'

    img_block = ""
    if r["stats_image_path"]:
        img_block = f'<p><img src="/admin/image/{app_id}?token={token}" style="max-width:400px;"></p>'

    body = f"""
    <p><a href="/admin/apps?token={token}">&larr; Назад к списку</a></p>
    <h2>Заявка #{r['id']}</h2>
    <p><b>Блог:</b> <a href="{r['link']}" target="_blank">{r['link']}</a></p>
    <p><b>Telegram:</b> @{r['tg_username']}</p>
    <p><b>Тариф:</b> {r['tariff'] or ''}</p>
    <p><b>Тема:</b> {r['topic']}</p>
    <p><b>Подписчики:</b> {r['followers']}</p>
    <p><b>Средний охват:</b> {r['avg_reach']}</p>
    <p><b>ER:</b> {r['er']}</p>
    <p><b>Город/Страна:</b> {r['city']} / {r['country']}</p>
    <p><b>Основная страна аудитории:</b> {r['audience_country']}</p>
    <p><b>Возраст:</b> {r['age_main']}</p>
    <p><b>Пол:</b> {r['gender']}</p>
    {img_block}
    <h3>Решение</h3>
    <form method="post" action="/admin/app/{r['id']}?token={token}">
        Статус:
        <select name="decision">{options}</select><br/><br/>
        Оценка (0..1): <input type="number" step="0.01" name="score" value="{r['score'] or 0}" /><br/><br/>
        Комментарий:<br/>
        <textarea name="reason">{r['reason'] or ''}</textarea><br/>
        <button type="submit">Сохранить</button>
    </form>
    <h3>Сырой ответ AI</h3>
    <pre style="white-space:pre-wrap; background:#f7f7f7; padding:10px;">{r['raw_ai_json']}</pre>
    """
    return html_layout(body)


@app.post("/admin/app/{app_id}", response_class=HTMLResponse)
def admin_app_update(
    app_id: int,
    token: str = Query(...),
    decision: str = Form(...),
    score: float = Form(0.0),
    reason: str = Form(""),
):
    check_token(token)
    set_decision(app_id, decision, reason, score)
    return HTMLResponse(
        f"""
        <html><body>
        <p>Сохранено.</p>
        <p><a href="/admin/app/{app_id}?token={token}">Назад</a></p>
        </body></html>
        """
    )


@app.get("/admin/image/{app_id}")
def admin_image(app_id: int, token: str = Query(...)):
    check_token(token)
    r = get_application(app_id)
    if not r or not r["stats_image_path"]:
        raise HTTPException(404, "Image not found")
    path = r["stats_image_path"]
    try:
        with open(path, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        raise HTTPException(404, "File not found")
    return PlainTextResponse(data, media_type="image/jpeg")


@app.get("/admin/export")
def admin_export(token: str = Query(...)):
    check_token(token)
    rows = export_all()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([c for c in rows[0].keys()] if rows else [])
    for r in rows:
        writer.writerow([r[c] for c in r.keys()])
    output.seek(0)
    return StreamingResponse(
        iter([output.read().encode("utf-8")]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="applications.csv"'},
    )


@app.get("/admin/rules", response_class=HTMLResponse)
def admin_rules_get(token: str = Query(...)):
    check_token(token)
    rules = load_rules()
    body = f"""
    <p><a href="/admin?token={token}">&larr; Назад</a></p>
    <h2>Правила оценки</h2>
    <form method="post">
        <textarea name="text">{rules}</textarea><br/>
        <input type="hidden" name="token" value="{token}">
        <button type="submit">Сохранить</button>
    </form>
    """
    return html_layout(body)


@app.post("/admin/rules", response_class=HTMLResponse)
def admin_rules_post(text: str = Form(...), token: str = Form(...)):
    check_token(token)
    save_rules(text)
    return HTMLResponse(
        f"""
        <html><body>
        <p>Правила сохранены.</p>
        <p><a href="/admin/rules?token={token}">Назад</a></p>
        </body></html>
        """
    )

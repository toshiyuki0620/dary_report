#
# 障がい者事業所向け日報管理システム
#
# SPDX-FileCopyrightText: 2026 Toshiyuki Fujioka
# SPDX-License-Identifier: MIT
# 

from datetime import date, datetime, time
from functools import wraps
import click
from flask import Flask, render_template, request, redirect, url_for, abort, session
import psycopg
from psycopg.rows import dict_row
import os
from pathlib import Path
from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo
from werkzeug.security import check_password_hash, generate_password_hash

load_dotenv(Path(__file__).resolve().parent / ".env")

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or os.urandom(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

SQL_DIR = Path(__file__).resolve().parent / "sql" / "queries"
ADMIN_LOGIN_ID = "Admin"


def load_sql(filename):
    return (SQL_DIR / filename).read_text(encoding="utf-8").strip()


DB_ENV_VARS = ("PGHOST", "PGDATABASE", "PGUSER", "PGPASSWORD")

# データベース接続を取得する関数
def get_connection():
    missing = [name for name in DB_ENV_VARS if not os.environ.get(name)]
    if missing:
        raise RuntimeError(
            "Missing required database environment variables: "
            + ", ".join(missing)
        )

    dsn = make_conninfo(
        host=os.environ["PGHOST"],
        dbname=os.environ["PGDATABASE"],
        user=os.environ["PGUSER"],
        password=os.environ["PGPASSWORD"],
        sslmode=os.environ.get("PGSSLMODE", "require"),
        channel_binding=os.environ.get("PGCHANNELBINDING", "require"),
    )
    return psycopg.connect(dsn, row_factory=dict_row)

# SQLクエリの読み込み
LIST_SQL = load_sql("list_reports.sql")
USERS_WITHOUT_REPORTS_SQL = load_sql("users_without_reports.sql")
USER_INFO_SQL = load_sql("user_info.sql")
USER_REPORTS_SQL = load_sql("user_reports.sql")
INSERT_REPORT_SQL = load_sql("insert_report.sql")
ADMIN_USERS_SQL = load_sql("admin_users.sql")
ADMIN_SUPPORT_CATEGORIES_SQL = load_sql("admin_support_categories.sql")
ADMIN_USER_SQL = load_sql("admin_user.sql")
ADMIN_INSERT_USER_SQL = load_sql("admin_insert_user.sql")
ADMIN_UPDATE_USER_SQL = load_sql("admin_update_user.sql")
ADMIN_DELETE_USER_SQL = load_sql("admin_delete_user.sql")
ADMIN_USER_DISABILITIES_SQL = load_sql("admin_user_disabilities.sql")
ADMIN_DISABILITY_OPTIONS_SQL = load_sql("admin_disability_options.sql")
ADMIN_DISABILITY_SQL = load_sql("admin_disability.sql")
ADMIN_INSERT_DISABILITY_SQL = load_sql("admin_insert_disability.sql")
ADMIN_UPDATE_DISABILITY_SQL = load_sql("admin_update_disability.sql")
ADMIN_DELETE_DISABILITY_SQL = load_sql("admin_delete_disability.sql")
AUTH_LOOKUP_SQL = load_sql("auth_lookup.sql")
AUTH_SCHEMA_SQL = load_sql("auth_schema.sql")
# 管理者操作のステータスメッセージ
ADMIN_STATUS_MESSAGES = {
    "user-created": ("利用者を登録しました。", "success"),
    "user-updated": ("利用者情報を更新しました。", "success"),
    "user-deleted": ("利用者を削除しました。", "success"),
    "user-delete-blocked": (
        "障害情報または日報が紐付いているため削除できません。",
        "error",
    ),
    "disability-saved": ("障害情報を保存しました。", "success"),
    "disability-deleted": ("障害情報を削除しました。", "success"),
}
# ユーティリティ関数
def format_time_hm(val):
    if val is None:
        return None
    if isinstance(val, time):
        return val.strftime("%H:%M")
    s = str(val).strip()
    return s[:5] if len(s) >= 5 else s

def normalize_report_row(row):
    item = dict(row)
    item["bedtime_hm"] = format_time_hm(item.get("bedtime"))
    item["wake_up_hm"] = format_time_hm(item.get("wake_up"))
    return item

# ユーザープロフィールを取得する関数
def get_user_profile(cursor, user_id):
    cursor.execute(USER_INFO_SQL, (user_id,))
    info_rows = cursor.fetchall()
    if not info_rows:
        return None

    profile = {
        "user_id": info_rows[0]["user_id"],
        "user_name": info_rows[0]["user_name"],
        "support_category_name": info_rows[0]["support_category_name"],
        "support_category_short": info_rows[0]["support_category_short"],
        "disabilities": [],
    }
    for r in info_rows:
        if r["disability_type_name"] is not None:
            profile["disabilities"].append({
                "is_primary": bool(r["is_primary"]),
                "disability_type_name": r["disability_type_name"],
                "certificate_type": r["certificate_type"],
                "grade_name": r["grade_name"],
            })
    return profile

# 入力値のパース関数
def parse_optional_float(raw_val, label, min_val, max_val, errors):
    val = (raw_val or "").strip()
    if val == "":
        return None
    try:
        num = float(val)
    except ValueError:
        errors.append(f"{label}は数値で入力してください。")
        return None
    if not (min_val <= num <= max_val):
        errors.append(f"{label}は {min_val}〜{max_val} の範囲で入力してください。")
        return None
    return round(num, 1)

# 整数値をパースする関数
def parse_optional_int(raw_val, label, min_val, max_val, errors):
    val = (raw_val or "").strip()
    if val == "":
        return None
    try:
        num = int(val)
    except ValueError:
        errors.append(f"{label}は整数で入力してください。")
        return None
    if not (min_val <= num <= max_val):
        errors.append(f"{label}は {min_val}〜{max_val} の範囲で入力してください。")
        return None
    return num

# 必須の整数値をパースする関数
def parse_required_int(raw_val, label, min_val, max_val, errors):
    val = (raw_val or "").strip()
    try:
        num = int(val)
    except ValueError:
        errors.append(f"{label}を選択してください。")
        return None
    if not (min_val <= num <= max_val):
        errors.append(f"{label}は {min_val}〜{max_val} の範囲で選択してください。")
        return None
    return num

# 時刻をパースする関数
def parse_optional_time(raw_val, label, errors):
    val = (raw_val or "").strip()
    if val == "":
        return None
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(val, fmt).time()
        except ValueError:
            continue
    errors.append(f"{label}は HH:MM 形式で入力してください。")
    return None

# 管理者用のIDをパースする関数
def parse_admin_id(raw_val, label, errors):
    try:
        value = int((raw_val or "").strip())
    except ValueError:
        errors.append(f"{label}は1以上の整数で入力してください。")
        return None
    if value < 1:
        errors.append(f"{label}は1以上の整数で入力してください。")
        return None
    return value

# 管理者用の支援区分を取得する関数
def get_admin_support_categories():
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(ADMIN_SUPPORT_CATEGORIES_SQL)
            return cursor.fetchall()

# 管理者用の利用者情報を取得する関数
def get_admin_user(user_id):
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(ADMIN_USER_SQL, (user_id,))
            return cursor.fetchone()

# 管理者用の利用者の障害情報を取得する関数
def get_admin_user_disabilities(user_id):
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(ADMIN_USER_DISABILITIES_SQL, (user_id,))
            return cursor.fetchall()

# 管理者用の障害種別と等級の選択肢を取得する関数
def get_admin_disability_options():
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(ADMIN_DISABILITY_OPTIONS_SQL)
            return cursor.fetchall()

# 管理者操作のステータスメッセージを取得する関数
def get_admin_status():
    return ADMIN_STATUS_MESSAGES.get(request.args.get("status"), (None, None))

# ログイン認証のデコレーター
def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "login_id" not in session:
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped

# 管理者認証のデコレーター
def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "login_id" not in session:
            return redirect(url_for("login"))
        if session["login_id"] != ADMIN_LOGIN_ID:
            abort(403)
        return view(*args, **kwargs)

    return wrapped

# 利用者アクセス権限を確認する関数
def require_user_access(user_id):
    if (
        session.get("login_id") != ADMIN_LOGIN_ID
        and session.get("user_id") != user_id
    ):
        abort(403)

# ログインIDを正規化する関数
def normalize_login_id(raw_login_id):
    login_id = (raw_login_id or "").strip()
    if login_id == ADMIN_LOGIN_ID:
        return login_id
    try:
        user_id = int(login_id)
    except ValueError:
        return None
    if not 1 <= user_id <= 2_147_483_647:
        return None
    return str(user_id)

# CLIコマンド: ログイン認証テーブルを初期化する
@app.cli.command("init-auth-db")
def init_auth_db():
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(AUTH_SCHEMA_SQL)
    click.echo("ログイン認証テーブルを作成しました。")

# CLIコマンド: ログインIDのパスワードを設定する
@app.cli.command("set-login-password")
@click.argument("login_id")
def set_login_password(login_id):
    login_id = normalize_login_id(login_id)
    if login_id is None:
        raise click.ClickException("IDはAdminまたは1以上の利用者IDを指定してください。")

    user_id = None if login_id == ADMIN_LOGIN_ID else int(login_id)
    password = click.prompt("パスワード", hide_input=True, confirmation_prompt=True)
    if len(password) < 12:
        raise click.ClickException("パスワードは12文字以上にしてください。")

    with get_connection() as conn:
        with conn.cursor() as cursor:
            if user_id is not None:
                cursor.execute("SELECT 1 FROM m_user WHERE user_id = %s", (user_id,))
                if cursor.fetchone() is None:
                    raise click.ClickException("指定した利用者IDが見つかりません。")
            cursor.execute(
                """
                INSERT INTO login_credentials (login_id, password_hash, user_id)
                VALUES (%s, %s, %s)
                ON CONFLICT (login_id) DO UPDATE
                SET password_hash = EXCLUDED.password_hash,
                    user_id = EXCLUDED.user_id
                """,
                (login_id, generate_password_hash(password), user_id),
            )
    click.echo(f"{login_id} のパスワードを設定しました。")

# ルート定義
@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    login_id_value = ""
    if request.method == "POST":
        login_id_value = (request.form.get("login_id") or "").strip()
        login_id = normalize_login_id(login_id_value)
        password = request.form.get("password") or ""

        account = None
        if login_id is not None:
            with get_connection() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(AUTH_LOOKUP_SQL, (login_id,))
                    account = cursor.fetchone()

        if account and check_password_hash(account["password_hash"], password):
            session.clear()
            session["login_id"] = account["login_id"]
            if account["user_id"] is not None:
                session["user_id"] = account["user_id"]
            return redirect(url_for("index"))

        error = "IDまたはパスワードが違います。"

    return render_template(
        "login.html",
        error=error,
        login_id=login_id_value,
    )

# ログアウト処理
@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))

# メインページ
@app.route("/")
@login_required
def index():
    if session["login_id"] != ADMIN_LOGIN_ID:
        return redirect(url_for("user_detail", user_id=session["user_id"]))

    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(LIST_SQL)
            rows = [normalize_report_row(r) for r in cursor.fetchall()]

            cursor.execute(USERS_WITHOUT_REPORTS_SQL)
            users_without_reports = cursor.fetchall()

    return render_template(
        "index.html",
        rows=rows,
        users_without_reports=users_without_reports,
    )

# 利用者詳細ページ
@app.route("/user/<int:user_id>")
@login_required
def user_detail(user_id):
    require_user_access(user_id)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            user_profile = get_user_profile(cursor, user_id)
            if not user_profile:
                abort(404)

            cursor.execute(USER_REPORTS_SQL, (user_id,))
            reports = [normalize_report_row(r) for r in cursor.fetchall()]

    return render_template(
        "user_detail.html",
        user=user_profile,
        reports=reports,
    )

# 新規日報作成ページ
@app.route("/user/<int:user_id>/new", methods=["GET", "POST"])
@login_required
def new_report(user_id):
    require_user_access(user_id)
    now = datetime.now()
    default_form = {
        "report_date": date.today().isoformat(),
        "recorded_time": now.strftime("%H:%M"),
        "body_temp_c": "",
        "bp_systolic": "",
        "bp_diastolic": "",
        "pulse_bpm": "",
        "spo2_pct": "",
        "condition_score": "3",
        "mood_score": "3",
        "meal_intake_staple": "10",
        "meal_intake_main": "10",
        "bedtime": "",
        "wake_up": "",
        "memo": "",
    }
    errors = []
    form_data = dict(default_form)

    with get_connection() as conn:
        with conn.cursor() as cursor:
            user_profile = get_user_profile(cursor, user_id)
            if not user_profile:
                abort(404)

            if request.method == "POST":
                form_data = {
                    "report_date": (request.form.get("report_date") or "").strip(),
                    "recorded_time": (request.form.get("recorded_time") or "").strip(),
                    "body_temp_c": (request.form.get("body_temp_c") or "").strip(),
                    "bp_systolic": (request.form.get("bp_systolic") or "").strip(),
                    "bp_diastolic": (request.form.get("bp_diastolic") or "").strip(),
                    "pulse_bpm": (request.form.get("pulse_bpm") or "").strip(),
                    "spo2_pct": (request.form.get("spo2_pct") or "").strip(),
                    "condition_score": (request.form.get("condition_score") or "").strip(),
                    "mood_score": (request.form.get("mood_score") or "").strip(),
                    "meal_intake_staple": (request.form.get("meal_intake_staple") or "").strip(),
                    "meal_intake_main": (request.form.get("meal_intake_main") or "").strip(),
                    "bedtime": (request.form.get("bedtime") or "").strip(),
                    "wake_up": (request.form.get("wake_up") or "").strip(),
                    "memo": (request.form.get("memo") or "").strip(),
                }

                parsed_date = None
                try:
                    parsed_date = date.fromisoformat(form_data["report_date"])
                except ValueError:
                    errors.append("報告日の日付形式が正しくありません。")

                parsed_recorded_at = None
                if parsed_date is not None:
                    time_str = form_data["recorded_time"] or now.strftime("%H:%M")
                    try:
                        t_obj = datetime.strptime(time_str, "%H:%M").time()
                        parsed_recorded_at = datetime.combine(parsed_date, t_obj)
                    except ValueError:
                        errors.append("記録時刻は HH:MM 形式で入力してください。")

                body_temp_c = parse_optional_float(
                    form_data["body_temp_c"], "体温", 30.0, 45.0, errors
                )
                bp_systolic = parse_optional_int(
                    form_data["bp_systolic"], "収縮期血圧", 50, 300, errors
                )
                bp_diastolic = parse_optional_int(
                    form_data["bp_diastolic"], "拡張期血圧", 30, 200, errors
                )
                pulse_bpm = parse_optional_int(
                    form_data["pulse_bpm"], "脈拍", 20, 250, errors
                )
                spo2_pct = parse_optional_int(
                    form_data["spo2_pct"], "SpO2", 50, 100, errors
                )

                condition_score = parse_required_int(
                    form_data["condition_score"], "体調（5段階）", 1, 5, errors
                )
                mood_score = parse_required_int(
                    form_data["mood_score"], "気分（5段階）", 1, 5, errors
                )
                meal_intake_staple = parse_required_int(
                    form_data["meal_intake_staple"], "主食摂取量（0〜10）", 0, 10, errors
                )
                meal_intake_main = parse_required_int(
                    form_data["meal_intake_main"], "主菜摂取量（0〜10）", 0, 10, errors
                )

                bedtime = parse_optional_time(form_data["bedtime"], "就寝時刻", errors)
                wake_up = parse_optional_time(form_data["wake_up"], "起床時刻", errors)

                memo = form_data["memo"] if form_data["memo"] != "" else None

                if not errors:
                    cursor.execute(
                        INSERT_REPORT_SQL,
                        (
                            user_id,
                            parsed_date,
                            parsed_recorded_at,
                            body_temp_c,
                            bp_systolic,
                            bp_diastolic,
                            pulse_bpm,
                            spo2_pct,
                            condition_score,
                            mood_score,
                            meal_intake_staple,
                            meal_intake_main,
                            bedtime,
                            wake_up,
                            memo,
                        ),
                    )
                    conn.commit()
                    return redirect(url_for("user_detail", user_id=user_id))

    return render_template(
        "report_form.html",
        user=user_profile,
        form=form_data,
        errors=errors,
    )

# 管理者用の利用者一覧ページ
@app.route("/admin/users")
@admin_required
def admin_users():
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(ADMIN_USERS_SQL)
            users = cursor.fetchall()
    status_message, status_type = get_admin_status()
    return render_template(
        "admin_users.html",
        users=users,
        status_message=status_message,
        status_type=status_type,
    )

# 管理者用の利用者新規登録ページ
@app.route("/admin/users/new", methods=["GET", "POST"])
@admin_required
def admin_user_new():
    categories = get_admin_support_categories()
    form = {"user_id": "", "user_name": "", "support_category_id": ""}
    errors = []

    if request.method == "POST":
        form = {
            "user_id": (request.form.get("user_id") or "").strip(),
            "user_name": (request.form.get("user_name") or "").strip(),
            "support_category_id": (request.form.get("support_category_id") or "").strip(),
        }
        user_id = parse_admin_id(form["user_id"], "利用者ID", errors)
        name = form["user_name"]
        if not name:
            errors.append("氏名を入力してください。")
        elif len(name) > 100:
            errors.append("氏名は100文字以内で入力してください。")
        category_id = parse_admin_id(form["support_category_id"], "支援区分", errors)
        category_ids = {row["support_category_id"] for row in categories}
        if category_id is not None and category_id not in category_ids:
            errors.append("選択した支援区分が見つかりません。")

        if not errors:
            try:
                with get_connection() as conn:
                    with conn.cursor() as cursor:
                        cursor.execute(
                            ADMIN_INSERT_USER_SQL,
                            (user_id, name, category_id),
                        )
                return redirect(url_for("admin_users", status="user-created"))
            except psycopg.errors.UniqueViolation:
                errors.append("この利用者IDは既に登録されています。")

    status_message, status_type = get_admin_status()
    return render_template(
        "admin_user_form.html",
        user=None,
        categories=categories,
        form=form,
        errors=errors,
        status_message=status_message,
        status_type=status_type,
    )

# 管理者用の利用者編集ページ
@app.route("/admin/users/<int:user_id>/edit", methods=["GET", "POST"])
@admin_required
def admin_user_edit(user_id):
    user = get_admin_user(user_id)
    if user is None:
        abort(404)

    categories = get_admin_support_categories()
    form = {
        "user_id": str(user["user_id"]),
        "user_name": user["user_name"],
        "support_category_id": str(user["support_category_id"]),
    }
    errors = []

    if request.method == "POST":
        form = {
            "user_id": str(user_id),
            "user_name": (request.form.get("user_name") or "").strip(),
            "support_category_id": (request.form.get("support_category_id") or "").strip(),
        }
        name = form["user_name"]
        if not name:
            errors.append("氏名を入力してください。")
        elif len(name) > 100:
            errors.append("氏名は100文字以内で入力してください。")
        category_id = parse_admin_id(form["support_category_id"], "支援区分", errors)
        category_ids = {row["support_category_id"] for row in categories}
        if category_id is not None and category_id not in category_ids:
            errors.append("選択した支援区分が見つかりません。")

        if not errors:
            try:
                with get_connection() as conn:
                    with conn.cursor() as cursor:
                        cursor.execute(
                            ADMIN_UPDATE_USER_SQL,
                            (name, category_id, user_id),
                        )
                return redirect(
                    url_for("admin_user_edit", user_id=user_id, status="user-updated")
                )
            except psycopg.errors.ForeignKeyViolation:
                errors.append("選択した支援区分を保存できませんでした。")

    status_message, status_type = get_admin_status()
    return render_template(
        "admin_user_form.html",
        user=user,
        disabilities=get_admin_user_disabilities(user_id),
        categories=categories,
        form=form,
        errors=errors,
        status_message=status_message,
        status_type=status_type,
    )

# 管理者用の利用者削除処理
@app.route("/admin/users/<int:user_id>/delete", methods=["POST"])
@admin_required
def admin_user_delete(user_id):
    try:
        with get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(ADMIN_DELETE_USER_SQL, (user_id,))
                if cursor.rowcount == 0:
                    abort(404)
        status = "user-deleted"
    except psycopg.errors.ForeignKeyViolation:
        status = "user-delete-blocked"
    return redirect(url_for("admin_users", status=status))

# 管理者用の利用者障害情報フォームページ（新規作成および編集）
@app.route(
    "/admin/users/<int:user_id>/disabilities/new",
    defaults={"disability_id": None},
    methods=["GET", "POST"],
)
@app.route(
    "/admin/users/<int:user_id>/disabilities/<int:disability_id>/edit",
    methods=["GET", "POST"],
)

@admin_required
def admin_disability_form(user_id, disability_id):
    user = get_admin_user(user_id)
    if user is None:
        abort(404)

    disability = None
    if disability_id is not None:
        with get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(ADMIN_DISABILITY_SQL, (disability_id, user_id))
                disability = cursor.fetchone()
        if disability is None:
            abort(404)

    options = get_admin_disability_options()
    form = {
        "user_disability_id": (
            str(disability["user_disability_id"]) if disability else ""
        ),
        "option": (
            f'{disability["disability_type_id"]}:{disability["grade_id"]}'
            if disability else ""
        ),
        "is_primary": bool(disability["is_primary"]) if disability else False,
    }
    errors = []

    if request.method == "POST":
        form = {
            "user_disability_id": (
                str(disability_id)
                if disability_id is not None
                else (request.form.get("user_disability_id") or "").strip()
            ),
            "option": (request.form.get("option") or "").strip(),
            "is_primary": request.form.get("is_primary") == "on",
        }
        record_id = (
            disability_id
            if disability_id is not None
            else parse_admin_id(form["user_disability_id"], "障害情報ID", errors)
        )
        selected_option = next(
            (
                option for option in options
                if form["option"]
                == f'{option["disability_type_id"]}:{option["grade_id"]}'
            ),
            None,
        )
        if selected_option is None:
            errors.append("障害種別と等級を選択してください。")

        if not errors:
            values = (
                selected_option["disability_type_id"],
                selected_option["grade_id"],
                form["is_primary"],
            )
            try:
                with get_connection() as conn:
                    with conn.cursor() as cursor:
                        if disability_id is None:
                            cursor.execute(
                                ADMIN_INSERT_DISABILITY_SQL,
                                (record_id, user_id, *values),
                            )
                        else:
                            cursor.execute(
                                ADMIN_UPDATE_DISABILITY_SQL,
                                (*values, disability_id, user_id),
                            )
                return redirect(
                    url_for("admin_user_edit", user_id=user_id, status="disability-saved")
                )
            except psycopg.errors.UniqueViolation:
                errors.append(
                    "障害情報ID、または同じ利用者の障害種別が既に登録されています。"
                )
            except psycopg.errors.ForeignKeyViolation:
                errors.append("選択した障害種別と等級を保存できませんでした。")

    status_message, status_type = get_admin_status()
    return render_template(
        "admin_disability_form.html",
        user=user,
        disability=disability,
        options=options,
        form=form,
        errors=errors,
        status_message=status_message,
        status_type=status_type,
    )


@app.route(
    "/admin/users/<int:user_id>/disabilities/<int:disability_id>/delete",
    methods=["POST"],
)
@admin_required
def admin_disability_delete(user_id, disability_id):
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(ADMIN_DELETE_DISABILITY_SQL, (disability_id, user_id))
            if cursor.rowcount == 0:
                abort(404)
    return redirect(
        url_for("admin_user_edit", user_id=user_id, status="disability-deleted")
    )


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
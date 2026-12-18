# -*- coding: utf-8 -*-
"""找到啦 · 校园失物招领系统（Flask 课程项目）

功能：
    1. 失物广场：搜索、按类型 / 分类 / 状态筛选
    2. 用户注册、登录、退出，密码哈希存储
    3. 发布拾物招领或寻物启事（服务端表单校验，需登录）
    4. 查看详情，提交认领 / 归还登记（服务端表单校验，需登录）
    5. 个人中心：我的发布、我的认领、我的收藏
    6. JSON 接口：/api/items、/api/items/<id>

运行方法：
    pip install -r requirements.txt
    python app.py
    浏览器打开 http://127.0.0.1:5000
"""
import json
import os
import re
import threading
import uuid
from datetime import date, datetime
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
ITEMS_FILE = os.path.join(DATA_DIR, "items.json")
CLAIMS_FILE = os.path.join(DATA_DIR, "claims.json")
USERS_FILE = os.path.join(DATA_DIR, "users.json")

app = Flask(__name__)
# flash 消息需要 secret key；正式部署时请通过环境变量 SECRET_KEY 覆盖。
app.config["SECRET_KEY"] = os.environ.get(
    "SECRET_KEY", "lost-found-classroom-demo-secret"
)
# 让 /api/items 返回的 JSON 直接显示中文，便于课堂演示。
app.json.ensure_ascii = False

# JSON 文件是“读 - 改 - 写”的过程，加锁可避免同一进程内并发提交时互相覆盖。
DATA_LOCK = threading.Lock()

# ---------- 业务字典 ----------
ITEM_TYPES = {
    "found": {
        "label": "拾物招领",
        "wait_label": "待认领",
        "done_label": "已认领",
        "done_verb": "认领",
        "action": "我要认领",
        "claim_title": "认领登记",
        "ask_title": "它是你的吗？",
        "action_desc": "如果你确定这是你丢失的物品，请填写认领登记。核对物品特征后，这条信息会被标记为“已认领”。",
        "claim_intro": "请尽量描述只有失主才知道的细节，方便发布者核对。",
        "success": "认领登记已提交，这条信息已标记为“已认领”。请尽快联系发布者完成线下交接。",
    },
    "lost": {
        "label": "寻物启事",
        "wait_label": "寻找中",
        "done_label": "已找回",
        "done_verb": "找回",
        "action": "我捡到了",
        "claim_title": "归还登记",
        "ask_title": "你捡到了它？",
        "action_desc": "如果你捡到了这件物品，请填写归还登记。核对物品特征后，这条信息会被标记为“已找回”。",
        "claim_intro": "请描述你捡到物品的地点、时间或物品特征，方便失主核对。",
        "success": "归还登记已提交，这条信息已标记为“已找回”。请尽快联系失主完成线下交接。",
    },
}

CATEGORIES = ["证件卡类", "电子产品", "书籍资料", "衣物配饰", "钥匙", "其他"]

CONTACT_TYPES = {
    "phone": "手机号",
    "wechat": "微信号",
    "email": "邮箱",
}

STATUS_VALUES = ("open", "claimed")

PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
WECHAT_RE = re.compile(r"^[A-Za-z][-_A-Za-z0-9]{5,19}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
STUDENT_ID_RE = re.compile(r"^[A-Za-z0-9]{6,20}$")
USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{2,19}$")
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128


# ---------- 数据读写（与 demo_cuc_events 相同的 JSON 文件思路） ----------
def load_json(path, default):
    """读取 JSON 文件；文件不存在或损坏时返回默认值。"""
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return default


def save_json(path, data):
    """把列表 / 字典以 UTF-8 写入 JSON 文件。

    先写同目录临时文件，再用 os.replace 替换，避免写到一半时损坏原文件。
    """
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    # 不使用 tempfile.mkstemp：它在部分 Windows 环境下会生成仅当前用户可访问的
    # 临时文件，可能影响受限进程 / 后续进程读取。这里使用普通临时文件即可。
    temp_name = ".tmp-{}-{}.json".format(os.getpid(), uuid.uuid4().hex)
    temp_path = os.path.join(directory, temp_name)
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, path)
    except Exception:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise


# ---------- 通用小工具 ----------
def now_text():
    """返回用于展示和排序的本地时间字符串。"""
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def find_item(items, item_id):
    """按编号查找信息，找不到返回 None。"""
    return next((item for item in items if item.get("id") == item_id), None)


def next_id(records):
    """取现有记录最大编号 + 1，避免删除记录后出现编号冲突。"""
    ids = []
    for record in records:
        try:
            ids.append(int(record.get("id", 0)))
        except (TypeError, ValueError, AttributeError):
            continue
    return max(ids, default=0) + 1


def item_type_meta(item):
    """取信息类型的展示配置；数据异常时给出兜底值。"""
    return ITEM_TYPES.get(item.get("type"), {
        "label": "其他",
        "wait_label": "进行中",
        "done_label": "已完成",
        "done_verb": "完成",
        "action": "提交登记",
        "claim_title": "信息登记",
        "ask_title": "这是你的物品吗？",
        "action_desc": "",
        "claim_intro": "",
        "success": "登记已提交。",
    })


def status_label(item):
    """状态文字随信息类型变化：待认领 / 已认领、寻找中 / 已找回。"""
    meta = item_type_meta(item)
    return meta["done_label"] if item.get("status") == "claimed" else meta["wait_label"]


# ---------- 用户与登录状态 ----------
def find_user(users, user_id):
    """按用户编号查找账号，找不到返回 None。"""
    return next((user for user in users if user.get("id") == user_id), None)


def find_user_by_username(users, username):
    """按用户名查找账号，用户名不区分大小写。"""
    normalized = (username or "").strip().lower()
    return next(
        (user for user in users if str(user.get("username", "")).lower() == normalized),
        None,
    )


def public_user(user):
    """返回可以传给模板的用户信息，绝不包含密码哈希。"""
    if user is None:
        return None
    return {
        "id": user.get("id"),
        "username": user.get("username", ""),
        "display_name": user.get("display_name", ""),
        "created_at": user.get("created_at", ""),
        "favorites": list(user.get("favorites", [])),
    }


def safe_next_url(target):
    """只允许站内相对路径，避免登录后被重定向到外部网站。"""
    if not target or not isinstance(target, str):
        return None
    if not target.startswith("/") or target.startswith("//") or "\\" in target:
        return None
    if "\r" in target or "\n" in target:
        return None
    return target


def login_required(view):
    """需要登录的视图装饰器；未登录时带上 next 参数跳到登录页。"""
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.get("user") is None:
            target = safe_next_url(request.values.get("next"))
            if target is None and request.method == "GET":
                target = request.full_path.rstrip("?")
            flash("请先登录后再继续操作。", "info")
            if target:
                return redirect(url_for("login", next=target))
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped_view


@app.before_request
def load_logged_in_user():
    """每个请求开始时，根据 session 里的用户编号加载当前用户。"""
    g.user = None
    if request.endpoint == "static":
        return
    user_id = session.get("user_id")
    if user_id is None:
        return
    users = load_json(USERS_FILE, [])
    g.user = find_user(users, user_id)
    if g.user is None:
        session.pop("user_id", None)


def parse_filters(args):
    """从查询参数中读取筛选条件，忽略不在白名单里的值。"""
    item_type = (args.get("type") or "").strip()
    category = (args.get("category") or "").strip()
    status = (args.get("status") or "").strip()
    return {
        "q": (args.get("q") or "").strip(),
        "type": item_type if item_type in ITEM_TYPES else "",
        "category": category if category in CATEGORIES else "",
        "status": status if status in STATUS_VALUES else "",
    }


def filter_items(items, filters):
    """按关键词、类型、分类、状态筛选，并按发布时间倒序排列。"""
    result = []
    keyword = filters.get("q", "").casefold()
    for item in items:
        if not isinstance(item, dict):
            continue
        if filters.get("type") and item.get("type") != filters["type"]:
            continue
        if filters.get("category") and item.get("category") != filters["category"]:
            continue
        if filters.get("status") and item.get("status") != filters["status"]:
            continue
        if keyword:
            haystack = " ".join(
                str(item.get(field, ""))
                for field in ("title", "description", "location",
                              "category", "publisher_name")
            ).casefold()
            if keyword not in haystack:
                continue
        result.append(item)
    result.sort(
        key=lambda item: (str(item.get("created_at", "")), item.get("id", 0)),
        reverse=True,
    )
    return result


# ---------- 表单校验 ----------
def contact_error(contact_type, contact):
    """根据联系方式类型校验联系方式，返回错误文字或空字符串。"""
    if not contact:
        return "请填写联系方式。"
    if len(contact) > 80:
        return "联系方式请控制在 80 个字符以内。"
    if contact_type == "phone" and not PHONE_RE.fullmatch(contact):
        return "请输入 11 位手机号，例如 13800138000。"
    if contact_type == "wechat" and not WECHAT_RE.fullmatch(contact):
        return "微信号应为 6–20 位，以字母开头，可包含字母、数字、下划线或减号。"
    if contact_type == "email" and not EMAIL_RE.fullmatch(contact):
        return "请输入有效的邮箱地址，例如 name@example.com。"
    return ""


def blank_publish_form(user=None):
    return {
        "type": "found",
        "title": "",
        "category": "",
        "location": "",
        "event_date": date.today().isoformat(),
        "description": "",
        "publisher_name": user["display_name"] if user else "",
        "contact_type": "phone",
        "contact": "",
    }


def blank_claim_form(user=None):
    return {
        "claimant_name": user["display_name"] if user else "",
        "student_id": "",
        "contact_type": "phone",
        "contact": "",
        "proof": "",
    }


def validate_publish(form):
    """校验发布表单，返回 (清洗后的表单数据, 错误字典)。"""
    values = {
        "type": (form.get("type") or "").strip(),
        "title": (form.get("title") or "").strip(),
        "category": (form.get("category") or "").strip(),
        "location": (form.get("location") or "").strip(),
        "event_date": (form.get("event_date") or "").strip(),
        "description": (form.get("description") or "").strip(),
        "publisher_name": (form.get("publisher_name") or "").strip(),
        "contact_type": (form.get("contact_type") or "").strip(),
        "contact": (form.get("contact") or "").strip(),
    }
    errors = {}

    if values["type"] not in ITEM_TYPES:
        errors["type"] = "请选择“拾物招领”或“寻物启事”。"

    title = values["title"]
    if not title:
        errors["title"] = "请填写物品名称。"
    elif len(title) < 2:
        errors["title"] = "物品名称至少需要 2 个字符。"
    elif len(title) > 50:
        errors["title"] = "物品名称不能超过 50 个字符。"

    if values["category"] not in CATEGORIES:
        errors["category"] = "请选择物品分类。"

    location = values["location"]
    if not location:
        errors["location"] = "请填写拾到或丢失的地点。"
    elif len(location) < 2:
        errors["location"] = "地点至少需要 2 个字符。"
    elif len(location) > 60:
        errors["location"] = "地点不能超过 60 个字符。"

    raw_date = values["event_date"]
    if not raw_date:
        errors["event_date"] = "请选择拾到或丢失的日期。"
    else:
        try:
            event_day = date.fromisoformat(raw_date)
        except ValueError:
            errors["event_date"] = "日期格式不正确，请使用日期选择器重新选择。"
        else:
            if event_day > date.today():
                errors["event_date"] = "发生日期不能晚于今天。"
            else:
                values["event_date"] = event_day.isoformat()

    description = values["description"]
    if not description:
        errors["description"] = "请填写物品描述。"
    elif len(description) < 10:
        errors["description"] = "物品描述至少需要 10 个字符，方便大家辨认。"
    elif len(description) > 500:
        errors["description"] = "物品描述不能超过 500 个字符。"

    publisher = values["publisher_name"]
    if not publisher:
        errors["publisher_name"] = "请填写发布者称呼。"
    elif len(publisher) < 2:
        errors["publisher_name"] = "发布者称呼至少需要 2 个字符。"
    elif len(publisher) > 20:
        errors["publisher_name"] = "发布者称呼不能超过 20 个字符。"

    if values["contact_type"] not in CONTACT_TYPES:
        errors["contact_type"] = "请选择联系方式类型。"
    else:
        message = contact_error(values["contact_type"], values["contact"])
        if message:
            errors["contact"] = message

    return values, errors


def validate_claim(form):
    """校验认领 / 归还登记表单，返回 (清洗后的表单数据, 错误字典)。"""
    values = {
        "claimant_name": (form.get("claimant_name") or "").strip(),
        "student_id": (form.get("student_id") or "").strip(),
        "contact_type": (form.get("contact_type") or "").strip(),
        "contact": (form.get("contact") or "").strip(),
        "proof": (form.get("proof") or "").strip(),
    }
    errors = {}

    name = values["claimant_name"]
    if not name:
        errors["claimant_name"] = "请填写你的称呼。"
    elif len(name) < 2:
        errors["claimant_name"] = "称呼至少需要 2 个字符。"
    elif len(name) > 20:
        errors["claimant_name"] = "称呼不能超过 20 个字符。"

    student_id = values["student_id"]
    if not student_id:
        errors["student_id"] = "请填写学号或工号。"
    elif not STUDENT_ID_RE.fullmatch(student_id):
        errors["student_id"] = "学号 / 工号应为 6–20 位字母或数字。"

    if values["contact_type"] not in CONTACT_TYPES:
        errors["contact_type"] = "请选择联系方式类型。"
    else:
        message = contact_error(values["contact_type"], values["contact"])
        if message:
            errors["contact"] = message

    proof = values["proof"]
    if not proof:
        errors["proof"] = "请填写物品特征或归还线索。"
    elif len(proof) < 10:
        errors["proof"] = "请至少填写 10 个字符，方便对方核对。"
    elif len(proof) > 300:
        errors["proof"] = "物品特征或归还线索不能超过 300 个字符。"

    return values, errors


def validate_registration(form):
    """校验注册表单，返回可回填的数据和错误字典；不回填密码。"""
    username = (form.get("username") or "").strip().lower()
    display_name = (form.get("display_name") or "").strip()
    password = form.get("password") or ""
    password_confirm = form.get("password_confirm") or ""
    errors = {}

    if not username:
        errors["username"] = "请输入用户名。"
    elif not USERNAME_RE.fullmatch(username):
        errors["username"] = "用户名应为 3–20 位，以字母开头，只能包含字母、数字和下划线。"

    if not display_name:
        errors["display_name"] = "请输入显示称呼。"
    elif len(display_name) < 2:
        errors["display_name"] = "显示称呼至少需要 2 个字符。"
    elif len(display_name) > 20:
        errors["display_name"] = "显示称呼不能超过 20 个字符。"

    if not password:
        errors["password"] = "请输入密码。"
    elif len(password) < PASSWORD_MIN_LENGTH:
        errors["password"] = "密码长度至少为 {} 位。".format(PASSWORD_MIN_LENGTH)
    elif len(password) > PASSWORD_MAX_LENGTH:
        errors["password"] = "密码长度不能超过 {} 位。".format(PASSWORD_MAX_LENGTH)
    elif not (re.search(r"[A-Za-z]", password) and re.search(r"\d", password)):
        errors["password"] = "密码需同时包含字母和数字。"

    if not password_confirm:
        errors["password_confirm"] = "请再次输入密码。"
    elif password_confirm != password:
        errors["password_confirm"] = "两次输入的密码不一致。"

    return {"username": username, "display_name": display_name}, errors


def validate_login(form):
    """校验登录表单，密码只做非空检查，具体比对在路由中进行。"""
    username = (form.get("username") or "").strip().lower()
    password = form.get("password") or ""
    errors = {}
    if not username:
        errors["username"] = "请输入用户名。"
    if not password:
        errors["password"] = "请输入密码。"
    return {"username": username}, errors


# ---------- 模板公共变量 ----------
@app.context_processor
def inject_globals():
    return {
        "ITEM_TYPES": ITEM_TYPES,
        "CATEGORIES": CATEGORIES,
        "CONTACT_TYPES": CONTACT_TYPES,
        "status_label": status_label,
        "current_user": public_user(g.get("user")),
        "today": date.today().isoformat(),
        "current_year": date.today().year,
    }


# ---------- 账号：注册 / 登录 / 退出 ----------
@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user is not None:
        return redirect(url_for("profile"))

    next_url = safe_next_url(request.values.get("next"))

    if request.method == "POST":
        values, errors = validate_registration(request.form)
        if not errors:
            with DATA_LOCK:
                users = load_json(USERS_FILE, [])
                if find_user_by_username(users, values["username"]) is not None:
                    errors["username"] = "这个用户名已被注册，请换一个。"
                else:
                    user = {
                        "id": next_id(users),
                        "username": values["username"],
                        "display_name": values["display_name"],
                        # 只保存密码哈希，永远不保存明文密码。
                        "password_hash": generate_password_hash(
                            request.form.get("password", "")
                        ),
                        "created_at": now_text(),
                        "favorites": [],
                    }
                    users.append(user)
                    save_json(USERS_FILE, users)

        if errors:
            flash("注册失败：请检查下面标出的内容。", "error")
            return render_template(
                "register.html", form=values, errors=errors, next=next_url or ""
            )

        session.clear()
        session["user_id"] = user["id"]
        flash("注册成功，已为你自动登录。", "success")
        return redirect(next_url or url_for("profile"))

    return render_template(
        "register.html",
        form={"username": "", "display_name": ""},
        errors={},
        next=next_url or "",
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("profile"))

    next_url = safe_next_url(request.values.get("next"))

    if request.method == "POST":
        values, errors = validate_login(request.form)
        if not errors:
            users = load_json(USERS_FILE, [])
            user = find_user_by_username(users, values["username"])
            if user is None or not check_password_hash(
                user.get("password_hash", ""), request.form.get("password", "")
            ):
                errors["form"] = "用户名或密码错误，请重新输入。"

        if errors:
            flash("登录失败：请检查下面标出的内容。", "error")
            return render_template(
                "login.html", form=values, errors=errors, next=next_url or ""
            )

        session.clear()
        session["user_id"] = user["id"]
        flash("欢迎回来，{}！".format(user["display_name"]), "success")
        return redirect(next_url or url_for("profile"))

    return render_template(
        "login.html", form={"username": ""}, errors={}, next=next_url or ""
    )


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("已退出登录。", "success")
    return redirect(url_for("index"))


# ---------- 个人中心与收藏 ----------
@app.route("/profile")
@login_required
def profile():
    users = load_json(USERS_FILE, [])
    user = find_user(users, g.user["id"])
    if user is None:
        session.clear()
        flash("登录状态已失效，请重新登录。", "info")
        return redirect(url_for("login"))

    all_items = load_json(ITEMS_FILE, [])
    items_by_id = {item.get("id"): item for item in all_items}

    my_items = [item for item in all_items if item.get("user_id") == user["id"]]
    my_items.sort(
        key=lambda item: (str(item.get("created_at", "")), item.get("id", 0)),
        reverse=True,
    )

    my_claims = []
    for claim in load_json(CLAIMS_FILE, []):
        if claim.get("user_id") != user["id"]:
            continue
        item = items_by_id.get(claim.get("item_id"))
        if item is not None:
            my_claims.append({"claim": claim, "item": item, "meta": item_type_meta(item)})
    my_claims.sort(
        key=lambda row: (
            str(row["claim"].get("created_at", "")),
            row["claim"].get("id", 0),
        ),
        reverse=True,
    )

    favorites = []
    for favorite_id in reversed(user.get("favorites", [])):
        item = items_by_id.get(favorite_id)
        if item is not None:
            favorites.append(item)

    return render_template(
        "profile.html",
        profile_user=public_user(user),
        my_items=my_items,
        my_claims=my_claims,
        favorites=favorites,
    )


@app.route("/favorite/<int:item_id>", methods=["POST"])
@login_required
def toggle_favorite(item_id):
    next_url = safe_next_url(request.form.get("next"))
    fallback_url = url_for("detail", item_id=item_id)

    with DATA_LOCK:
        items = load_json(ITEMS_FILE, [])
        if find_item(items, item_id) is None:
            abort(404)

        users = load_json(USERS_FILE, [])
        user = find_user(users, g.user["id"])
        if user is None:
            session.clear()
            flash("登录状态已失效，请重新登录。", "info")
            return redirect(url_for("login", next=next_url or fallback_url))

        favorite_ids = []
        for value in user.get("favorites", []):
            try:
                favorite_ids.append(int(value))
            except (TypeError, ValueError):
                continue

        if item_id in favorite_ids:
            favorite_ids.remove(item_id)
            added = False
        else:
            favorite_ids.append(item_id)
            added = True

        user["favorites"] = favorite_ids
        save_json(USERS_FILE, users)

    if added:
        flash("已加入我的收藏。", "success")
    else:
        flash("已取消收藏。", "info")
    return redirect(next_url or fallback_url)


# ---------- 路由 1：首页 / 失物广场 ----------
@app.route("/")
def index():
    all_items = load_json(ITEMS_FILE, [])
    filters = parse_filters(request.args)
    items = filter_items(all_items, filters)
    stats = {
        "total": len(all_items),
        "open": sum(1 for item in all_items if item.get("status") == "open"),
        "claimed": sum(1 for item in all_items if item.get("status") == "claimed"),
    }
    return render_template(
        "index.html",
        items=items,
        stats=stats,
        filters=filters,
        has_filters=any(filters.values()),
    )


# ---------- 路由 2：信息详情（动态路由） ----------
@app.route("/item/<int:item_id>")
def detail(item_id):
    items = load_json(ITEMS_FILE, [])
    item = find_item(items, item_id)
    if item is None:
        abort(404)
    user = g.get("user")
    favorite_ids = user.get("favorites", []) if user else []
    return render_template(
        "detail.html",
        item=item,
        meta=item_type_meta(item),
        is_favorite=item_id in favorite_ids,
    )


# ---------- 路由 3：发布信息（GET 显示表单 / POST 提交） ----------
@app.route("/publish", methods=["GET", "POST"])
@login_required
def publish():
    if request.method == "POST":
        values, errors = validate_publish(request.form)
        if errors:
            flash("发布失败：请检查下面标出的内容。", "error")
            return render_template("publish.html", form=values, errors=errors)

        with DATA_LOCK:
            items = load_json(ITEMS_FILE, [])
            item = {
                "id": next_id(items),
                "user_id": g.user["id"],
                **values,
                "status": "open",
                "created_at": now_text(),
            }
            items.append(item)
            save_json(ITEMS_FILE, items)

        flash("发布成功！你的信息已经出现在失物广场，感谢你的热心。", "success")
        return redirect(url_for("detail", item_id=item["id"]))

    return render_template(
        "publish.html", form=blank_publish_form(g.user), errors={}
    )



# ---------- 路由 4：认领 / 归还登记（GET 显示表单 / POST 提交） ----------
@app.route("/claim/<int:item_id>", methods=["GET", "POST"])
@login_required
def claim(item_id):
    items = load_json(ITEMS_FILE, [])
    item = find_item(items, item_id)
    if item is None:
        abort(404)

    meta = item_type_meta(item)
    if item.get("status") != "open":
        flash("这条信息已经完成登记，无需重复提交。", "info")
        return redirect(url_for("detail", item_id=item_id))

    if item.get("user_id") == g.user["id"]:
        flash("不能认领自己发布的信息，请等待其他同学登记。", "error")
        return redirect(url_for("detail", item_id=item_id))

    if request.method == "POST":
        values, errors = validate_claim(request.form)
        if errors:
            flash("提交失败：请检查下面标出的内容。", "error")
            return render_template(
                "claim.html", item=item, meta=meta, form=values, errors=errors
            )

        with DATA_LOCK:
            items = load_json(ITEMS_FILE, [])
            current = find_item(items, item_id)
            if current is None:
                abort(404)
            if current.get("status") != "open":
                flash("这条信息已经完成登记，无需重复提交。", "info")
                return redirect(url_for("detail", item_id=item_id))

            claims = load_json(CLAIMS_FILE, [])
            claim_id = next_id(claims)
            timestamp = now_text()
            claims.append({
                "id": claim_id,
                "item_id": item_id,
                "user_id": g.user["id"],
                "claimant_name": values["claimant_name"],
                "student_id": values["student_id"],
                "contact_type": values["contact_type"],
                "contact": values["contact"],
                "proof": values["proof"],
                "created_at": timestamp,
                "status": "submitted",
            })
            current.update({
                "status": "claimed",
                "claimed_at": timestamp,
                "claim_id": claim_id,
                "claimed_by_name": values["claimant_name"],
                "claimed_contact_type": values["contact_type"],
                "claimed_contact": values["contact"],
            })
            # 先保存信息状态，再保存登记记录；详情页会展示登记人的联系方式。
            save_json(ITEMS_FILE, items)
            save_json(CLAIMS_FILE, claims)

        flash(meta["success"], "success")
        return redirect(url_for("detail", item_id=item_id))

    return render_template(
        "claim.html", item=item, meta=meta, form=blank_claim_form(g.user), errors={}
    )


# ---------- 路由 5：认领指南 ----------
@app.route("/guide")
def guide():
    return render_template("guide.html")



# ---------- 路由 6：JSON 接口（给移动端 / 小程序预留） ----------
@app.route("/api/items")
def api_items():
    items = load_json(ITEMS_FILE, [])
    filters = parse_filters(request.args)
    result = filter_items(items, filters)
    return jsonify({
        "code": 0,
        "count": len(result),
        "filters": filters,
        "items": result,
    })



@app.route("/api/items/<int:item_id>")
def api_item(item_id):
    items = load_json(ITEMS_FILE, [])
    item = find_item(items, item_id)
    if item is None:
        return jsonify({"code": 404, "message": "信息不存在"}), 404
    return jsonify({"code": 0, "item": item})




# ---------- 自定义 404 页面 ----------
@app.errorhandler(404)
def page_not_found(error):
    return render_template("404.html"), 404


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    debug = os.environ.get("FLASK_DEBUG", "1") == "1"
    app.run(host="127.0.0.1", port=port, debug=debug)

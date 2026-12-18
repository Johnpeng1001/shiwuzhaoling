# -*- coding: utf-8 -*-
"""失物招领项目的自动化测试。

运行：
    python -m unittest discover -s tests -v

测试使用临时目录中的 JSON 副本，不会改动 data/ 下的示例数据。
"""
import os
import shutil
import sys
import unittest
import uuid
from datetime import date, timedelta

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

import app as app_module  # noqa: E402


class LostFoundTestCase(unittest.TestCase):
    def setUp(self):
        # 放在项目目录内，且使用普通 os.makedirs，避免部分受限环境无法写入
        # 系统临时目录，或 tempfile 在 Windows 上生成限制性权限目录。
        self.tempdir = os.path.join(BASE_DIR, ".test-data-" + uuid.uuid4().hex)
        os.makedirs(self.tempdir)
        self.original_items_file = app_module.ITEMS_FILE
        self.original_claims_file = app_module.CLAIMS_FILE
        self.original_users_file = app_module.USERS_FILE
        app_module.ITEMS_FILE = os.path.join(self.tempdir, "items.json")
        app_module.CLAIMS_FILE = os.path.join(self.tempdir, "claims.json")
        app_module.USERS_FILE = os.path.join(self.tempdir, "users.json")
        shutil.copyfile(
            os.path.join(BASE_DIR, "data", "items.json"), app_module.ITEMS_FILE
        )
        shutil.copyfile(
            os.path.join(BASE_DIR, "data", "claims.json"), app_module.CLAIMS_FILE
        )
        shutil.copyfile(
            os.path.join(BASE_DIR, "data", "users.json"), app_module.USERS_FILE
        )
        app_module.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = app_module.app.test_client()

    def tearDown(self):
        app_module.ITEMS_FILE = self.original_items_file
        app_module.CLAIMS_FILE = self.original_claims_file
        app_module.USERS_FILE = self.original_users_file
        shutil.rmtree(self.tempdir, ignore_errors=True)

    # ---------- 测试辅助 ----------
    def text(self, response):
        return response.get_data(as_text=True)

    def load_items(self):
        return app_module.load_json(app_module.ITEMS_FILE, [])

    def load_claims(self):
        return app_module.load_json(app_module.CLAIMS_FILE, [])

    def load_users(self):
        return app_module.load_json(app_module.USERS_FILE, [])

    def register(self, username="testuser", display_name="测试同学",
                 password="Testpass123", password_confirm=None, next_url=None):
        data = {
            "username": username,
            "display_name": display_name,
            "password": password,
            "password_confirm": password if password_confirm is None else password_confirm,
        }
        if next_url:
            data["next"] = next_url
        return self.client.post("/register", data=data)

    def login(self, username="testuser", password="Testpass123", next_url=None):
        data = {"username": username, "password": password}
        if next_url:
            data["next"] = next_url
        return self.client.post("/login", data=data)

    def logout(self):
        return self.client.post("/logout")

    def valid_publish_form(self, **overrides):
        data = {
            "type": "found",
            "title": "测试：操场拾到一只黑色水杯",
            "category": "其他",
            "location": "东操场看台",
            "event_date": date.today().isoformat(),
            "description": "在操场看台捡到一只黑色保温杯，杯身贴着蓝色贴纸，请失主描述细节后联系认领。",
            "publisher_name": "测试同学",
            "contact_type": "phone",
            "contact": "13800138000",
        }
        data.update(overrides)
        return data

    def valid_claim_form(self, **overrides):
        data = {
            "claimant_name": "林同学",
            "student_id": "20260001",
            "contact_type": "wechat",
            "contact": "claim_demo_01",
            "proof": "耳机盒内侧有一道划痕，右耳耳机柄上贴着一枚小星星贴纸。",
        }
        data.update(overrides)
        return data

    # ---------- 首页与筛选 ----------
    def test_index_lists_items_and_stats(self):
        response = self.client.get("/")
        page = self.text(response)

        self.assertEqual(response.status_code, 200)
        self.assertIn("最新失物与拾物信息", page)
        self.assertIn("图书馆三楼拾到一副白色蓝牙耳机", page)
        self.assertIn("共 6 条信息", page)
        self.assertIn("件进行中", page)
        self.assertIn("件已完成", page)

    def test_search_and_filters(self):
        response = self.client.get("/", query_string={"q": "图书馆"})
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("图书馆三楼拾到一副白色蓝牙耳机", page)
        self.assertNotIn("食堂门口拾到一串钥匙", page)
        self.assertIn("已应用筛选", page)

        response = self.client.get(
            "/", query_string={"type": "lost", "status": "open"}
        )
        page = self.text(response)
        self.assertIn("寻找校园卡：学号尾号 0421", page)
        self.assertIn("寻找透明文件夹（内有实验报告）", page)
        self.assertNotIn("图书馆三楼拾到一副白色蓝牙耳机", page)
        self.assertNotIn("寻找《线性代数》笔记（内夹课程表）", page)

    def test_empty_search_result(self):
        response = self.client.get("/", query_string={"q": "完全不存在的关键词"})
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("没有找到符合条件的线索", page)

    # ---------- 注册、登录、退出 ----------
    def test_register_creates_hashed_account_and_logs_in(self):
        response = self.register()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/profile"))

        users = self.load_users()
        self.assertEqual(len(users), 1)
        user = users[0]
        self.assertEqual(user["username"], "testuser")
        self.assertEqual(user["display_name"], "测试同学")
        self.assertEqual(user["favorites"], [])
        self.assertTrue(user["created_at"])
        self.assertNotEqual(user["password_hash"], "Testpass123")
        self.assertNotIn("Testpass123", user["password_hash"])
        self.assertTrue(
            app_module.check_password_hash(user["password_hash"], "Testpass123")
        )

        page = self.text(self.client.get("/profile"))
        self.assertIn("个人中心", page)
        self.assertIn("测试同学", page)
        self.assertIn("我的发布", page)
        self.assertIn("我的认领", page)
        self.assertIn("我的收藏", page)

    def test_register_rejects_duplicate_username(self):
        self.register()
        self.logout()

        response = self.register(username="TESTUSER")
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("注册失败", page)
        self.assertIn("这个用户名已被注册", page)
        self.assertEqual(len(self.load_users()), 1)

    def test_register_validation_errors(self):
        response = self.register(
            username="1bad",
            display_name="A",
            password="short",
            password_confirm="different",
        )
        page = self.text(response)

        self.assertEqual(response.status_code, 200)
        self.assertIn("注册失败", page)
        self.assertIn("还有 4 项需要修改", page)
        self.assertIn("用户名应为 3–20 位", page)
        self.assertIn("显示称呼至少需要 2 个字符", page)
        self.assertIn("密码长度至少为 8 位", page)
        self.assertIn("两次输入的密码不一致", page)
        self.assertEqual(self.load_users(), [])

    def test_register_rejects_password_without_digit(self):
        response = self.register(password="abcdefgh")
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("密码需同时包含字母和数字", page)
        self.assertEqual(self.load_users(), [])

    def test_login_and_logout(self):
        self.register()
        self.logout()
        self.assertEqual(self.client.get("/profile").status_code, 302)

        response = self.login()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/profile"))

        page = self.text(self.client.get("/profile"))
        self.assertIn("欢迎回来，测试同学", page)
        self.assertIn("我的发布", page)

        response = self.logout()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/"))
        page = self.text(self.client.get("/"))
        self.assertIn("已退出登录", page)
        self.assertEqual(self.client.get("/profile").status_code, 302)

    def test_login_rejects_wrong_password(self):
        self.register()
        self.logout()

        response = self.login(password="Wrongpass123")
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("用户名或密码错误", page)
        self.assertEqual(self.client.get("/profile").status_code, 302)

    def test_login_redirects_only_to_safe_next(self):
        self.register()
        self.logout()

        response = self.login(next_url="/profile#my-posts")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/profile#my-posts"))
        self.logout()

        response = self.login(next_url="//evil.example/phish")
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("evil.example", response.headers["Location"])
        self.assertTrue(response.headers["Location"].endswith("/profile"))

    def test_protected_routes_redirect_anonymous_users(self):
        for path in ("/publish", "/profile", "/claim/1"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 302)
            location = response.headers["Location"]
            self.assertIn("/login", location)
            self.assertIn("next=", location)

        response = self.client.post("/favorite/1")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    # ---------- 发布 ----------
    def test_publish_valid_item(self):
        self.register()
        response = self.client.post("/publish", data=self.valid_publish_form())
        self.assertEqual(response.status_code, 302)
        self.assertIn("/item/7", response.headers["Location"])

        items = self.load_items()
        self.assertEqual(len(items), 7)
        new_item = items[-1]
        self.assertEqual(new_item["id"], 7)
        self.assertEqual(new_item["user_id"], 1)
        self.assertEqual(new_item["title"], "测试：操场拾到一只黑色水杯")
        self.assertEqual(new_item["status"], "open")
        self.assertTrue(new_item["created_at"])

        response = self.client.get(response.headers["Location"])
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("测试：操场拾到一只黑色水杯", page)
        self.assertIn("发布成功", page)
        self.assertIn("这是你发布的信息", page)

    def test_publish_validation_errors(self):
        self.register()
        data = self.valid_publish_form(
            title="x",
            category="",
            location="x",
            event_date=(date.today() + timedelta(days=1)).isoformat(),
            description="太短了",
            publisher_name="A",
            contact="12345",
        )
        response = self.client.post("/publish", data=data)
        page = self.text(response)

        self.assertEqual(response.status_code, 200)
        self.assertIn("发布失败", page)
        self.assertIn("还有 7 项需要修改", page)
        self.assertIn("物品名称至少需要 2 个字符", page)
        self.assertIn("请选择物品分类", page)
        self.assertIn("地点至少需要 2 个字符", page)
        self.assertIn("发生日期不能晚于今天", page)
        self.assertIn("物品描述至少需要 10 个字符", page)
        self.assertIn("发布者称呼至少需要 2 个字符", page)
        self.assertIn("请输入 11 位手机号", page)
        self.assertEqual(len(self.load_items()), 6)

    def test_publish_rejects_tampered_options(self):
        self.register()
        data = self.valid_publish_form(
            type="stolen", category="不存在的分类", contact_type="fax"
        )
        response = self.client.post("/publish", data=data)
        page = self.text(response)

        self.assertEqual(response.status_code, 200)
        self.assertIn("请选择“拾物招领”或“寻物启事”", page)
        self.assertIn("请选择物品分类", page)
        self.assertIn("请选择联系方式类型", page)
        self.assertEqual(len(self.load_items()), 6)

    def test_publish_validates_contact_by_type(self):
        self.register()
        data = self.valid_publish_form(contact_type="email", contact="not-an-email")
        response = self.client.post("/publish", data=data)
        self.assertEqual(response.status_code, 200)
        self.assertIn("请输入有效的邮箱地址", self.text(response))
        self.assertEqual(len(self.load_items()), 6)

    def test_publish_prefills_display_name(self):
        self.register()
        response = self.client.get("/publish")
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn('name="publisher_name"', page)
        self.assertIn('value="测试同学"', page)

    # ---------- 认领 / 归还 ----------
    def test_claim_marks_item_and_saves_record(self):
        self.register()
        response = self.client.post("/claim/1", data=self.valid_claim_form())
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/item/1"))

        items = self.load_items()
        item = app_module.find_item(items, 1)
        self.assertEqual(item["status"], "claimed")
        self.assertEqual(item["claimed_by_name"], "林同学")
        self.assertEqual(item["claimed_contact"], "claim_demo_01")
        self.assertTrue(item["claimed_at"])
        self.assertEqual(item["claim_id"], 3)

        claims = self.load_claims()
        self.assertEqual(len(claims), 3)
        new_claim = claims[-1]
        self.assertEqual(new_claim["item_id"], 1)
        self.assertEqual(new_claim["user_id"], 1)
        self.assertEqual(new_claim["contact"], "claim_demo_01")
        self.assertEqual(new_claim["status"], "submitted")

        page = self.text(self.client.get("/item/1"))
        self.assertIn("这件物品已认领", page)
        self.assertIn("林同学", page)
        self.assertIn("claim_demo_01", page)

    def test_claim_validation_errors(self):
        self.register()
        data = self.valid_claim_form(
            claimant_name="A",
            student_id="123",
            contact_type="phone",
            contact="12345",
            proof="太短了",
        )
        response = self.client.post("/claim/2", data=data)
        page = self.text(response)

        self.assertEqual(response.status_code, 200)
        self.assertIn("提交失败", page)
        self.assertIn("称呼至少需要 2 个字符", page)
        self.assertIn("学号 / 工号应为 6–20 位字母或数字", page)
        self.assertIn("请输入 11 位手机号", page)
        self.assertIn("请至少填写 10 个字符", page)
        self.assertEqual(app_module.find_item(self.load_items(), 2)["status"], "open")
        self.assertEqual(len(self.load_claims()), 2)

    def test_claim_prefills_display_name(self):
        self.register()
        response = self.client.get("/claim/2")
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("归还登记", page)
        self.assertIn("寻找校园卡：学号尾号 0421", page)
        self.assertIn('value="测试同学"', page)

    def test_claimed_item_cannot_be_claimed_again(self):
        self.register()
        response = self.client.get("/claim/3", follow_redirects=True)
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("已经完成登记，无需重复提交", page)
        self.assertEqual(len(self.load_claims()), 2)

        response = self.client.post(
            "/claim/3",
            data=self.valid_claim_form(
                claimant_name="另一位同学",
                student_id="20260002",
                contact_type="phone",
                contact="13900000000",
                proof="我也有一条一模一样的深蓝色围巾，末端的字母是 L。",
            ),
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("已经完成登记，无需重复提交", self.text(response))
        self.assertEqual(len(self.load_claims()), 2)

    def test_cannot_claim_own_item(self):
        self.register()
        response = self.client.post("/publish", data=self.valid_publish_form())
        self.assertEqual(response.status_code, 302)

        response = self.client.post(
            "/claim/7", data=self.valid_claim_form(), follow_redirects=True
        )
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("不能认领自己发布的信息", page)
        self.assertEqual(app_module.find_item(self.load_items(), 7)["status"], "open")
        self.assertEqual(len(self.load_claims()), 2)

    # ---------- 收藏与个人中心 ----------
    def test_favorite_toggle(self):
        self.register()
        response = self.client.post("/favorite/1", data={"next": "/item/1"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/item/1"))
        self.assertEqual(self.load_users()[0]["favorites"], [1])

        page = self.text(self.client.get("/item/1"))
        self.assertIn("已收藏", page)

        response = self.client.post(
            "/favorite/1", data={"next": "/item/1"}, follow_redirects=True
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("已取消收藏", self.text(response))
        self.assertEqual(self.load_users()[0]["favorites"], [])

        response = self.client.post("/favorite/999", data={"next": "/"})
        self.assertEqual(response.status_code, 404)

    def test_profile_shows_posts_claims_and_favorites(self):
        self.register()
        publish_response = self.client.post("/publish", data=self.valid_publish_form())
        self.assertEqual(publish_response.status_code, 302)

        response = self.client.post("/favorite/2", data={"next": "/item/2"})
        self.assertEqual(response.status_code, 302)

        response = self.client.post(
            "/claim/1",
            data=self.valid_claim_form(claimant_name="测试同学"),
        )
        self.assertEqual(response.status_code, 302)

        page = self.text(self.client.get("/profile"))
        self.assertEqual(self.client.get("/profile").status_code, 200)
        self.assertIn("测试：操场拾到一只黑色水杯", page)
        self.assertIn("图书馆三楼拾到一副白色蓝牙耳机", page)
        self.assertIn("寻找校园卡：学号尾号 0421", page)
        self.assertIn("我的发布", page)
        self.assertIn("我的认领", page)
        self.assertIn("我的收藏", page)
        self.assertIn("取消收藏", page)

    # ---------- 详情、指南、404、API ----------
    def test_detail_page_and_404(self):
        response = self.client.get("/item/1")
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("物品描述", page)
        self.assertIn("联系发布者", page)
        self.assertIn("我要认领", page)
        self.assertIn("登录后收藏", page)

        response = self.client.get("/item/999")
        page = self.text(response)
        self.assertEqual(response.status_code, 404)
        self.assertIn("这条线索走丢了", page)
        self.assertIn("404", page)

        self.register()
        self.assertEqual(self.client.get("/claim/999").status_code, 404)

    def test_guide_page(self):
        response = self.client.get("/guide")
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("四步，让失物更快回家", page)
        self.assertIn("线下交接的安全底线", page)

    def test_api_items_and_filters(self):
        response = self.client.get("/api/items")
        payload = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["code"], 0)
        self.assertEqual(payload["count"], 6)
        self.assertIn("图书馆三楼拾到一副白色蓝牙耳机", self.text(response))

        response = self.client.get(
            "/api/items", query_string={"type": "found", "status": "open"}
        )
        payload = response.get_json()
        self.assertEqual(payload["count"], 2)
        self.assertTrue(all(item["type"] == "found" for item in payload["items"]))
        self.assertTrue(all(item["status"] == "open" for item in payload["items"]))

    def test_api_single_item(self):
        response = self.client.get("/api/items/3")
        payload = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["code"], 0)
        self.assertEqual(payload["item"]["status"], "claimed")

        response = self.client.get("/api/items/999")
        payload = response.get_json()
        self.assertEqual(response.status_code, 404)
        self.assertEqual(payload["code"], 404)


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""失物招领项目的自动化测试。

运行：
    python -m unittest discover -s tests -v

测试使用临时目录中的 JSON 副本，不会改动 data/ 下的示例数据。
"""
import os
import re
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
        app_module.ITEMS_FILE = os.path.join(self.tempdir, "items.json")
        app_module.CLAIMS_FILE = os.path.join(self.tempdir, "claims.json")
        shutil.copyfile(
            os.path.join(BASE_DIR, "data", "items.json"), app_module.ITEMS_FILE
        )
        shutil.copyfile(
            os.path.join(BASE_DIR, "data", "claims.json"), app_module.CLAIMS_FILE
        )
        app_module.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = app_module.app.test_client()

    def tearDown(self):
        app_module.ITEMS_FILE = self.original_items_file
        app_module.CLAIMS_FILE = self.original_claims_file
        shutil.rmtree(self.tempdir, ignore_errors=True)

    # ---------- 测试辅助 ----------
    def text(self, response):
        return response.get_data(as_text=True)

    def load_items(self):
        return app_module.load_json(app_module.ITEMS_FILE, [])

    def load_claims(self):
        return app_module.load_json(app_module.CLAIMS_FILE, [])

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

    def login_publisher(self, code):
        return self.client.post("/publisher", data={"manage_code": code})

    def edit_form_for(self, item_id, **overrides):
        item = app_module.find_item(self.load_items(), item_id)
        data = app_module.publish_form_from_item(item)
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

    # ---------- 发布 ----------
    def test_publish_valid_item(self):
        response = self.client.post("/publish", data=self.valid_publish_form())
        self.assertEqual(response.status_code, 302)
        self.assertIn("/item/7", response.headers["Location"])

        items = self.load_items()
        self.assertEqual(len(items), 7)
        new_item = items[-1]
        self.assertEqual(new_item["id"], 7)
        self.assertEqual(new_item["title"], "测试：操场拾到一只黑色水杯")
        self.assertEqual(new_item["status"], "open")
        self.assertTrue(new_item["created_at"])

        response = self.client.get(response.headers["Location"])
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("测试：操场拾到一只黑色水杯", page)
        self.assertIn("发布成功", page)

    def test_publish_validation_errors(self):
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
        data = self.valid_publish_form(contact_type="email", contact="not-an-email")
        response = self.client.post("/publish", data=data)
        self.assertEqual(response.status_code, 200)
        self.assertIn("请输入有效的邮箱地址", self.text(response))
        self.assertEqual(len(self.load_items()), 6)

    # ---------- 发布者管理 ----------
    def test_publisher_access_page_and_bad_codes(self):
        response = self.client.get("/publisher")
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("输入发布者管理码", page)

        response = self.client.post("/publisher", data={"manage_code": "ABCD-EFGH"})
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("管理码不正确", page)

        response = self.client.post("/publisher", data={"manage_code": "123"})
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("管理码应为 8 位", page)

        response = self.client.get("/publisher/manage")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/publisher"))

        # 小写、去掉连字符也能识别同一枚管理码。
        response = self.client.post("/publisher", data={"manage_code": "demo0001"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/publisher/manage"))

    def test_publisher_manage_lists_only_own_items(self):
        self.login_publisher("DEMO-0001")
        response = self.client.get("/publisher/manage")
        page = self.text(response)

        self.assertEqual(response.status_code, 200)
        self.assertIn("我的发布", page)
        self.assertIn("图书馆三楼拾到一副白色蓝牙耳机", page)
        self.assertIn("/publisher/items/1/edit", page)
        self.assertNotIn("寻找校园卡：学号尾号 0421", page)
        self.assertNotIn("/publisher/items/2/edit", page)

        own_detail = self.text(self.client.get("/item/1"))
        self.assertIn("这是你发布的信息", own_detail)
        self.assertIn("编辑这条信息", own_detail)
        other_detail = self.text(self.client.get("/item/2"))
        self.assertNotIn("这是你发布的信息", other_detail)

    def test_publisher_can_edit_own_found_item(self):
        self.login_publisher("DEMO-0001")
        before = app_module.find_item(self.load_items(), 1)

        response = self.client.get("/publisher/items/1/edit")
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("修改这条失物 / 拾物信息", page)
        self.assertIn("信息类型发布后不可修改", page)
        self.assertIn("图书馆三楼拾到一副白色蓝牙耳机", page)

        data = self.edit_form_for(
            1,
            title="图书馆三楼拾到一副白色蓝牙耳机（已更新）",
            location="图书馆三楼自习区 7 号桌",
            description="更新后的描述：耳机仍在图书馆一楼服务台，请失主描述耳机盒内侧划痕等细节后认领。",
            contact_type="email",
            contact="li_updated@example.com",
        )
        response = self.client.post("/publisher/items/1/edit", data=data)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/publisher/manage"))

        page = self.text(self.client.get(response.headers["Location"]))
        self.assertIn("修改已保存", page)
        self.assertIn("图书馆三楼拾到一副白色蓝牙耳机（已更新）", page)

        after = app_module.find_item(self.load_items(), 1)
        self.assertEqual(after["title"], "图书馆三楼拾到一副白色蓝牙耳机（已更新）")
        self.assertEqual(after["location"], "图书馆三楼自习区 7 号桌")
        self.assertEqual(after["contact"], "li_updated@example.com")
        self.assertEqual(after["status"], "open")
        self.assertEqual(after["type"], "found")
        self.assertEqual(after["created_at"], before["created_at"])
        self.assertEqual(after["publisher_id"], before["publisher_id"])
        self.assertEqual(after["manage_code_hash"], before["manage_code_hash"])
        self.assertTrue(after["updated_at"])

        detail_page = self.text(self.client.get("/item/1"))
        self.assertIn("图书馆三楼拾到一副白色蓝牙耳机（已更新）", detail_page)
        self.assertIn("更新于", detail_page)

    def test_publisher_can_edit_own_lost_item_and_keeps_claim_record(self):
        self.login_publisher("DEMO-0005")
        before = app_module.find_item(self.load_items(), 5)
        claims_before = self.load_claims()

        data = self.edit_form_for(
            5,
            title="寻找《线性代数》笔记（已补充线索）",
            location="教学楼 B 座 204 教室第三排",
            description="补充说明：笔记封面右下角写着“周”字，内夹本学期课程表，可能落在第三排课桌抽屉里。",
            contact_type="phone",
            contact="13800138000",
        )
        response = self.client.post("/publisher/items/5/edit", data=data)
        self.assertEqual(response.status_code, 302)

        after = app_module.find_item(self.load_items(), 5)
        self.assertEqual(after["title"], "寻找《线性代数》笔记（已补充线索）")
        self.assertEqual(after["type"], "lost")
        self.assertEqual(after["status"], "claimed")
        self.assertEqual(after["claim_id"], before["claim_id"])
        self.assertEqual(after["claimed_by_name"], before["claimed_by_name"])
        self.assertEqual(after["claimed_at"], before["claimed_at"])
        self.assertEqual(after["created_at"], before["created_at"])
        self.assertEqual(after["publisher_id"], before["publisher_id"])
        self.assertTrue(after["updated_at"])
        self.assertEqual(self.load_claims(), claims_before)

    def test_publisher_cannot_edit_another_publishers_item(self):
        response = self.client.get("/publisher/items/2/edit")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/publisher"))

        self.login_publisher("DEMO-0001")
        before = app_module.find_item(self.load_items(), 2)

        response = self.client.get("/publisher/items/2/edit")
        page = self.text(response)
        self.assertEqual(response.status_code, 403)
        self.assertIn("只能编辑自己的发布", page)
        self.assertIn("403", page)

        response = self.client.post(
            "/publisher/items/2/edit",
            data=self.edit_form_for(2, title="被篡改的标题"),
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            app_module.find_item(self.load_items(), 2)["title"], before["title"]
        )

    def test_publisher_edit_validation_and_type_is_immutable(self):
        self.login_publisher("DEMO-0001")
        before = app_module.find_item(self.load_items(), 1)

        bad_data = self.edit_form_for(
            1, title="x", description="太短", contact_type="phone", contact="12345"
        )
        response = self.client.post("/publisher/items/1/edit", data=bad_data)
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("保存失败", page)
        self.assertIn("物品名称至少需要 2 个字符", page)
        self.assertIn("物品描述至少需要 10 个字符", page)
        self.assertIn("请输入 11 位手机号", page)
        self.assertEqual(
            app_module.find_item(self.load_items(), 1)["title"], before["title"]
        )

        # 即使请求里把 type 改成 lost，服务端也保持原来的 found。
        good_data = self.edit_form_for(
            1, type="lost", title="图书馆三楼拾到一副白色蓝牙耳机（类型不变）"
        )
        response = self.client.post("/publisher/items/1/edit", data=good_data)
        self.assertEqual(response.status_code, 302)
        after = app_module.find_item(self.load_items(), 1)
        self.assertEqual(after["type"], "found")
        self.assertEqual(after["title"], "图书馆三楼拾到一副白色蓝牙耳机（类型不变）")

    def test_first_publish_creates_manage_code_and_dashboard(self):
        response = self.client.post("/publish", data=self.valid_publish_form())
        self.assertEqual(response.status_code, 302)
        page = self.text(self.client.get(response.headers["Location"]))
        self.assertIn("发布成功", page)
        self.assertIn("发布者管理码是", page)
        self.assertIn("这是你发布的信息", page)

        match = re.search(r"发布者管理码是 ([A-Z0-9-]+)", page)
        self.assertIsNotNone(match)
        code = match.group(1)
        self.assertEqual(len(app_module.normalize_manage_code(code)), 8)

        new_item = app_module.find_item(self.load_items(), 7)
        self.assertTrue(new_item["publisher_id"])
        self.assertTrue(new_item["manage_code_hash"])
        self.assertNotIn("manage_code", new_item)
        self.assertNotIn(code, new_item["manage_code_hash"])

        page = self.text(self.client.get("/publisher/manage"))
        self.assertIn("测试：操场拾到一只黑色水杯", page)

        response = self.client.post("/publisher/logout")
        self.assertEqual(response.status_code, 302)
        response = self.client.get("/publisher/manage")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/publisher"))

        # 退出后凭发布时拿到的管理码重新登录，仍能看到同一条信息。
        response = self.client.post("/publisher", data={"manage_code": code.lower()})
        self.assertEqual(response.status_code, 302)
        page = self.text(self.client.get("/publisher/manage"))
        self.assertIn("测试：操场拾到一只黑色水杯", page)

    def test_publishing_while_logged_in_reuses_publisher_identity(self):
        self.login_publisher("DEMO-0001")
        original = app_module.find_item(self.load_items(), 1)

        response = self.client.post("/publish", data=self.valid_publish_form())
        self.assertEqual(response.status_code, 302)
        new_item = app_module.find_item(self.load_items(), 7)
        self.assertEqual(new_item["publisher_id"], original["publisher_id"])
        self.assertEqual(new_item["manage_code_hash"], original["manage_code_hash"])

        page = self.text(self.client.get("/publisher/manage"))
        self.assertIn("图书馆三楼拾到一副白色蓝牙耳机", page)
        self.assertIn("测试：操场拾到一只黑色水杯", page)
        self.assertNotIn("寻找校园卡：学号尾号 0421", page)

    def test_api_hides_publisher_credentials(self):
        payload = self.client.get("/api/items").get_json()
        for item in payload["items"]:
            self.assertNotIn("publisher_id", item)
            self.assertNotIn("manage_code_hash", item)

        payload = self.client.get("/api/items/1").get_json()
        self.assertNotIn("publisher_id", payload["item"])
        self.assertNotIn("manage_code_hash", payload["item"])

        page = self.text(self.client.get("/item/1"))
        self.assertNotIn("manage_code_hash", page)
        self.assertNotIn("publisher_id", page)

    # ---------- 认领 / 归还 ----------
    def test_claim_marks_item_and_saves_record(self):
        data = {
            "claimant_name": "林同学",
            "student_id": "20260001",
            "contact_type": "wechat",
            "contact": "claim_demo_01",
            "proof": "耳机盒内侧有一道划痕，右耳耳机柄上贴着一枚小星星贴纸。",
        }
        response = self.client.post("/claim/1", data=data)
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
        self.assertEqual(new_claim["contact"], "claim_demo_01")
        self.assertEqual(new_claim["status"], "submitted")

        page = self.text(self.client.get("/item/1"))
        self.assertIn("这件物品已认领", page)
        self.assertIn("林同学", page)
        self.assertIn("claim_demo_01", page)

    def test_claim_validation_errors(self):
        data = {
            "claimant_name": "A",
            "student_id": "123",
            "contact_type": "phone",
            "contact": "12345",
            "proof": "太短了",
        }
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

    def test_claimed_item_cannot_be_claimed_again(self):
        response = self.client.get("/claim/3", follow_redirects=True)
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("已经完成登记，无需重复提交", page)
        self.assertEqual(len(self.load_claims()), 2)

        data = {
            "claimant_name": "另一位同学",
            "student_id": "20260002",
            "contact_type": "phone",
            "contact": "13900000000",
            "proof": "我也有一条一模一样的深蓝色围巾，末端的字母是 L。",
        }
        response = self.client.post("/claim/3", data=data, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("已经完成登记，无需重复提交", self.text(response))
        self.assertEqual(len(self.load_claims()), 2)

    def test_claim_form_page(self):
        response = self.client.get("/claim/2")
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("归还登记", page)
        self.assertIn("寻找校园卡：学号尾号 0421", page)

    # ---------- 详情、指南、404、API ----------
    def test_detail_page_and_404(self):
        response = self.client.get("/item/1")
        page = self.text(response)
        self.assertEqual(response.status_code, 200)
        self.assertIn("物品描述", page)
        self.assertIn("联系发布者", page)
        self.assertIn("我要认领", page)

        response = self.client.get("/item/999")
        page = self.text(response)
        self.assertEqual(response.status_code, 404)
        self.assertIn("这条线索走丢了", page)
        self.assertIn("404", page)

        response = self.client.get("/claim/999")
        self.assertEqual(response.status_code, 404)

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

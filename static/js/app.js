/* 找到啦 · 渐进增强脚本：字数统计、联系方式提示、类型卡片选中态 */
(function () {
    "use strict";

    // 1. 字数统计
    document.querySelectorAll("[data-count-for]").forEach(function (counter) {
        var field = document.getElementById(counter.dataset.countFor);
        if (!field) {
            return;
        }
        var max = parseInt(counter.dataset.max, 10) || field.maxLength;

        function updateCounter() {
            counter.textContent = field.value.length + " / " + max;
            counter.classList.toggle("is-near", field.value.length >= max * 0.9);
        }

        field.addEventListener("input", updateCounter);
        updateCounter();
    });

    // 2. 联系方式类型变化时，同步输入提示与键盘类型
    var contactPlaceholders = {
        phone: "请输入 11 位手机号，例如 13800138000",
        wechat: "请输入微信号，例如 campus_find_demo",
        email: "请输入邮箱，例如 name@example.com"
    };
    var contactHints = {
        phone: "手机号需为 11 位数字。",
        wechat: "微信号需以字母开头，长度 6–20 位。",
        email: "请输入常用邮箱，例如 name@example.com。"
    };

    document.querySelectorAll("[data-contact-type]").forEach(function (select) {
        var form = select.closest("form");
        var input = form ? form.querySelector("[data-contact-input]") : null;
        var hint = form ? form.querySelector("[data-contact-hint]") : null;
        if (!input) {
            return;
        }

        function updateContactField() {
            var type = select.value;
            input.placeholder = contactPlaceholders[type] || "请输入联系方式";
            if (hint) {
                hint.textContent = contactHints[type] || "请填写可以联系到你的方式。";
            }
            input.inputMode = type === "phone" ? "numeric" : (type === "email" ? "email" : "text");
        }

        select.addEventListener("change", updateContactField);
        updateContactField();
    });

    // 3. 发布类型卡片：选中时切换高亮样式
    var typeRadios = document.querySelectorAll(".type-radio");
    typeRadios.forEach(function (radio) {
        radio.addEventListener("change", function () {
            document.querySelectorAll(".type-option").forEach(function (option) {
                var optionRadio = option.querySelector(".type-radio");
                option.classList.toggle("is-selected", Boolean(optionRadio && optionRadio.checked));
            });
        });
    });

    // 4. 发布者管理码：输入时自动转为大写，便于核对
    document.querySelectorAll("[data-manage-code]").forEach(function (input) {
        input.addEventListener("input", function () {
            input.value = input.value.toUpperCase();
        });
    });
})();

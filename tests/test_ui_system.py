# -*- coding: utf-8 -*-
"""v3.0.01 UI 重构的回归测试（设计系统 / 模板迁移 / 主题契约 / 抽屉开关）。

这些测试不依赖 Flask 运行：直接读仓库里的 CSS / 模板 / JS 文本做契约检查，
防止以后有人把 token 写回硬编码、或者把抽屉开关按钮又改没了。
"""
import io
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TPL = os.path.join(ROOT, "2.0.0", "templates")
CSS = os.path.join(ROOT, "2.0.0", "static", "css")
PLUGINS = os.path.join(ROOT, "2.0.0", "plugins")
STATIC = os.path.join(ROOT, "2.0.0", "static")


def read(path):
    with io.open(path, encoding="utf-8") as f:
        return f.read()


CORE_TOKENS = [
    "--primary", "--primary-dark", "--danger", "--bg", "--card",
    "--text", "--muted", "--border", "--radius", "--shadow",
]
NEW_TOKENS = [
    "--on-primary", "--text-2", "--text-3", "--surface-2", "--surface-3",
    "--primary-soft", "--primary-soft-text", "--primary-soft-border",
    "--danger-soft", "--danger-soft-text", "--danger-border",
    "--success-soft", "--success-text", "--warn-soft", "--warn-text",
    "--primary-ring", "--topbar-bg", "--topbar-text", "--topbar-btn-bg",
    "--drawer-bg", "--drawer-text", "--drawer-active-bg", "--edge-tab-bg",
    "--modal-bg", "--table-head-text", "--selection-bg",
]

MIGRATED = ["index.html", "login.html", "plugins.html", "roster.html",
            "settings.html", "settings_control.html", "settings_network.html",
            "settings_personal.html", "settings_tunnel.html", "account.html",
            "admin.html", "files.html", "monitor.html", "remote.html",
            "update.html", "password.html", "plugins_denied.html",
            "cert.html", "activate.html", "pair.html", "logs.html"]

THEMES = ["bloomcat", "fur-restrained", "nightpack", "office-light", "poolside", "cinnabar", "midnight-rose"]


class DesignTokensTest(unittest.TestCase):
    def test_tokens_file_exists(self):
        self.assertTrue(os.path.isfile(os.path.join(CSS, "tokens.css")))

    def test_core_tokens_present(self):
        css = read(os.path.join(CSS, "tokens.css"))
        for t in CORE_TOKENS:
            self.assertIn(t, css, "缺核心 token %s" % t)
        for t in NEW_TOKENS:
            self.assertIn(t, css, "缺语义 token %s" % t)

    def test_asset_bundle_files_exist(self):
        """_assets.html 里引用的每个文件都必须在磁盘上。"""
        html = read(os.path.join(TPL, "_assets.html"))
        for href in re.findall(r'href="(/static/[^"?]+)', html):
            path = os.path.join(ROOT, "2.0.0", href.lstrip("/").replace("/", os.sep))
            self.assertTrue(os.path.isfile(path), "引用了不存在的资源 %s" % href)

    def test_no_hardcoded_colors_in_components(self):
        """组件层（components/layout/base）不应再出现裸的 #hex 颜色。"""
        for name in ("components.css", "layout.css", "base.css"):
            s = read(os.path.join(CSS, name))
            # 去掉注释再查
            s = re.sub(r"/\*.*?\*/", "", s, flags=re.S)
            hexes = re.findall(r"#[0-9a-fA-F]{3,8}\b", s)
            self.assertEqual(hexes, [], "%s 里还有裸颜色：%s" % (name, hexes[:8]))

    def test_theme_contract(self):
        """每个主题都必须在 html[data-theme] 上声明全部核心色板。"""
        for tid in THEMES:
            css = read(os.path.join(PLUGINS, tid, "theme.css"))
            m = re.search(r'html\[data-theme="%s"\]\s*\{(.*?)\}' % re.escape(tid), css, re.S)
            self.assertIsNotNone(m, "%s 没有 html[data-theme] token 块" % tid)
            block = m.group(1)
            for t in CORE_TOKENS:
                self.assertIn(t, block, "%s 主题缺 %s" % (tid, t))

    def test_dark_themes_set_color_scheme(self):
        for tid in ("nightpack", "poolside", "fur-restrained", "midnight-rose"):
            css = read(os.path.join(PLUGINS, tid, "theme.css"))
            self.assertIn("color-scheme: dark", css.replace("color-scheme:dark", "color-scheme: dark"),
                          "%s 应声明 color-scheme: dark" % tid)

    def test_no_unclosed_braces(self):
        for name in os.listdir(CSS):
            if name.endswith(".css"):
                s = read(os.path.join(CSS, name))
                self.assertEqual(s.count("{"), s.count("}"), name)
        for sub in ("pages",):
            for name in os.listdir(os.path.join(CSS, sub)):
                if name.endswith(".css"):
                    s = read(os.path.join(CSS, sub, name))
                    self.assertEqual(s.count("{"), s.count("}"), name)


class TemplateMigrationTest(unittest.TestCase):
    def test_migrated_pages_use_assets_include(self):
        for name in MIGRATED:
            s = read(os.path.join(TPL, name))
            self.assertIn('include "_assets.html"', s, "%s 还没接新设计系统" % name)

    def test_migrated_pages_have_no_inline_style(self):
        for name in MIGRATED:
            s = read(os.path.join(TPL, name))
            self.assertNotIn("<style", s, "%s 里还有内联 <style>" % name)

    def test_every_migrated_page_has_drawer_toggle(self):
        """每个带顶栏的迁移页都要有抽屉开关按钮 #btn-apps（登录页没有顶栏，不算）。"""
        for name in MIGRATED:
            s = read(os.path.join(TPL, name))
            if "<header" not in s:
                continue          # 登录页 / 证书页等没有顶栏的整页，不算
            self.assertIn('id="btn-apps"', s, "%s 缺抽屉开关按钮" % name)

    def test_drawer_partial_has_toggle_targets(self):
        s = read(os.path.join(TPL, "_drawer.html"))
        for need in ('id="drawer-mask"', 'id="app-drawer"', 'id="drawer-close"',
                     'id="edge-hot"', 'id="edge-tab"'):
            self.assertIn(need, s)

    def test_shell_uses_shared_drawer(self):
        s = read(os.path.join(TPL, "_shell.html"))
        self.assertIn('include "_drawer.html"', s)
        self.assertIn("shell.js", s)

    def test_shell_js_keeps_hover_and_toggle(self):
        s = read(os.path.join(STATIC, "shell.js"))
        self.assertIn("btn-apps", s)
        self.assertIn("mousemove", s)          # 左缘悬停还在
        self.assertIn("clientX <= 16", s)
        self.assertIn("hover: hover", s)        # 触屏不启用 hover
        self.assertIn("drawer-open", s)

    def test_old_drawer_js_removed(self):
        """app.js / settings.js 里不应再各自绑一套抽屉逻辑。"""
        app = read(os.path.join(STATIC, "app.js"))
        self.assertNotIn("右上角应用启动器", app)
        self.assertNotIn("主页左边缘", app)
        st = read(os.path.join(STATIC, "settings.js"))
        self.assertNotIn("左边缘悬停出应用列表", st)

    def test_plugsys_dark_hack_removed(self):
        css = read(os.path.join(STATIC, "plugsys.css"))
        js = read(os.path.join(STATIC, "plugsys.js"))
        self.assertNotIn(".pls-dark", css)
        self.assertNotIn("markDrawerTheme", js)


class ShellRuntimeAndLayoutTest(unittest.TestCase):
    """2026-12-18 补：抽屉脚本必须在 DOM 之后执行、每页真有抽屉、aria 状态同步、设置卡片包住字段。"""

    def test_shell_script_is_deferred(self):
        s = read(os.path.join(TPL, "_shell.html"))
        m = re.search(r'<script[^>]*src="/static/shell\.js[^"]*"[^>]*>', s)
        self.assertIsNotNone(m)
        self.assertIn("defer", m.group(0), "_shell.html 在 DOM 之前加载 shell.js，必须 defer")

    def test_pages_with_toggle_have_drawer_and_controller(self):
        for name in MIGRATED:
            s = read(os.path.join(TPL, name))
            if 'id="btn-apps"' not in s:
                continue
            has_shell_include = 'include "_shell.html"' in s
            self.assertTrue(has_shell_include or 'include "_drawer.html"' in s,
                            "%s 有抽屉开关按钮却没有抽屉" % name)
            self.assertTrue(has_shell_include or "shell.js" in s,
                            "%s 有抽屉开关按钮却没有加载 shell.js" % name)

    def test_drawer_accessibility_state_sync(self):
        s = read(os.path.join(STATIC, "shell.js"))
        for token in ("aria-hidden", "aria-expanded", "inert", "aria-controls", ".focus()"):
            self.assertIn(token, s, "shell.js 缺抽屉无障碍状态同步: %s" % token)

    def test_settings_body_card_wraps_every_field(self):
        pages = ["settings.html", "settings_personal.html", "settings_network.html",
                 "settings_control.html", "settings_tunnel.html"]
        for name in pages:
            s = read(os.path.join(TPL, name))
            body = s[s.find("<body"):]
            body = re.sub(r"<script\b.*?</script>", "", body, flags=re.S)
            depth = 0
            min_depth = 0
            card_at = None
            for ln in body.splitlines():
                depth += len(re.findall(r"<div\b", ln)) - len(re.findall(r"</div>", ln))
                min_depth = min(min_depth, depth)
                if 'id="settings-body"' in ln:
                    card_at = depth
                if 'id="set-' in ln or 'id="btn-save-settings"' in ln:
                    self.assertGreaterEqual(depth, 2, "%s: %s 落在设置卡片外面" % (name, ln.strip()[:60]))
            self.assertGreaterEqual(min_depth, 0, name + " 的 div 提前闭合")
            self.assertEqual(depth, 0, name + " 的 div 未配平")
            self.assertEqual(card_at, 2, name + " 的设置卡片不在 wrap 内")

    def test_phone_single_column_rule(self):
        s = read(os.path.join(CSS, "pages", "index.css"))
        self.assertIn("@media (max-width: 720px)", s)
        self.assertIn(".layout { grid-template-columns: 1fr;", s)

    def test_touch_target_rule_exists(self):
        s = read(os.path.join(CSS, "components.css"))
        self.assertIn("@media (pointer: coarse)", s)
        self.assertIn("min-height: 44px", s)
        self.assertIn("@media (pointer: coarse)", read(os.path.join(CSS, "layout.css")))
        self.assertIn("@media (pointer: coarse)", read(os.path.join(CSS, "pages", "plugins.css")))


if __name__ == "__main__":
    unittest.main(verbosity=2)

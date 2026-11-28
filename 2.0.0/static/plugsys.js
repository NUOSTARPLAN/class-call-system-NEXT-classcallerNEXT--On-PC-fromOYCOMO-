/* 插件系统前端引导：
 * 1) 把启用的插件注册的按钮插到顶栏；
 * 2) 管理员多一个「🧩 插件」入口；
 * 3) 有卡片插件的页面（目前是主页）把卡片拉下来插进 #plugin-widgets。
 * 数据来源：页面 <head> 里的 #plugsys-boot（服务端注入的 JSON，避免每个页面多一次请求）。
 */
(function () {
  "use strict";

  var boot = {};
  try {
    var bootEl = document.getElementById("plugsys-boot");
    if (bootEl) { boot = JSON.parse(bootEl.textContent || "{}") || {}; }
  } catch (e) { boot = {}; }

  function bar() {
    return document.querySelector(".topbar-actions") ||
      document.querySelector(".topbar-right") || null;
  }

  function makeButton(href, text, title, target) {
    var a = document.createElement("a");
    a.className = "btn ghost";
    a.href = href;
    a.textContent = text;
    if (title) { a.title = title; }
    if (target === "_blank") { a.target = "_blank"; a.rel = "noopener"; }
    return a;
  }

  function addNav() {
    var box = bar();
    if (!box || !boot.logged_in) { return; }
    // 监控/远程控制是全屏任务页，别往顶栏塞插件按钮（手机上会挤掉主操作）
    var path = (location.pathname || "").replace(/\/+$/, "") || "/";
    if (path === "/monitor" || path === "/remote") { return; }
    var items = boot.nav || [];
    items.forEach(function (item) {
      if (!item || !item.url) { return; }
      var btn = makeButton(item.url,
        (item.icon ? item.icon + " " : "") + item.label,
        "插件：" + (item.plugin || ""), item.target);
      btn.setAttribute("data-plugin-nav", item.plugin || "");
      if (item.admin_only && !boot.is_admin) { return; }
      box.appendChild(btn);
    });
    if (boot.is_admin) {
      var onPluginsPage = (location.pathname || "").replace(/\/+$/, "") === "/plugins";
      if (!onPluginsPage) {
        box.appendChild(makeButton("/plugins", "🧩 插件", "插件管理（管理员）"));
      }
    }
  }

  function widgetShell(item) {
    var sec = document.createElement("section");
    sec.className = "panel plugin-widget";
    sec.setAttribute("data-plugin-widget", item.id || "");

    var head = document.createElement("div");
    head.className = "panel-head";
    var h2 = document.createElement("h2");
    h2.textContent = (item.icon ? item.icon + " " : "") + (item.title || item.name || "插件");
    head.appendChild(h2);
    sec.appendChild(head);

    var body = document.createElement("div");
    body.className = "plugin-widget-body";
    body.innerHTML = item.html || "";
    sec.appendChild(body);
    return sec;
  }

  function loadWidgets() {
    var box = document.getElementById("plugin-widgets");
    if (!box || !boot.logged_in) { return; }
    fetch("/api/plugins/widgets?page=index", {
      credentials: "same-origin",
      headers: { "Accept": "application/json" }
    }).then(function (r) { return r.json(); }).then(function (data) {
      if (!data || !data.ok || !data.items) { return; }
      box.innerHTML = "";
      data.items.forEach(function (item) { box.appendChild(widgetShell(item)); });
      // 通知插件脚本：卡片已经插进 DOM，可以初始化了
      document.dispatchEvent(new CustomEvent("plugsys:widgets", {
        detail: { count: data.items.length }
      }));
    }).catch(function () { /* 插件卡片失败不影响主页面 */ });
  }

  function start() {
    addNav();
    loadWidgets();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }

  window.Plugsys = {
    boot: boot,
    reloadWidgets: loadWidgets,
    navItems: function () { return (boot.nav || []).slice(); }
  };
})();

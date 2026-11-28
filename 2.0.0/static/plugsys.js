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
    if (!boot.logged_in) { return; }
    var path = (location.pathname || "").replace(/\/+$/, "") || "/";
    var items = (boot.nav || []).filter(function (item) {
      if (!item || !item.url) { return false; }
      if (item.admin_only && !boot.is_admin) { return false; }
      return true;
    });
    var showAdmin = boot.is_admin && path !== "/plugins";

    // 2.0.37 起主界面改成"左侧应用抽屉"，插件按钮跟着走这里（顶栏会挤爆）
    var list = document.querySelector("#app-drawer .drawer-list");
    if (list) {
      var sep = list.querySelector(".drawer-sep");
      function addApp(href, icon, label, cls) {
        var a = document.createElement("a");
        a.className = "app-item pls-app-item" + (cls ? " " + cls : "");
        a.href = href;
        var ic = document.createElement("span");
        ic.className = "pls-ico";
        ic.textContent = icon || "🧩";
        var tx = document.createElement("span");
        tx.textContent = label;
        a.appendChild(ic);
        a.appendChild(tx);
        if (cls) { a.title = "插件管理（管理员）"; }
        list.insertBefore(a, sep || null);
        return a;
      }
      items.forEach(function (item) {
        addApp(item.url, item.icon, item.label).setAttribute("data-plugin-nav", item.plugin || "");
      });
      if (showAdmin) { addApp("/plugins", "🧩", "插件", "pls-admin"); }
      return;
    }

    // 老布局（2.0.29 时代）：还是插顶栏按钮
    if (path === "/monitor" || path === "/remote") { return; }
    var box = document.querySelector(".topbar-actions") ||
      document.querySelector(".topbar-right");
    if (!box) { return; }
    items.forEach(function (item) {
      var btn = makeButton(item.url,
        (item.icon ? item.icon + " " : "") + item.label,
        "插件：" + (item.plugin || ""), item.target);
      btn.setAttribute("data-plugin-nav", item.plugin || "");
      box.appendChild(btn);
    });
    if (boot.is_admin) {
      var onPluginsPage = path === "/plugins";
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

  // 上游把抽屉底部的版本号写死在模板里，升级后会过期；这里用真实版本覆盖
  function fixDrawerFooter() {
    var foot = document.querySelector("#app-drawer .drawer-foot");
    if (foot && boot.app_version) {
      foot.textContent = "版本 " + boot.app_version;
    }
  }

  // 抽屉是半透明深色：按实际底色亮度决定要不要用"深色文字配色"（浅色主题不动）
  function markDrawerTheme() {
    var drawer = document.getElementById("app-drawer");
    if (!drawer) { return; }
    var bg = "";
    try { bg = getComputedStyle(drawer).backgroundColor || ""; } catch (e) { return; }
    var m = bg.match(/rgba?\(([^)]+)\)/);
    if (!m) { return; }
    var p = m[1].split(",").map(parseFloat);
    var alpha = p.length > 3 ? p[3] : 1;
    if (!isFinite(alpha)) { alpha = 1; }
    // 半透明时按"最坏情况（下面是最亮的白底）"做合成，避免浅底下看不清
    var lum = (0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2]) * alpha + 255 * (1 - alpha);
    drawer.classList.toggle("pls-dark", lum < 140);
  }

  function start() {
    markDrawerTheme();
    addNav();
    fixDrawerFooter();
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

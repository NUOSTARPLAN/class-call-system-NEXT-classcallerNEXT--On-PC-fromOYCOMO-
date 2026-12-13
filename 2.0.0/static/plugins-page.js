/* 插件管理页逻辑：列表 / 启停 / 设置 / 日志 / 详情 / 导入 / 市场 */
(function () {
  "use strict";

  var RISKY = { "net": 1, "config:write": 1, "roster:write": 1, "calls:veto": 1 };

  var state = {
    plugins: [],
    updates: [],
    permissions: {},
    hooks: {},
    appVersion: "",
    apiVersion: 1,
    current: null
  };

  function $(sel, root) { return (root || document).querySelector(sel); }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    return node;
  }

  function toast(text, ok) {
    var box = $("#pl-toast");
    if (!box) { return; }
    box.textContent = text;
    box.classList.remove("hidden");
    box.style.background = ok === false ? "rgba(185,28,28,.94)" : "";
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { box.classList.add("hidden"); }, 3200);
  }

  function msg(text, ok) {
    var box = $("#pl-import-msg");
    if (!box) { return; }
    box.textContent = text || "";
    box.className = "pl-msg" + (text ? (ok === false ? " err" : " ok") : "");
  }

  function api(url, options) {
    var opts = options || {};
    opts.credentials = "same-origin";
    opts.headers = opts.headers || {};
    opts.headers["Accept"] = "application/json";
    if (opts.json !== undefined) {
      opts.method = opts.method || "POST";
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.json);
      delete opts.json;
    }
    return fetch(url, opts).then(function (r) {
      return r.json().catch(function () { return { ok: false, error: "HTTP " + r.status }; });
    });
  }

  // ---------------------------------------------------------------- 列表
  function loadList() {
    return api("/api/plugins/list").then(function (data) {
      if (!data || !data.ok) {
        toast((data && data.error) || "读取插件列表失败", false);
        return;
      }
      state.plugins = data.plugins || [];
      state.permissions = data.permissions || {};
      state.hooks = data.hooks || {};
      state.appVersion = data.app_version || "";
      state.apiVersion = data.api_version || 1;
      $("#pl-user-dir").textContent = data.user_dir || "data/plugins";
      $("#pl-version-line").textContent =
        "主程序 " + (data.app_version || "?") + " · 插件 API v" + (data.api_version || 1) +
        " · 用户插件目录 " + (data.user_dir || "data/plugins");
      renderPlugins();
    });
  }

  // ---------------------------------------------------------------- 更新
  function updateFor(id) {
    for (var i = 0; i < state.updates.length; i++) {
      if (state.updates[i].id === id) { return state.updates[i]; }
    }
    return null;
  }

  function loadUpdates() {
    return api("/api/plugins/updates").then(function (data) {
      state.updates = (data && data.ok && data.items) || [];
      renderUpdateBar();
      renderPlugins();
    }).catch(function () { /* 更新检查失败不影响插件列表 */ });
  }

  function renderUpdateBar() {
    var bar = $("#pl-updates");
    if (!bar) { return; }
    var items = state.updates || [];
    if (!items.length) {
      bar.classList.add("hidden");
      bar.innerHTML = "";
      return;
    }
    bar.classList.remove("hidden");
    bar.innerHTML = "";
    bar.appendChild(el("span", null, "有 " + items.length + " 个可用更新："));
    bar.appendChild(el("span", null, items.map(function (u) {
      return (u.name || u.id) + " v" + u.current + " → v" + u.latest;
    }).join("；")));
    var all = el("button", "btn primary small", "全部升级");
    all.addEventListener("click", upgradeAll);
    bar.appendChild(all);
  }

  function upgradePlugin(id, btn) {
    var up = updateFor(id);
    var p = findPlugin(id) || {};
    var name = p.name || id;
    if (!window.confirm("升级「" + name + "」" + (up ? " 到 v" + up.latest : "") +
        "？\n\n升级会替换插件文件，用户设置保留；升级后需要重启程序才生效。")) {
      return Promise.resolve(false);
    }
    var label = btn ? btn.textContent : "";
    if (btn) { btn.disabled = true; btn.textContent = "升级中…"; }
    return api("/api/plugins/update/" + encodeURIComponent(id), { json: {} })
      .then(function (data) {
        if (!data || !data.ok) {
          toast((data && data.error) || "升级失败", false);
          if (btn) { btn.disabled = false; btn.textContent = label; }
          return false;
        }
        var r = data.result || {};
        toast("已升级 " + id + " 到 v" + (r.version || "?") +
          (r.warning ? "；" + r.warning : ""), true);
        return true;
      });
  }

  function upgradeAll() {
    var items = (state.updates || []).slice();
    if (!items.length) { return; }
    if (!window.confirm("依次升级 " + items.length + " 个插件？\n\n升级后需要重启程序才生效。")) {
      return;
    }
    var chain = Promise.resolve();
    items.forEach(function (u) {
      chain = chain.then(function () { return upgradePlugin(u.id, null); });
    });
    chain.then(function () { refreshAll(); });
  }

  // 重启程序：路由由 app.py 提供（POST /api/app/restart）。
  // 200 → 提示“正在重启…”；非 200 → 把后端给的中文 error 原样弹出来。
  function restartApp(btn) {
    if (!window.confirm("重启程序？\n\n网页会断开几秒，重启后请刷新本页。已启用/禁用的状态不会丢。")) {
      return;
    }
    if (btn) { btn.disabled = true; btn.textContent = "正在重启…"; }
    fetch("/api/app/restart", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Accept": "application/json", "Content-Type": "application/json" },
      body: "{}"
    }).then(function (r) {
      if (r.ok) {
        toast("正在重启…", true);
        setTimeout(function () { location.reload(); }, 6000);
        return null;
      }
      return r.json().catch(function () { return {}; }).then(function (data) {
        toast((data && (data.error || data.message)) || ("重启失败：HTTP " + r.status), false);
        if (btn) { btn.disabled = false; btn.textContent = "立即重启程序"; }
        return null;
      });
    }).catch(function (err) {
      toast("重启请求失败：" + err, false);
      if (btn) { btn.disabled = false; btn.textContent = "立即重启程序"; }
    });
  }

  // 热重载：后端 /api/plugins/reload 会拆掉旧代码/路由再从磁盘读一遍。
  function reloadPlugin(id, btn) {
    if (btn) { btn.disabled = true; btn.textContent = "重载中…"; }
    api("/api/plugins/reload", { json: { id: id } }).then(function (data) {
      if (!data || !data.ok) {
        toast((data && data.error) || "热重载失败", false);
        if (btn) { btn.disabled = false; btn.textContent = "♻ 热重载"; }
        refreshAll();
        return;
      }
      toast("已热重载 " + id + "（不用重启程序）", true);
      refreshAll();
    }).catch(function (err) {
      toast("热重载请求失败：" + err, false);
      if (btn) { btn.disabled = false; btn.textContent = "♻ 热重载"; }
    });
  }

  function loadHotReload() {
    api("/api/plugins/hot-reload").then(function (data) {
      var btn = $("#pl-hot-toggle");
      if (!btn || !data || !data.ok) { return; }
      var on = data.hot_reload && data.hot_reload.enabled;
      btn.textContent = on ? "♻ 自动热重载：开" : "♻ 自动热重载：关";
      btn.classList.toggle("is-off", !on);
    });
  }

  function toggleHotReload() {
    var btn = $("#pl-hot-toggle");
    var on = !(btn && btn.classList.contains("is-off"));
    api("/api/plugins/hot-reload", { json: { enabled: !on } }).then(function (data) {
      if (!data || !data.ok) { toast((data && data.error) || "设置失败", false); return; }
      toast("自动热重载已" + (data.hot_reload.enabled ? "开启" : "关闭"), true);
      loadHotReload();
    });
  }

  function refreshAll() {
    return loadList().then(function () { return loadUpdates(); }).then(function () {
      loadHotReload();
    });
  }

  function prettySpec(text) {
    return String(text || "").replace(/>=\s*/g, "≥").replace(/<=\s*/g, "≤");
  }

  // 把 requires 的 app / python / plugins 拼成一行说明
  function dependencyText(p) {
    var req = p.requires || {};
    var bits = [];
    if (req.app) { bits.push("程序 " + prettySpec(req.app)); }
    if (req.python) { bits.push("Python " + prettySpec(req.python)); }
    (req.plugins || []).forEach(function (x) { bits.push(String(x)); });
    return bits.join("、");
  }

  function badge(text, kind) {
    return el("span", "pl-badge " + (kind || ""), text);
  }

  function card(p) {
    var up = updateFor(p.id);
    var box = el("article", "pl-card" + (p.enabled ? "" : " is-off") + (p.broken ? " is-bad" : ""));
    box.setAttribute("data-id", p.id);

    var head = el("div", "pl-head");
    head.appendChild(el("span", "pl-icon", p.icon || "🧩"));
    var title = el("div", "pl-title");
    var h3 = el("h3", null, p.name || p.id);
    if (p.version) { h3.appendChild(el("small", null, "v" + p.version)); }
    title.appendChild(h3);
    title.appendChild(el("div", "pl-sub",
      (p.author || "未知作者") + " · " + (p.builtin ? "内置" : "用户安装")));
    head.appendChild(title);

    var toggle = el("label", "pl-switch");
    var cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = !!p.enabled;
    // 依赖没满足的插件不给开：开了也会被 is_enabled 拒绝
    cb.disabled = !!p.broken || p.dependency_ok === false;
    if (p.dependency_ok === false) { cb.title = "依赖未满足，先装好依赖再启用"; }
    cb.setAttribute("data-act", "toggle");
    cb.setAttribute("data-id", p.id);
    toggle.appendChild(cb);
    head.appendChild(toggle);
    box.appendChild(head);

    if (p.broken) {
      box.appendChild(el("p", "pl-desc", "清单有问题：" + (p.error || "无法读取")));
      return box;
    }

    box.appendChild(el("p", "pl-desc", p.description || "（没有写说明）"));

    var depIssues = p.dep_issues || [];
    if (p.dependency_ok === false && depIssues.length) {
      box.appendChild(el("p", "pl-dep", "依赖未满足：" + depIssues.join("；")));
    }

    var badges = el("div", "pl-badges");
    badges.appendChild(p.enabled ? badge("已启用", "ok") : badge("已禁用", "off"));
    if (p.loaded) { badges.appendChild(badge("已加载", "ok")); }
    if (p.restart_required || p.needs_restart) {
      var restartBadge = badge("需重启生效", "warn");
      restartBadge.title = p.restart_reason || "插件代码已更新，重启程序后生效";
      badges.appendChild(restartBadge);
      var restartBtn = el("button", "btn ghost small", "立即重启程序");
      restartBtn.setAttribute("data-act", "restart");
      restartBtn.setAttribute("data-id", p.id);
      restartBtn.title = p.restart_reason || "重启程序后生效";
      badges.appendChild(restartBtn);
    }
    if (p.errors) { badges.appendChild(badge("错误 " + p.errors, "err")); }
    if (p.source === "market") { badges.appendChild(badge("来自市场")); }
    if (p.access === "admin") { badges.appendChild(badge("仅管理员")); }
    if (up) { badges.appendChild(badge("可升级 v" + up.latest, "warn")); }
    box.appendChild(badges);

    if ((p.permissions || []).length) {
      var perms = el("div", "pl-perms");
      p.permissions.forEach(function (perm) {
        var tag = el("span", "pl-perm" + (RISKY[perm.key] ? " is-risk" : ""),
          perm.key);
        tag.title = perm.label || "";
        perms.appendChild(tag);
      });
      box.appendChild(perms);
    } else {
      box.appendChild(el("p", "pl-sub", "不需要任何权限"));
    }

    var depText = dependencyText(p);
    if (depText) {
      box.appendChild(el("p", "pl-sub", "要求：" + depText));
    }

    if (p.last_error) {
      box.appendChild(el("p", "pl-sub", "最近错误：" + p.last_error.slice(0, 160)));
    }

    var actions = el("div", "pl-actions");
    function act(label, name, extra, cls) {
      var btn = el("button", cls || "btn ghost small", label);
      btn.setAttribute("data-act", name);
      btn.setAttribute("data-id", p.id);
      if (extra) { btn.disabled = true; btn.title = extra; }
      actions.appendChild(btn);
      return btn;
    }
    if (up) {
      var upgradeBtn = act("升级到 v" + up.latest, "upgrade",
        "", "btn primary small");
      if (up.notes) { upgradeBtn.title = up.notes; }
    }
    var schemaCount = (p.settings_schema || []).length;
    act("♻ 热重载", "reload");
    act(schemaCount ? "⚙ 设置 (" + schemaCount + ")" : "⚙ 设置", "settings",
      schemaCount ? "" : "这个插件没有可配置项");
    act("📄 日志", "logs");
    act("ℹ 详情", "details");
    if (!p.builtin) { act("🗑 卸载", "uninstall"); }
    box.appendChild(actions);
    return box;
  }

  function renderPlugins() {
    var box = $("#pl-list");
    box.innerHTML = "";
    var items = state.plugins || [];
    $("#pl-count").textContent = String(items.length);
    $("#pl-empty").classList.toggle("hidden", items.length > 0);
    items.forEach(function (p) { box.appendChild(card(p)); });
    // 有插件需要重启才生效时，给一个明显的重启入口
    var pending = items.filter(function (p) {
      return p.restart_required || p.needs_restart;
    }).length;
    var restartBtn = $("#pl-restart");
    if (restartBtn) {
      restartBtn.classList.toggle("hidden", pending === 0);
      restartBtn.textContent = pending ? "🔄 重启软件（有 " + pending +
        " 个插件待生效）" : "🔄 重启软件";
    }
  }

  // ---------------------------------------------------------------- 启停
  function togglePlugin(id, enabled) {
    api("/api/plugins/toggle", { json: { id: id, enabled: enabled } }).then(function (data) {
      if (!data || !data.ok) {
        toast((data && data.error) || "操作失败", false);
        refreshAll();
        return;
      }
      toast((enabled ? "已启用 " : "已禁用 ") + id, true);
      refreshAll();
    });
  }

  // ---------------------------------------------------------------- 弹窗
  function openModal(title, bodyNodes, footNodes) {
    $("#pl-modal-title").textContent = title;
    var body = $("#pl-modal-body");
    body.innerHTML = "";
    (bodyNodes || []).forEach(function (n) { body.appendChild(n); });
    var foot = $("#pl-modal-foot");
    foot.innerHTML = "";
    foot.appendChild(el("button", "btn ghost", "关闭")).setAttribute("data-pl-close", "1");
    (footNodes || []).forEach(function (n) { foot.appendChild(n); });
    $("#pl-modal").classList.remove("hidden");
  }

  function closeModal() { $("#pl-modal").classList.add("hidden"); }

  function findPlugin(id) {
    for (var i = 0; i < state.plugins.length; i++) {
      if (state.plugins[i].id === id) { return state.plugins[i]; }
    }
    return null;
  }

  // ---------------------------------------------------------------- 设置
  function field(spec, value) {
    var wrap = el("div", "pl-field");
    var key = spec.key;
    var type = spec.type;

    if (type === "bool") {
      var label = el("label", "pl-check");
      var cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = !!value;
      cb.setAttribute("data-key", key);
      cb.setAttribute("data-type", "bool");
      label.appendChild(cb);
      label.appendChild(document.createTextNode(spec.label || key));
      wrap.appendChild(label);
    } else if (type === "select") {
      wrap.appendChild(el("label", null, spec.label || key));
      var sel = document.createElement("select");
      sel.setAttribute("data-key", key);
      sel.setAttribute("data-type", "select");
      (spec.options || []).forEach(function (opt) {
        var o = document.createElement("option");
        o.value = opt;
        o.textContent = opt;
        if (String(value) === String(opt)) { o.selected = true; }
        sel.appendChild(o);
      });
      wrap.appendChild(sel);
    } else if (type === "multiselect") {
      wrap.appendChild(el("label", null, spec.label || key));
      var chosen = Array.isArray(value) ? value : [];
      (spec.options || []).forEach(function (opt) {
        var row = el("label", "pl-check");
        var box = document.createElement("input");
        box.type = "checkbox";
        box.value = opt;
        box.checked = chosen.indexOf(opt) >= 0;
        box.setAttribute("data-key", key);
        box.setAttribute("data-type", "multiselect");
        row.appendChild(box);
        row.appendChild(document.createTextNode(opt));
        wrap.appendChild(row);
      });
    } else if (type === "text") {
      wrap.appendChild(el("label", null, spec.label || key));
      var ta = document.createElement("textarea");
      ta.value = value === undefined || value === null ? "" : String(value);
      ta.setAttribute("data-key", key);
      ta.setAttribute("data-type", "text");
      wrap.appendChild(ta);
    } else if (type === "color") {
      wrap.appendChild(el("label", null, spec.label || key));
      var ci = document.createElement("input");
      ci.type = "color";
      ci.value = /^#[0-9a-f]{6}$/i.test(value) ? value : "#2563eb";
      ci.setAttribute("data-key", key);
      ci.setAttribute("data-type", "color");
      wrap.appendChild(ci);
    } else if (type === "int" || type === "float") {
      wrap.appendChild(el("label", null, spec.label || key));
      var ni = document.createElement("input");
      ni.type = "number";
      if (spec.min !== undefined) { ni.min = spec.min; }
      if (spec.max !== undefined) { ni.max = spec.max; }
      ni.step = type === "int" ? (spec.step || 1) : (spec.step || "any");
      ni.value = value === undefined || value === null ? "" : value;
      ni.setAttribute("data-key", key);
      ni.setAttribute("data-type", type);
      wrap.appendChild(ni);
    } else {
      // str / secret
      wrap.appendChild(el("label", null, spec.label || key));
      var inp = document.createElement("input");
      inp.type = type === "secret" ? "password" : "text";
      inp.value = value === undefined || value === null ? "" : String(value);
      inp.setAttribute("data-key", key);
      inp.setAttribute("data-type", type);
      wrap.appendChild(inp);
    }
    if (spec.hint) { wrap.appendChild(el("div", "pl-hint", spec.hint)); }
    return wrap;
  }

  function collectValues() {
    var out = {};
    var body = $("#pl-modal-body");
    body.querySelectorAll("[data-key]").forEach(function (node) {
      var key = node.getAttribute("data-key");
      var type = node.getAttribute("data-type");
      if (type === "bool") { out[key] = !!node.checked; }
      else if (type === "multiselect") {
        if (node.checked) {
          out[key] = out[key] || [];
          out[key].push(node.value);
        } else if (!out[key]) { out[key] = out[key] || []; }
      } else if (type === "int") { out[key] = node.value === "" ? 0 : parseInt(node.value, 10); }
      else if (type === "float") { out[key] = node.value === "" ? 0 : parseFloat(node.value); }
      else { out[key] = node.value; }
    });
    return out;
  }

  function openSettings(id) {
    var p = findPlugin(id);
    if (!p) { return; }
    api("/api/plugins/settings?id=" + encodeURIComponent(id)).then(function (data) {
      if (!data || !data.ok) {
        toast((data && data.error) || "读取设置失败", false);
        return;
      }
      var nodes = [];
      var intro = el("p", "pl-sub",
        "修改只影响这个插件；保存后立即生效（少数插件可能需要重新启用）。");
      nodes.push(intro);
      var schema = data.schema || [];
      if (!schema.length) { nodes.push(el("p", "pl-hint", "这个插件没有可配置项。")); }
      var values = data.values || {};
      schema.forEach(function (spec) { nodes.push(field(spec, values[spec.key])); });
      var save = el("button", "btn primary", "保存设置");
      save.addEventListener("click", function () {
        save.disabled = true;
        api("/api/plugins/settings", { json: { id: id, values: collectValues() } })
          .then(function (res) {
            save.disabled = false;
            if (!res || !res.ok) {
              toast((res && res.error) || "保存失败", false);
              return;
            }
            toast("设置已保存", true);
            closeModal();
            refreshAll();
          });
      });
      openModal("设置 · " + (p.name || id), nodes, [save]);
    });
  }

  // ---------------------------------------------------------------- 日志
  function openLogs(id) {
    var p = findPlugin(id) || { name: id };
    api("/api/plugins/logs?id=" + encodeURIComponent(id) + "&limit=400").then(function (data) {
      var nodes = [];
      if (!data || !data.ok) {
        nodes.push(el("p", "pl-hint", (data && data.error) || "读取日志失败"));
      } else {
        var mem = (data.memory || []).join("\n");
        var text = data.text || mem || "（还没有日志）";
        var pre = el("pre", "pl-log", text);
        nodes.push(pre);
      }
      var clear = el("button", "btn ghost", "清空日志");
      clear.addEventListener("click", function () {
        api("/api/plugins/logs/clear", { json: { id: id } }).then(function () {
          toast("日志已清空", true);
          openLogs(id);
        });
      });
      openModal("日志 · " + (p.name || id), nodes, [clear]);
    });
  }

  // ---------------------------------------------------------------- 详情
  function openDetails(id) {
    var p = findPlugin(id);
    if (!p) { return; }
    var table = el("table", "pl-kv");
    function row(k, v) {
      var tr = el("tr");
      tr.appendChild(el("td", null, k));
      tr.appendChild(el("td", null, v));
      table.appendChild(tr);
    }
    row("插件 id", p.id);
    row("版本", p.version || "—");
    row("作者", p.author || "—");
    row("许可证", p.license || "—");
    row("类型", p.type);
    row("API 版本", String(p.api || 1));
    row("来源", p.builtin ? "内置" : (p.source || "用户"));
    row("目录", p.folder || "—");
    row("访问级别", p.access === "admin" ? "仅管理员" : "登录用户");
    row("钩子优先级", String(p.priority));
    row("声明的钩子", (p.hooks || []).join("、") || "—");
    row("依赖", dependencyText(p) || "—");
    if (p.dependency_ok === false && (p.dep_issues || []).length) {
      row("依赖问题", (p.dep_issues || []).join("；"));
    }
    row("需重启生效", p.restart_required || p.needs_restart
      ? (p.restart_reason || "是") : "否");
    row("安装时间", p.installed_at || "—");
    var perms = (p.permissions || []).map(function (x) {
      return x.key + "（" + x.label + "）";
    }).join("、") || "无";
    row("权限", perms);
    var nodes = [table];
    if (p.homepage) {
      var link = document.createElement("a");
      link.href = p.homepage;
      link.textContent = p.homepage;
      link.target = "_blank";
      link.rel = "noopener";
      nodes.push(el("p", "pl-hint", "主页："));
      nodes.push(link);
    }
    // 完整性自检：目录树哈希 vs plugins/trusted.json
    var check = el("button", "btn ghost", "🔐 校验完整性");
    check.addEventListener("click", function () {
      check.disabled = true;
      api("/api/plugins/integrity?id=" + encodeURIComponent(id)).then(function (res) {
        check.disabled = false;
        if (!res || !res.ok) {
          toast((res && res.error) || "校验失败", false);
          return;
        }
        toast(res.message || (res.match === true ? "完整性校验通过" : "无法校验"),
          res.match === true ? true : false);
      });
    });
    openModal("详情 · " + (p.name || id), nodes, [check]);
  }

  // ---------------------------------------------------------------- 卸载
  function uninstall(id) {
    var p = findPlugin(id) || { name: id };
    if (!window.confirm("确定卸载「" + (p.name || id) + "」？\n插件目录会被删除，设置与数据保留（可在 data/plugin_data/ 下找回）。")) {
      return;
    }
    api("/api/plugins/uninstall", { json: { id: id } }).then(function (data) {
      if (!data || !data.ok) {
        toast((data && data.error) || "卸载失败", false);
        return;
      }
      toast("已卸载 " + id, true);
      refreshAll();
    });
  }

  // ---------------------------------------------------------------- 导入
  function importFile(file) {
    if (!file) { return; }
    var form = new FormData();
    form.append("file", file);
    if ($("#pl-overwrite").checked) { form.append("overwrite", "1"); }
    msg("正在导入 " + file.name + " …");
    api("/api/plugins/import", { method: "POST", body: form }).then(function (data) {
      if (!data || !data.ok) {
        msg((data && data.error) || "导入失败", false);
        return;
      }
      var r = data.result || {};
      var text = "已安装 " + r.id + " v" + r.version +
        (r.replaced ? "（覆盖旧版）" : "") +
        (r.enabled ? "，已启用" : "，尚未启用") +
        (r.warning ? "；" + r.warning : "");
      msg(text, true);
      toast("导入成功：" + r.id, true);
      refreshAll();
      loadCatalog();
    });
  }

  // ---------------------------------------------------------------- 市场
  function loadRegistry() {
    return api("/api/plugins/registry").then(function (data) {
      var input = $("#pl-registry");
      if (input && data && data.ok) { input.value = data.url || ""; }
    });
  }

  function saveRegistry() {
    var input = $("#pl-registry");
    if (!input) { return; }
    var btn = $("#pl-registry-save");
    if (btn) { btn.disabled = true; }
    api("/api/plugins/registry", { json: { url: input.value.trim() } })
      .then(function (data) {
        if (btn) { btn.disabled = false; }
        if (!data || !data.ok) {
          toast((data && data.error) || "保存注册表失败", false);
          return;
        }
        toast(data.url ? "已启用远程注册表" : "已清空注册表（只用本地市场）", true);
        loadCatalog(false);
      });
  }

  function loadCatalog(refresh) {
    var url = "/api/plugins/catalog" + (refresh ? "?refresh=1" : "");
    api(url).then(function (data) {
      var box = $("#pl-catalog");
      box.innerHTML = "";
      if (!data || !data.ok) {
        $("#pl-catalog-empty").classList.remove("hidden");
        $("#pl-cat-hint").textContent = (data && data.error) || "读取市场失败";
        return;
      }
      var items = data.items || [];
      $("#pl-catalog-empty").classList.toggle("hidden", items.length > 0);
      $("#pl-cat-hint").textContent = items.length
        ? "共 " + items.length + " 个条目；本地目录 2.0.0/plugins/catalog.json" +
          (data.registry_url ? "，远程注册表 " + data.registry_url : "（未配置远程注册表）")
        : "本地 catalog.json 为空" + (data.registry_url ? "，远程注册表没有可用条目" : "");
      items.forEach(function (item) { box.appendChild(catalogCard(item)); });
    });
  }

  function catalogCard(item) {
    var box = el("article", "pl-card");
    var head = el("div", "pl-head");
    head.appendChild(el("span", "pl-icon", item.icon || "🧩"));
    var title = el("div", "pl-title");
    var h3 = el("h3", null, item.name || item.id);
    h3.appendChild(el("small", null, "v" + (item.version || "?")));
    title.appendChild(h3);
    title.appendChild(el("div", "pl-sub",
      (item.author || "未知作者") + (item.source === "remote" ? " · 远程" : " · 本地")));
    head.appendChild(title);
    box.appendChild(head);
    box.appendChild(el("p", "pl-desc", item.description || "（没有写说明）"));
    if ((item.tags || []).length) {
      var tags = el("div", "pl-badges");
      item.tags.forEach(function (t) { tags.appendChild(badge(t)); });
      box.appendChild(tags);
    }
    if ((item.permissions || []).length) {
      var perms = el("div", "pl-perms");
      item.permissions.forEach(function (perm) {
        var tag = el("span", "pl-perm" + (RISKY[perm] ? " is-risk" : ""), perm);
        tag.title = (item.permissions_text || [])[item.permissions.indexOf(perm)] || "";
        perms.appendChild(tag);
      });
      box.appendChild(perms);
    }
    var actions = el("div", "pl-actions");
    if (item.installed) {
      var done = el("button", "btn ghost small", item.enabled ? "已安装并启用" : "已安装");
      done.disabled = true;
      actions.appendChild(done);
    } else {
      var btn = el("button", "btn primary small", "⬇ 安装");
      btn.addEventListener("click", function () {
        btn.disabled = true;
        btn.textContent = "安装中…";
        api("/api/plugins/install", { json: { id: item.id } }).then(function (data) {
          if (!data || !data.ok) {
            toast((data && data.error) || "安装失败", false);
            btn.disabled = false;
            btn.textContent = "⬇ 安装";
            return;
          }
          toast("已安装 " + item.id, true);
          refreshAll();
          loadCatalog();
        });
      });
      actions.appendChild(btn);
    }
    box.appendChild(actions);
    return box;
  }

  // ---------------------------------------------------------------- 事件
  document.addEventListener("click", function (ev) {
    var close = ev.target.closest("[data-pl-close]");
    if (close) { closeModal(); return; }
    var mask = ev.target.closest("#pl-modal");
    if (mask && ev.target === mask) { closeModal(); return; }

    var btn = ev.target.closest("[data-act]");
    if (!btn) { return; }
    var act = btn.getAttribute("data-act");
    var id = btn.getAttribute("data-id");
    if (act === "settings") { openSettings(id); }
    else if (act === "logs") { openLogs(id); }
    else if (act === "details") { openDetails(id); }
    else if (act === "uninstall") { uninstall(id); }
    else if (act === "upgrade") {
      upgradePlugin(id, btn).then(function () { refreshAll(); });
    }
    else if (act === "reload") { reloadPlugin(id, btn); }
    else if (act === "restart") { restartApp(btn); }
  });

  document.addEventListener("change", function (ev) {
    var cb = ev.target.closest('input[data-act="toggle"]');
    if (!cb) { return; }
    togglePlugin(cb.getAttribute("data-id"), cb.checked);
  });

  document.addEventListener("DOMContentLoaded", function () {
    var refresh = $("#pl-refresh");
    if (refresh) { refresh.addEventListener("click", function () { refreshAll(); }); }
    var file = $("#pl-file");
    if (file) {
      file.addEventListener("change", function () {
        if (file.files && file.files[0]) { importFile(file.files[0]); }
        file.value = "";
      });
    }
    var catRefresh = $("#pl-cat-refresh");
    if (catRefresh) {
      catRefresh.addEventListener("click", function () { loadCatalog(true); });
    }
    var regSave = $("#pl-registry-save");
    if (regSave) { regSave.addEventListener("click", saveRegistry); }
    var regInput = $("#pl-registry");
    if (regInput) {
      regInput.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter") { ev.preventDefault(); saveRegistry(); }
      });
    }
    var restart = $("#pl-restart");
    if (restart) {
      restart.addEventListener("click", function () { restartApp(restart); });
    }
    var hotToggle = $("#pl-hot-toggle");
    if (hotToggle) {
      hotToggle.addEventListener("click", toggleHotReload);
    }
    // 首屏用服务端渲染的数据，随后再拉一次完整信息（含权限说明等）
    try {
      var initial = document.getElementById("pl-initial");
      if (initial) {
        state.plugins = JSON.parse(initial.textContent || "[]") || [];
        renderPlugins();
      }
    } catch (e) { /* 忽略 */ }
    refreshAll();
    loadRegistry();
    loadCatalog();
  });
})();

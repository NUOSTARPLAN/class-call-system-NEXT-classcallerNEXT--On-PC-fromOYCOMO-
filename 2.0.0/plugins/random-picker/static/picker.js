/* 随机点名 · 前端逻辑（主页卡片 + 独立页面共用） */
(function () {
  "use strict";

  var URL_STATE = "/x/random-picker/state";
  var URL_DRAW = "/x/random-picker/draw";
  var URL_RESET = "/x/random-picker/reset";

  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  }

  function getJSON(url) {
    return fetch(url, { headers: { "Accept": "application/json" }, credentials: "same-origin" })
      .then(function (r) { return r.json(); });
  }

  function postJSON(url) {
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept": "application/json" },
      credentials: "same-origin",
      body: "{}"
    }).then(function (r) { return r.json(); });
  }

  var toastEl = null;
  function toast(text) {
    if (!toastEl) {
      toastEl = document.createElement("div");
      toastEl.className = "ccp-toast";
      document.body.appendChild(toastEl);
    }
    toastEl.textContent = text;
    toastEl.classList.add("show");
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { toastEl.classList.remove("show"); }, 2600);
  }

  // 先在本体里找，找不到再到整页找（记录列表在独立面板里）
  function pick(root, sel) {
    return $(sel, root) || document.querySelector(sel);
  }

  function setText(root, sel, text) {
    var el = pick(root, sel);
    if (el) { el.textContent = text; }
  }

  function paintMeta(root, data) {
    if (!data) { return; }
    var total = data.total || 0;
    var left = (typeof data.left === "number") ? data.left : 0;
    var round = data.round || 1;
    if (total === 0) {
      setText(root, "[data-ccp-meta]", "名单是空的：先去「名条管理」导入学生");
      return;
    }
    setText(root, "[data-ccp-meta]",
      "第 " + round + " 轮 · 还剩 " + left + " / " + total + " 人");
    setText(root, "[data-ccp-count]", String((data.history || []).length));
  }

  function paintHistory(root, history) {
    var list = pick(root, "[data-ccp-history]");
    if (!list) { return; }
    var items = history || [];
    list.innerHTML = items.map(function (it) {
      var name = it.name || "?";
      var num = it.number || "";
      return '<li><span class="ccp-h-time">' + (it.time || "") + "</span>" +
        '<span class="ccp-h-num">' + escapeHtml(num) + "</span>" +
        "<span>" + escapeHtml(name) + "</span>" +
        '<span class="ccp-h-round">第 ' + (it.round || 1) + " 轮</span></li>";
    }).join("");
    var empty = pick(root, "[data-ccp-empty]");
    if (empty) { empty.classList.toggle("hidden", items.length > 0); }
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function paintResult(root, data) {
    setText(root, "[data-ccp-num]", data.number || "—");
    setText(root, "[data-ccp-name]", data.name || "");
    paintMeta(root, data);
    paintHistory(root, data.history);
  }

  function refresh(root) {
    return getJSON(URL_STATE).then(function (data) {
      if (!data || !data.ok) { return; }
      var last = data.last || {};
      if (last && last.number) {
        setText(root, "[data-ccp-num]", last.number);
        setText(root, "[data-ccp-name]", last.name || "");
      }
      paintMeta(root, data);
      paintHistory(root, data.history);
    }).catch(function () { /* 离线/未登录：静默 */ });
  }

  function draw(root, btn) {
    if (btn.disabled) { return; }
    btn.disabled = true;
    root.classList.add("is-rolling");
    var started = Date.now();
    postJSON(URL_DRAW).then(function (data) {
      // 至少滚 450ms，看起来才有"抽"的感觉
      var wait = Math.max(0, 450 - (Date.now() - started));
      setTimeout(function () {
        root.classList.remove("is-rolling");
        btn.disabled = false;
        if (!data || !data.ok) {
          toast((data && data.error) || "抽选失败了");
          return;
        }
        paintResult(root, data);
        if (data.new_round) { toast("本轮抽完，已自动开始第 " + data.round + " 轮"); }
      }, wait);
    }).catch(function () {
      root.classList.remove("is-rolling");
      btn.disabled = false;
      toast("网络错误，抽选失败");
    });
  }

  function reset(root) {
    postJSON(URL_RESET).then(function (data) {
      if (!data || !data.ok) { return; }
      setText(root, "[data-ccp-num]", "—");
      setText(root, "[data-ccp-name]", "准备好就开始");
      paintMeta(root, data.state || {});
      paintHistory(root, []);
      toast("已重置本轮");
    });
  }

  document.addEventListener("click", function (ev) {
    var pick = ev.target.closest("[data-ccp-pick]");
    if (pick) {
      ev.preventDefault();
      draw(pick.closest("[data-ccp-root]") || document, pick);
      return;
    }
    var rst = ev.target.closest("[data-ccp-reset]");
    if (rst) {
      ev.preventDefault();
      reset(rst.closest("[data-ccp-root]") || document);
    }
  });

  function initAll() {
    $$("[data-ccp-root]").forEach(function (root) {
      if (root.getAttribute("data-ccp-ready") === "1") { return; }
      root.setAttribute("data-ccp-ready", "1");
      refresh(root);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initAll);
  } else {
    initAll();
  }
  // 主页卡片是插件系统异步插入的
  document.addEventListener("plugsys:widgets", initAll);
})();

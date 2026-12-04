/* 课程表插件 · 前端逻辑
   只有插件页面（/x/coursetable/）需要 JS：
     * 每 N 秒拉一次 /x/coursetable/state，把状态文字和今日课程就地更新；
     * 「🖥 打开悬浮窗」按钮 → POST /x/coursetable/window（服务端起子进程）。
   主页卡片是服务端渲染的，不依赖这里的代码（CSP 也不允许内联脚本）。 */
(function () {
  "use strict";

  var page = document.querySelector("[data-ccp-ct-page]");
  if (!page) { return; }

  var STATE_URL = page.getAttribute("data-state-url") || "/x/coursetable/state";
  var WINDOW_URL = page.getAttribute("data-window-url") || "/x/coursetable/window";
  var REFRESH = parseInt(page.getAttribute("data-refresh") || "1", 10);
  if (!(REFRESH > 0)) { REFRESH = 1; }
  var INTERVAL = Math.max(5, REFRESH) * 1000;

  function field(name) {
    return page.querySelector('[data-ct="' + name + '"]');
  }

  function setText(name, value) {
    var el = field(name);
    if (el && value !== undefined && value !== null) {
      el.textContent = String(value);
    }
  }

  var toastEl = null;
  function toast(text) {
    if (!toastEl) {
      toastEl = document.createElement("div");
      toastEl.className = "ccp-ct-toast";
      document.body.appendChild(toastEl);
    }
    toastEl.textContent = text;
    toastEl.classList.add("show");
    clearTimeout(toast._timer);
    toast._timer = setTimeout(function () {
      toastEl.classList.remove("show");
    }, 2600);
  }

  function cell(text, className) {
    var td = document.createElement("td");
    if (className) { td.className = className; }
    td.textContent = text === undefined || text === null || text === "" ? "—" : String(text);
    return td;
  }

  /* 今日课程表：用 DOM API 重新拼，绝不拼 innerHTML（课程名里可能有奇怪字符） */
  function renderCourses(list) {
    var body = field("courses");
    if (!body || !list) { return; }
    body.innerHTML = "";
    list.forEach(function (course) {
      var tr = document.createElement("tr");
      if (course.is_now) {
        tr.className = "ccp-ct-now";
      } else if (course.is_past) {
        tr.className = "ccp-ct-past";
      }
      tr.appendChild(cell(course.start + " - " + course.end, "ccp-ct-time"));
      var nameTd = document.createElement("td");
      nameTd.textContent = course.name;
      if (course.is_now) {
        var badge = document.createElement("span");
        badge.className = "badge ok";
        badge.textContent = "现在";
        nameTd.appendChild(document.createTextNode(" "));
        nameTd.appendChild(badge);
      }
      tr.appendChild(nameTd);
      tr.appendChild(cell(course.room));
      tr.appendChild(cell(course.teacher));
      body.appendChild(tr);
    });
  }

  function apply(snap) {
    setText("week_text", snap.week_text);
    setText("clock_text", snap.time_text || snap.clock_text);
    setText("state_label", snap.state_label);
    setText("lunar_text", snap.lunar_text);
    setText("headline", snap.headline);
    setText("subline", snap.subline);
    setText("remain_text", snap.remain_text);
    setText("right_text", snap.right_text);
    setText("footer_text", snap.footer_text);
    setText("course_count", snap.course_count);
    var bar = field("bar");
    if (bar) {
      bar.style.width = (snap.progress_pct === null || snap.progress_pct === undefined
        ? 0 : snap.progress_pct) + "%";
    }
    var block = page.querySelector(".ccp-ct-page-status");
    if (block) {
      block.className = "ccp-ct-page-status ccp-ct--" + (snap.state || "no_course");
    }
    renderCourses(snap.courses);
  }

  function pull() {
    fetch(STATE_URL, {
      credentials: "same-origin",
      headers: { "Accept": "application/json" }
    }).then(function (resp) {
      return resp.json();
    }).then(function (data) {
      if (data && data.ok && data.snapshot) {
        apply(data.snapshot);
      }
    }).catch(function () { /* 网络抖一下就算了，下次再试 */ });
  }

  /* ---- 「打开悬浮窗」---- */
  var openBtn = page.querySelector("[data-ccp-open-window]");
  if (openBtn) {
    openBtn.addEventListener("click", function () {
      openBtn.disabled = true;
      fetch(WINDOW_URL, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Accept": "application/json", "Content-Type": "application/json" },
        body: "{}"
      }).then(function (resp) {
        return resp.json();
      }).then(function (data) {
        toast((data && data.message) || (data && data.ok ? "已打开悬浮窗" : "打开悬浮窗失败"));
      }).catch(function (err) {
        toast("打开悬浮窗失败：" + err);
      }).then(function () {
        openBtn.disabled = false;
      });
    });
  }

  var reloadBtn = page.querySelector("[data-ccp-reload]");
  if (reloadBtn) {
    reloadBtn.addEventListener("click", function () { window.location.reload(); });
  }

  setInterval(pull, INTERVAL);
  pull();
})();

/* ==========================================================================
 * 左侧应用抽屉的唯一控制器（v3.0.01）
 *   · 鼠标移到屏幕最左边缘 → 自动弹出（贴边悬停）
 *   · 顶栏左上角的开关按钮 #btn-apps → 点一下开 / 再点一下关
 *   · 左侧小把手 #edge-tab → 打开；遮罩 / 「关闭」按钮 / Esc → 关
 *   · 点「返回主页」按钮（#sub-back）→ 回首页
 *   · 自动高亮当前页面
 * 所有页面（首页、子页、设置页）都引入本文件；不要在别的 JS 里再绑抽屉。
 * ========================================================================== */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const body = document.body;
  if (!body) return;

  const isOpen = () => body.classList.contains("drawer-open") || body.classList.contains("edge-open");
  const drawer = $("app-drawer");
  const btn = $("btn-apps");

  // 无障碍状态与视觉状态保持一致：关闭时 aria-hidden + inert（键盘 Tab 不会跑进看不见的抽屉），
  // 打开时两个都解除，开关按钮的 aria-expanded 跟随。焦点还在抽屉里被关掉时，把焦点还给开关按钮。
  const syncA11y = () => {
    const opened = isOpen();
    if (drawer) {
      drawer.setAttribute("aria-hidden", opened ? "false" : "true");
      if ("inert" in drawer) drawer.inert = !opened;
    }
    if (btn) btn.setAttribute("aria-expanded", opened ? "true" : "false");
  };
  const open = () => { body.classList.add("drawer-open"); syncA11y(); };
  const close = () => {
    const focusInside = !!(drawer && drawer.contains(document.activeElement));
    body.classList.remove("drawer-open", "edge-open");
    syncA11y();
    if (focusInside && btn) btn.focus();
  };
  const toggle = () => (isOpen() ? close() : open());

  // ① 顶栏开关按钮（每个页面都有）
  if (btn) {
    btn.setAttribute("aria-controls", "app-drawer");
    btn.addEventListener("click", (ev) => {
      ev.preventDefault();
      toggle();
    });
  }
  syncA11y();

  // ② 左侧小把手
  const tab = $("edge-tab");
  if (tab) tab.addEventListener("click", open);

  // ③ 关闭按钮 / 遮罩 / Esc
  const closeBtn = $("drawer-close");
  if (closeBtn) closeBtn.addEventListener("click", close);
  const mask = $("drawer-mask");
  if (mask) mask.addEventListener("click", close);
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") close();
  });

  // ④ 左缘悬停：只在有鼠标的设备上启用（触屏 / 手写笔没有 hover）
  const canHover = window.matchMedia &&
    window.matchMedia("(hover: hover) and (pointer: fine)").matches;
  let awayTimer = null;
  if (canHover) {
    document.addEventListener("mousemove", (ev) => {
      if (!isOpen() && ev.clientX <= 16) { open(); return; }
      if (isOpen() && ev.clientX > 340) {
        // 离开抽屉区域 220ms 再收，避免手一抖就关掉
        if (!awayTimer) awayTimer = setTimeout(() => { close(); awayTimer = null; }, 220);
      } else if (awayTimer) {
        clearTimeout(awayTimer);
        awayTimer = null;
      }
    });
  }

  // ⑤ 子页面「返回主页」
  const back = $("sub-back");
  if (back) back.addEventListener("click", () => { location.href = "/"; });

  // ⑥ 高亮当前应用
  const here = location.pathname.replace(/\/$/, "") || "/";
  document.querySelectorAll(".app-item").forEach((a) => {
    const href = (a.getAttribute("href") || "").replace(/\/$/, "") || "/";
    if (href === here && !a.classList.contains("home")) a.classList.add("active");
    if (a.classList.contains("home")) a.classList.toggle("active", here === "/");
  });
})();

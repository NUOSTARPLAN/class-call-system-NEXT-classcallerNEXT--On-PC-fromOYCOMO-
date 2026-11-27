/* 奶油兽人主题的装饰脚本（插件 fur-full）
 * 只做视觉动效：点击时溅一个爪印。不碰任何业务逻辑、不发请求。
 * 加载失败或被 CSP 拦住都不影响功能——最坏情况就是没有这个动效。
 */
(function () {
  "use strict";
  var root = document.documentElement;
  if (!root || root.getAttribute("data-theme") !== "fur-full") return;

  function spawnPaw(el, x, y) {
    var span = document.createElement("span");
    span.className = "fur-ripple";
    span.style.left = x + "px";
    span.style.top = y + "px";
    el.appendChild(span);
    window.setTimeout(function () {
      if (span && span.parentNode) span.parentNode.removeChild(span);
    }, 660);
  }

  document.addEventListener("click", function (e) {
    var target = e.target;
    if (!target || typeof target.closest !== "function") return;
    var el = target.closest(".btn, .numpad button, .login-btn");
    if (!el) return;
    var rect = el.getBoundingClientRect();
    var x = typeof e.clientX === "number" ? e.clientX - rect.left : rect.width / 2;
    var y = typeof e.clientY === "number" ? e.clientY - rect.top : rect.height / 2;
    spawnPaw(el, Math.max(4, Math.min(x, rect.width - 4)),
             Math.max(4, Math.min(y, rect.height - 4)));
  }, true);
})();

/* mdresume 说明页交互：代码复制、目录高亮 */
(function () {
  "use strict";

  function fallbackCopy(text) {
    var area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    var ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (err) {
      ok = false;
    }
    document.body.removeChild(area);
    return ok;
  }

  function setupCopy() {
    var blocks = document.querySelectorAll(".code-wrap");
    Array.prototype.forEach.call(blocks, function (wrap) {
      var pre = wrap.querySelector("pre");
      var btn = wrap.querySelector(".copy-btn");
      if (!pre || !btn) return;
      btn.addEventListener("click", function () {
        var text = pre.innerText.replace(/\s+$/, "");
        var done = function (ok) {
          var old = btn.textContent;
          btn.textContent = ok ? "已复制" : "复制失败";
          btn.classList.toggle("copied", ok);
          window.setTimeout(function () {
            btn.textContent = old === "已复制" || old === "复制失败" ? "复制" : old;
            btn.classList.remove("copied");
          }, 1600);
        };
        if (navigator.clipboard && window.isSecureContext) {
          navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(fallbackCopy(text)); });
        } else {
          done(fallbackCopy(text));
        }
      });
    });
  }

  function setupNavHighlight() {
    var links = Array.prototype.slice.call(document.querySelectorAll(".site-nav a[data-nav]"));
    if (!links.length || !("IntersectionObserver" in window)) return;
    var map = {};
    links.forEach(function (link) { map[link.getAttribute("data-nav")] = link; });

    var visible = {};
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        visible[entry.target.id] = entry.isIntersecting;
      });
      var activeId = null;
      links.forEach(function (link) {
        var id = link.getAttribute("data-nav");
        if (visible[id] && !activeId) activeId = id;
      });
      if (activeId) setActive(activeId);
    }, { rootMargin: "-25% 0px -60% 0px", threshold: 0 });

    function setActive(id) {
      links.forEach(function (link) {
        var on = link.getAttribute("data-nav") === id;
        link.classList.toggle("active", on);
        if (on) link.setAttribute("aria-current", "true");
        else link.removeAttribute("aria-current");
      });
    }

    links.forEach(function (link) {
      var section = document.getElementById(link.getAttribute("data-nav"));
      if (section) observer.observe(section);
    });

    // 滚动到页面顶部或底部时做一次兜底高亮
    var ticking = false;
    window.addEventListener("scroll", function () {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(function () {
        ticking = false;
        var y = window.scrollY + window.innerHeight * 0.35;
        var current = null;
        links.forEach(function (link) {
          var section = document.getElementById(link.getAttribute("data-nav"));
          if (section && section.offsetTop <= y) current = link.getAttribute("data-nav");
        });
        if (window.innerHeight + window.scrollY >= document.body.scrollHeight - 4 && links.length) {
          current = links[links.length - 1].getAttribute("data-nav");
        }
        if (current) setActive(current);
      });
    }, { passive: true });
  }

  function setup() {
    setupCopy();
    setupNavHighlight();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", setup);
  } else {
    setup();
  }
})();

// Reproof docs: mobile navigation, table-of-contents tracking, copy buttons and search.
// No dependencies. Everything here answers a reader's action; nothing animates on its own.
(() => {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const isMac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);

  // ---------------------------------------------------------------- mobile navigation
  const toggle = $(".nav-toggle");
  const sidebar = $("#sidebar");
  function setNav(open) {
    document.body.classList.toggle("nav-open", open);
    document.body.classList.toggle("locked", open);
    toggle.setAttribute("aria-expanded", String(open));
    toggle.setAttribute("aria-label", open ? "Close navigation" : "Open navigation");
    if (open) (sidebar.querySelector('[aria-current="page"]') || sidebar.querySelector("a"))?.focus();
  }
  toggle?.addEventListener("click", () => setNav(!document.body.classList.contains("nav-open")));
  document.addEventListener("click", (e) => {
    if (document.body.classList.contains("nav-open") && !sidebar.contains(e.target) && !toggle.contains(e.target)) setNav(false);
  });
  sidebar?.addEventListener("click", (e) => { if (e.target.closest("a")) setNav(false); });

  // ---------------------------------------------------------------- copy buttons
  $$(".code .copy").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const text = btn.closest(".code").querySelector("pre").innerText.replace(/\n$/, "");
      try {
        await navigator.clipboard.writeText(text);
        btn.textContent = "Copied";
      } catch {
        btn.textContent = "Select and copy";
      }
      btn.classList.add("copied");
      clearTimeout(btn._t);
      btn._t = setTimeout(() => { btn.textContent = "Copy"; btn.classList.remove("copied"); }, 1600);
    });
  });

  // ---------------------------------------------------------------- table of contents tracking
  const tocLinks = $$(".rail .toc a");
  if (tocLinks.length && "IntersectionObserver" in window) {
    const targets = tocLinks.map((a) => document.getElementById(decodeURIComponent(a.hash.slice(1)))).filter(Boolean);
    const visible = new Set();
    const mark = () => {
      let current = null;
      for (const h of targets) {
        if (visible.has(h)) { current = h; break; }
      }
      if (!current) {
        // Between headings: the last heading above the viewport is the current section.
        for (const h of targets) if (h.getBoundingClientRect().top < 120) current = h;
      }
      tocLinks.forEach((a) => a.classList.toggle("active", current && a.hash === "#" + current.id));
    };
    const io = new IntersectionObserver((entries) => {
      entries.forEach((en) => (en.isIntersecting ? visible.add(en.target) : visible.delete(en.target)));
      mark();
    }, { rootMargin: "-70px 0px -65% 0px" });
    targets.forEach((t) => io.observe(t));
    addEventListener("scroll", () => { if (!visible.size) mark(); }, { passive: true });
  }

  // ---------------------------------------------------------------- search
  const dlg = $("#search");
  const input = $("#search-q");
  const list = $("#search-results");
  const opener = $(".search-open");
  const kbd = $(".search-open kbd");
  if (kbd) kbd.textContent = isMac ? "⌘ K" : "Ctrl K";
  let index = null, loading = null, results = [], sel = 0, lastFocus = null;

  const norm = (s) => s.toLowerCase().normalize("NFKD").replace(/[̀-ͯ]/g, "");
  const escHtml = (s) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function load() {
    if (!loading) {
      loading = fetch("/docs/search.json").then((r) => r.json()).then((data) => {
        index = data.entries.map((e) => {
          const page = data.pages[e.p];
          return { ...e, page, nt: norm(page.t), nh: norm(e.h), nx: norm(e.x), nd: norm(page.d || "") };
        });
      }).catch(() => { index = []; });
    }
    return loading;
  }

  function score(entry, terms) {
    let s = 0;
    for (const t of terms) {
      let hit = 0;
      if (entry.nt.includes(t)) hit += entry.nt.startsWith(t) ? 14 : 10;
      if (entry.nh.includes(t)) hit += entry.nh.startsWith(t) ? 9 : 6;
      if (!entry.h && entry.nd.includes(t)) hit += 3;
      const i = entry.nx.indexOf(t);
      if (i >= 0) hit += 2 + Math.min(3, entry.nx.split(t).length - 1) * 0.5;
      if (!hit) return 0;                     // every term must match somewhere
      s += hit;
    }
    return s;
  }

  function snippet(entry, terms) {
    const text = entry.x || entry.page.d || "";
    const low = norm(text);
    let at = -1;
    for (const t of terms) { at = low.indexOf(t); if (at >= 0) break; }
    let start = Math.max(0, at - 60);
    if (start > 0) start = text.indexOf(" ", start) + 1 || start;
    let out = text.slice(start, start + 170);
    if (start > 0) out = "…" + out;
    if (start + 170 < text.length) out += "…";
    let html = escHtml(out);
    for (const t of terms) {
      if (t.length < 2) continue;
      html = html.replace(new RegExp("(" + t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + ")", "ig"), "<mark>$1</mark>");
    }
    return html;
  }

  function render() {
    const q = norm(input.value.trim());
    list.innerHTML = "";
    if (!q) {
      list.innerHTML = '<li class="search-empty">Type to search every page: commands, flags, terms, numbers.</li>';
      results = [];
      return;
    }
    const terms = q.split(/\s+/).filter(Boolean);
    const seen = new Set();
    results = (index || [])
      .map((e) => ({ e, s: score(e, terms) }))
      .filter((r) => r.s > 0)
      .sort((a, b) => b.s - a.s)
      .filter((r) => { const k = r.e.page.u + "#" + r.e.i; if (seen.has(k)) return false; seen.add(k); return true; })
      .slice(0, 12);
    if (!results.length) {
      list.innerHTML = `<li class="search-empty">No page mentions “${escHtml(input.value.trim())}”. Try a shorter word, or a term such as canary, oracle or spec.</li>`;
      return;
    }
    sel = 0;
    results.forEach((r, i) => {
      const li = document.createElement("li");
      li.setAttribute("role", "option");
      li.id = "sr-" + i;
      const href = r.e.page.u + (r.e.i ? "#" + r.e.i : "");
      const path = escHtml(r.e.page.s) + " / " + escHtml(r.e.page.t);
      li.innerHTML = `<a href="${href}" tabindex="-1"><span class="r-path">${path}</span>` +
        `<span class="r-title">${escHtml(r.e.h || r.e.page.t)}</span><span class="r-snip">${snippet(r.e, terms)}</span></a>`;
      li.addEventListener("mousemove", () => select(i));
      li.addEventListener("click", close);
      list.appendChild(li);
    });
    select(0);
  }

  function select(i) {
    const items = $$("li[role=option]", list);
    if (!items.length) return;
    sel = (i + items.length) % items.length;
    items.forEach((li, k) => li.setAttribute("aria-selected", String(k === sel)));
    input.setAttribute("aria-activedescendant", "sr-" + sel);
    items[sel].scrollIntoView({ block: "nearest" });
  }

  function open() {
    lastFocus = document.activeElement;
    dlg.hidden = false;
    document.body.classList.add("locked");
    input.value = "";
    render();
    input.focus();
    load().then(() => { if (input.value) render(); });
  }

  function close() {
    dlg.hidden = true;
    document.body.classList.remove("locked");
    input.removeAttribute("aria-activedescendant");
    lastFocus?.focus?.();
  }

  opener?.addEventListener("click", open);
  $(".search-close")?.addEventListener("click", close);
  dlg?.addEventListener("mousedown", (e) => { if (e.target === dlg) close(); });
  input?.addEventListener("input", () => { if (index) render(); else load().then(render); });
  input?.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); select(sel + 1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); select(sel - 1); }
    else if (e.key === "Enter") {
      const a = $$("li[role=option] a", list)[sel];
      if (a) { e.preventDefault(); close(); location.href = a.href; }
    }
  });
  // Keep focus inside the dialog while it is open.
  dlg?.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.preventDefault(); close(); }
    if (e.key === "Tab") {
      const f = [input, $(".search-close")];
      const i = f.indexOf(document.activeElement);
      e.preventDefault();
      f[(i + (e.shiftKey ? -1 : 1) + f.length) % f.length].focus();
    }
  });
  document.addEventListener("keydown", (e) => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName) || document.activeElement?.isContentEditable;
    if ((e.key === "k" || e.key === "K") && (e.metaKey || e.ctrlKey)) { e.preventDefault(); dlg.hidden ? open() : close(); }
    else if (e.key === "/" && !typing && dlg.hidden) { e.preventDefault(); open(); }
    else if (e.key === "Escape" && document.body.classList.contains("nav-open")) { setNav(false); toggle.focus(); }
  });
})();

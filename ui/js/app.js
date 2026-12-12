/* 界面：按地址栏 # 后面的名字切换页面。
   数据来自 api.js：由程序打开时是真实数据，静态预览时是 mock-data.js 的假数据。
   所有给人看的文字都写成 T(中文原文)，翻译在 ui/i18n/<语言>.json（见 i18n.js）。 */
(function () {
  "use strict";
  var M = window.MOCK, A = window.AWY, LIVE = A.live, I = window.I18N, T = window.T;
  var app = document.getElementById("app");
  // 液态玻璃主题（决定 0013）：还有一些小毛病，用户决定先不放出来（2026-11-21）。
  // 代码都留着（css/glass.css、js/glass.js、主题面板）；改成 true 就会在侧边栏「设置」下面出现「主题」入口。
  var GLASS_ENABLED = false;

  function pages() {
    return [
      { id: "today", name: T("今天"), icon: "sun" },
      { id: "chat", name: T("陪我聊聊"), icon: "chat" },
      { id: "memory", name: T("记忆"), icon: "book" },
      { id: "log", name: T("写入日志"), icon: "clock" },
      { id: "brain", name: T("由谁来回答"), icon: "spark" },
      { id: "settings", name: T("设置"), icon: "gear" }
    ];
  }

  // 左边「QQ 连接」：点开后下面是三个子页（决定 0015）
  function qqPages() {
    return [
      { id: "qq-conn", name: T("连接"), icon: "plug" },
      { id: "qq-private", name: T("私人 Bot"), icon: "person" },
      { id: "qq-group", name: T("群聊 Bot"), icon: "chat" }
    ];
  }
  // 「QQ 工具」：私聊、群聊各自开哪些工具；「QQ 指令」：一页列出所有指令（决定 0018）
  function qqToolPages() {
    return [
      { id: "qq-tools-private", name: T("私聊工具"), icon: "person" },
      { id: "qq-tools-group", name: T("群聊工具"), icon: "chat" }
    ];
  }
  var navQQOpen = false, navToolsOpen = false;

  /* ---------- 小工具 ---------- */
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function ico(name) { return '<span class="ico" data-icon="' + name + '"></span>'; }
  function head(title, sub, right) {
    return '<header class="page-head"><div><h1 data-sketch="underline" data-sketch-tone="soft">' + title + "</h1>" +
      (sub ? '<p class="sub">' + sub + "</p>" : "") + "</div>" + (right || "") + "</header>";
  }
  function toast(msg) {
    var t = document.getElementById("toast");
    t.textContent = msg; t.classList.add("show");
    clearTimeout(toast._t); toast._t = setTimeout(function () { t.classList.remove("show"); }, 2200);
  }
  function sw(id, checked, label, track) {
    return '<label class="switch"><input type="checkbox" id="' + id + '"' + (checked ? " checked" : "") + (track ? " data-save" : "") + '>' +
      '<span class="track" data-sketch data-sketch-tone="soft"><span class="knob"></span></span>' +
      (label ? "<span>" + label + "</span>" : "") + "</label>";
  }
  function fail(e) { toast(e && e.message ? e.message : T("出错了")); }
  // 对话框：buttons = [{key, label, primary}]，返回 Promise，得到被点按钮的 key；按 Esc 或点外面得到 null。
  // 正文里也可以放带 data-ans="..." 的按钮（比如存档列表里每一项的「启用」）。
  function choose(title, bodyHtml, buttons, opts) {
    opts = opts || {};
    return new Promise(function (resolve) {
      var mask = document.createElement("div");
      mask.className = "ask-mask";
      mask.innerHTML = '<div class="card ask' + (opts.wide ? " wide" : "") + '" role="dialog" aria-modal="true" aria-labelledby="ask-t" data-sketch>' +
        '<h2 id="ask-t">' + esc(title) + "</h2>" + bodyHtml + '<div class="ask-btns">' + buttons.map(function (b) {
          return '<button class="btn ' + (b.primary ? "primary" : "quiet") + '" data-sketch' + (b.primary ? "" : ' data-sketch-tone="soft"') +
            ' data-ans="' + esc(b.key) + '">' + esc(b.label) + "</button>";
        }).join("") + "</div></div>";
      document.body.appendChild(mask);
      window.Sketch && Sketch.init(mask);
      var first = mask.querySelector(".ask-btns .btn.primary");
      if (first) first.focus();
      function done(v) { document.removeEventListener("keydown", onKey); mask.remove(); resolve(v); }
      function onKey(e) { if (e.key === "Escape") done(null); }
      document.addEventListener("keydown", onKey);
      mask.addEventListener("click", function (e) {
        var a = e.target.closest("[data-ans]");
        if (a) done(a.getAttribute("data-ans"));
        else if (e.target === mask) done(null);
      });
    });
  }
  // 「是 / 否」确认框：点「是」得到 true。
  function ask(title, bodyHtml) {
    return choose(title, bodyHtml, [{ key: "no", label: T("否") }, { key: "yes", label: T("是"), primary: true }])
      .then(function (k) { return k === "yes"; });
  }

  /* ---------- 没保存的修改（决定 0012）：不自动保存；有改动时「保存」按钮一直高亮，想离开时提醒 ---------- */
  var dirty = { root: null, snap: "", save: null };
  function formValues(root) {
    var o = {};
    root.querySelectorAll("[data-save]").forEach(function (el) { o[el.id] = el.type === "checkbox" ? el.checked : el.value; });
    return JSON.stringify(o);
  }
  function trackForm(root, saveFn) { dirty.root = root; dirty.save = saveFn; dirty.snap = root ? formValues(root) : ""; updateDirty(); }
  function isDirty() { return !!(dirty.root && document.body.contains(dirty.root) && formValues(dirty.root) !== dirty.snap); }
  function updateDirty() {
    var d = isDirty();
    document.querySelectorAll(".save-btn").forEach(function (b) { b.classList.toggle("dirty", d); });
    document.querySelectorAll(".save-note").forEach(function (n) { n.hidden = !d; });
  }
  // 要离开（换页、切语言、翻引导的下一步）之前调用：有没保存的修改就问一句。得到 true 才继续。
  function leaveOk() {
    if (!isDirty()) return Promise.resolve(true);
    return choose(T("有修改还没保存"), "<p>" + T("刚才改的设置还没保存。不保存就离开，这些修改会丢掉。") + "</p>",
      [{ key: "stay", label: T("留在这里") }, { key: "drop", label: T("不保存") }, { key: "save", label: T("保存"), primary: true }])
      .then(function (k) {
        if (k === "drop") { dirty.root = null; return true; }
        if (k === "save" && dirty.save) return dirty.save().then(function () { return true; }, function (e) { fail(e); return false; });
        return false;
      });
  }
  function lines(v) { return v.split("\n").map(function (x) { return x.trim(); }).filter(Boolean); }

  // 一键安装：确认后让后台打开 PowerShell 窗口；之后每 5 秒看一次装好没有，装好了自动刷新页面
  var installWatch = null;
  function startInstall(id) {
    data.brains().then(function (list) {
      var b = list.filter(function (x) { return x.id === id; })[0];
      if (!b || !b.install) { go(); return; }
      var it = b.install;
      return ask(T("安装 {name}？", { name: it.title }),
        "<p>" + T("会打开一个 PowerShell 窗口，从官方网站下载并运行安装程序。运行的命令是：") + "</p>" +
        "<p><code>" + esc(it.cmd) + "</code></p>" +
        "<p>" + T("装好后它会自动启动一次，请按提示{login}。登录完关掉那个窗口，回到这里就能用了。", { login: esc(it.login) }) + "</p>"
      ).then(function (ok) {
        if (!ok) return;
        if (!LIVE) { toast(T("（预览演示）这里会打开 PowerShell 窗口")); return; }
        return A.post("/api/install/" + id).then(function (r) {
          toast(r.message);
          clearInterval(installWatch);
          var tries = 0;
          installWatch = setInterval(function () {
            if (++tries > 180 || (location.hash || "#today") !== "#brain") { clearInterval(installWatch); return; }
            data.brains().then(function (l) {
              var nb = l.filter(function (x) { return x.id === id; })[0];
              if (nb && !nb.install) { clearInterval(installWatch); toast(T("{name} 装好了", { name: it.title })); go(); }
            });
          }, 5000);
        });
      });
    }).catch(fail);
  }
  // AI 的回复按 Markdown 显示（md.js：先转义再加标签，防止注入）；md.js 没加载到时退回最简单的加粗和代码
  function rich(s) {
    if (window.MD) return MD.render(s);
    return esc(s).replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>").replace(/`([^`\n]+)`/g, "<code>$1</code>").replace(/\n/g, "<br>");
  }

  /* ---------- 偏好（头像、壁纸、侧边栏）：程序里存数据目录，预览时存浏览器 ---------- */
  var prefs = {
    cache: {},
    load: function () {
      if (LIVE) return A.get("/api/prefs").then(function (p) { prefs.cache = p; }).catch(function () {});
      ["avatar", "wallpaper", "veil", "side", "lang", "tlorder", "skin", "glassbg", "glassmode", "glassveil", "motion"].forEach(function (k) {
        try { var v = localStorage.getItem("awy." + k); if (v != null) prefs.cache[k] = v; } catch (e) {}
      });
      return Promise.resolve();
    },
    get: function (k) { return prefs.cache[k] == null ? null : prefs.cache[k]; },
    set: function (k, v) {
      if (v == null) delete prefs.cache[k]; else prefs.cache[k] = v;
      if (LIVE) {
        if (v == null) return A.del("/api/prefs/" + k);
        return A.post("/api/prefs/" + k, (k === "avatar" || k === "wallpaper") ? { data: v } : { value: v });
      }
      try { if (v == null) localStorage.removeItem("awy." + k); else localStorage.setItem("awy." + k, v); return Promise.resolve(); }
      catch (e) { return Promise.reject(new Error(T("存不下"))); }
    }
  };

  /* ---------- 取数据（真实接口 / 假数据） ---------- */
  var data = {
    status: function () { return LIVE ? A.get("/api/status") : Promise.resolve(M.status); },
    today: function () { return LIVE ? A.get("/api/today") : Promise.resolve(M.today); },
    // 聊天记录分页：一次 30 条；before 是当前最上面那条的 id，往上滑时再要更早的一页
    chat: function (before) {
      if (!LIVE) return Promise.resolve({ more: false, items: before ? [] : M.chat.map(function (m, i) {
        return { id: "mock:" + i, role: m.who, text: m.text, tools: m.tool ? [m.tool] : [] }; }) });
      return A.get("/api/chat/history" + (before ? "?before=" + encodeURIComponent(before) : ""));
    },
    memory: function (q, hist) {
      if (!LIVE) return Promise.resolve({ persona: M.persona, personaMeta: M.personaMeta, facts: M.facts });
      return A.get("/api/memory?q=" + encodeURIComponent(q || "") + (hist ? "&history=1" : ""));
    },
    log: function () { return LIVE ? A.get("/api/log") : Promise.resolve(M.log.map(function (l, i) { return Object.assign({ id: i, undoable: !l.undone }, l); })); },
    brains: function () { return LIVE ? A.get("/api/brains") : Promise.resolve(M.brains); },
    library: function () { return LIVE ? A.get("/api/library") : Promise.resolve(M.library); },
    settings: function () {
      if (LIVE) return A.get("/api/settings");
      var s = M.settings;
      return Promise.resolve({ organize_times: s.times.split("、"), blocked_apps: s.blockedApps.split("\n"),
        blocked_keywords: s.blockedWords.split("\n"), raw_retention_days: s.keepDays, autostart: s.autostart,
        keySaved: s.keySaved, model: s.model, organizer: "deepseek", language: prefs.get("lang") || "" });
    }
  };
  var STATUS = M.status;   // 边栏和各页共用的状态，进入每页时刷新

  /* ---------- 各页面：render.xxx(数据) 返回 HTML ---------- */
  var render = {}, loaders = {};

  loaders.today = function () { return data.today(); };
  // 「今天」时间线的顺序：默认从早到晚；选了从晚到早会记住（偏好 tlorder = "desc"）
  var todayTimeline = [];
  function tlDesc() { return prefs.get("tlorder") === "desc"; }
  function tlOrderLabel() { return (tlDesc() ? "↓ " + T("从晚到早") : "↑ " + T("从早到晚")); }
  function timelineRows(list) {
    if (!list.length) return '<li class="away"><span class="when">—</span><span class="what muted">' + T("今天还没有记录") + "</span><span></span></li>";
    var rows = tlDesc() ? list.slice().reverse() : list;
    return rows.map(function (r, i) {
      return '<li class="' + (r.away ? "away " : "") + 'enter" style="--i:' + (i + 3) + '"><span class="when">' + esc(r.when) +
        '</span><span class="what">' + (r.away ? '<span class="muted">' + esc(r.t) + "</span>" :
          "<b>" + esc(r.app) + "</b>" + (r.t ? ' <span class="t">· ' + esc(r.t) + "</span>" : "")) +
        '</span><span class="dur">' + esc(r.dur) + "</span></li>";
    }).join("");
  }
  function toggleTimelineOrder() {
    prefs.set("tlorder", tlDesc() ? null : "desc").catch(fail);
    var list = document.getElementById("tl-list"), lab = document.getElementById("tl-order-lab");
    if (list) list.innerHTML = timelineRows(todayTimeline);
    if (lab) lab.textContent = tlOrderLabel();
  }
  render.today = function (t) {
    var h = head(T("今天"), new Date(todayStr() + "T12:00:00").toLocaleDateString(I.locale, { month: "long", day: "numeric", weekday: "long" }) +
      (STATUS.timezone ? ' <span class="small">· ' + esc(STATUS.timezone) + " " + esc(STATUS.now || "") + "</span>" : ""),
      '<button class="btn primary" data-sketch data-act="organize">' + ico("spark") + T("现在整理一次") + "</button>");
    h += '<p class="hello enter" style="--i:0">' + esc(t.greeting) + "</p>";
    h += '<div class="grid-3 section">';
    t.stats.forEach(function (s, i) {
      h += '<div class="card stat enter" style="--i:' + (i + 1) + '" data-sketch><div class="num">' + esc(s.num) +
        '</div><div class="lab">' + esc(s.lab) + "</div></div>";
    });
    h += '</div><div class="grid-2 section" style="grid-template-columns: 3fr 2fr">';
    todayTimeline = t.timeline;
    h += '<section><h2 class="tl-head">' + T("时间线") + ' <span class="small">' + T("只在本机，不会原样发给 AI") + "</span>" +
      '<button class="chip filter tl-order" data-sketch data-sketch-tone="soft" data-act="tl-order" title="' + esc(T("点一下换个顺序")) + '">' +
      '<span id="tl-order-lab">' + tlOrderLabel() + "</span></button>" +
      '</h2><ul class="timeline" id="tl-list">' + timelineRows(t.timeline) + "</ul></section>";
    var max = Math.max.apply(null, t.apps.map(function (a) { return a.min; }).concat([1]));
    h += "<section><h2>" + T("按软件") + '</h2><div class="apps">';
    if (!t.apps.length) h += '<p class="small">' + T("还没有数据") + "</p>";
    t.apps.forEach(function (a) {
      h += '<div class="row"><span>' + esc(a.name) + '</span><span class="bar" data-sketch data-sketch-tone="soft"><i style="width:calc(' +
        (a.min / max * 100) + '% - 6px)"></i></span><span class="n">' + T("{h}时{m}分", { h: Math.floor(a.min / 60), m: a.min % 60 }) + "</span></div>";
    });
    return h + "</div></section></div>";
  };

  loaders.chat = function () { return Promise.all([data.chat(), data.brains()]); };
  render.chat = function (d) {
    var history = d[0].items, brains = d[1];
    chatPage.more = d[0].more; chatPage.cursor = history.length ? history[0].id : null; chatPage.loading = false;
    chatPage.lastId = history.length ? history[history.length - 1].id : null;
    var who = brains.filter(function (b) { return b.id === STATUS.chatBrain; })[0];
    chatPage.images = who ? who.images : null;   // 这个大脑能不能看图：true / false / null（还不知道，发了才知道）
    chatPage.brainName = who ? who.name : "";
    var right = '<div class="head-tools"><span class="small">' +
      T("现在由 {name} 回答", { name: '<a href="#brain">' + esc(who ? who.name : T("未选择")) + "</a>" }) + "</span>" +
      '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="wall-panel" aria-expanded="false">' + ico("image") + T("壁纸") + "</button>" +
      '<div class="wall-panel card" id="wall-panel" data-sketch hidden>' +
      "<h3>" + T("聊天壁纸") + '</h3><p class="small">' + T("选一张自己喜欢的图片。图片只存在这台电脑上。") + "</p>" +
      '<label class="btn primary" data-sketch>' + ico("image") + T("选择图片") + '<input type="file" id="wall-file" accept="image/*" hidden></label>' +
      '<label class="range"><span>' + T("图片更明显") + '</span><input type="range" id="wall-veil" min="0" max="90" step="5"><span>' + T("字更清楚") + "</span></label>" +
      '<button class="btn quiet" data-act="wall-reset">' + ico("undo") + T("恢复默认") + "</button></div></div>";
    var h = '<div class="chat">' + head(T("陪我聊聊"), T("这里的 AI 会先看一眼你的记忆再说话；你说「记住……」它就会记下来。"), right);
    h += '<div class="msgs-wrap" id="msgs-wrap"><div class="chat-wall" id="chat-wall"></div><div class="msgs" id="msgs">';
    h += moreHint();
    if (!history.length) h += '<p class="small" style="text-align:center;margin-top:30px">' + T("还没有聊过天。说点什么吧。") + "</p>";
    h += msgList(history, true);
    h += '</div></div><div class="attach-row" id="attach-row" hidden></div>' +
      '<div class="compose"><button class="btn quiet attach-btn" data-sketch data-sketch-tone="soft" data-act="attach" title="' +
      esc(T("加图片（也可以直接粘贴或拖进来）")) + '" aria-label="' + esc(T("加图片")) + '">' + ico("image") + "</button>" +
      '<input type="file" id="attach-file" accept="image/*" multiple hidden>' +
      '<span class="input-wrap" data-sketch><textarea class="textarea" id="say" rows="1" placeholder="' +
      esc(T("想说点什么……（Enter 发送，Shift+Enter 换行，可以粘贴图片）")) + '"></textarea></span>' +
      '<button class="btn primary" data-sketch data-act="send" id="send-btn">' + ico("send") + T("发送") + "</button></div></div>";
    return h;
  };
  /* 聊天记录很长时：只画最近 30 条，滑到顶部再自动加载更早的一页，滚动位置保持不动 */
  var chatPage = { more: false, cursor: null, loading: false, images: null, brainName: "", lastId: null, timer: 0 };
  /* QQ 上聊的也会出现在这里：聊天页开着时每 8 秒看一眼有没有新的（只补 QQ 来的，这里发的已经显示了） */
  function idAfter(a, b) {
    if (!b) return true;
    var pa = a.split(":"), pb = b.split(":");
    return pa[0] > pb[0] || (pa[0] === pb[0] && +pa[1] > +pb[1]);
  }
  function chatPoll(delay) {
    clearTimeout(chatPage.timer);
    if (!LIVE) return;
    chatPage.timer = setTimeout(function () {
      var box = document.getElementById("msgs");
      if (!box) return;                    // 离开聊天页了：不再看
      if (sending) { chatPoll(); return; }
      data.chat().then(function (page) {
        if (!document.getElementById("msgs")) return;
        var fresh = page.items.filter(function (m) { return m.via === "qq" && idAfter(m.id, chatPage.lastId); });
        if (page.items.length) chatPage.lastId = page.items[page.items.length - 1].id;
        if (fresh.length) {
          var near = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
          var seps = box.querySelectorAll(".day-sep"), lastDay = seps.length ? seps[seps.length - 1].getAttribute("data-day") : null;
          var h = "";
          fresh.forEach(function (m) { var d = dayOf(m); if (d && d !== lastDay) { h += divider(d); lastDay = d; } h += msg(m, 0, true); });
          box.insertAdjacentHTML("beforeend", h);
          Sketch.init(box); loadImgs(box);
          if (near) box.scrollTop = box.scrollHeight;
        }
        chatPoll();
      }, function () { chatPoll(); });
    }, delay == null ? 8000 : delay);
  }
  function moreHint() {
    return '<div class="more-hint small" id="more-hint"' + (chatPage.more ? "" : " hidden") + ">" + T("往上滑，加载更早的聊天") + "</div>";
  }
  // 「今天」以后台为准：设置里选了别的地区时，和电脑的日期可能不一样
  function todayStr() {
    if (STATUS && STATUS.today) return STATUS.today;
    var n = new Date();
    return n.getFullYear() + "-" + String(n.getMonth() + 1).padStart(2, "0") + "-" + String(n.getDate()).padStart(2, "0");
  }
  function dayOf(m) { return (m.ts || "").slice(0, 10); }
  function dayLabel(day) {
    if (!day) return "";
    var d = new Date(day + "T00:00:00"), today = new Date(todayStr() + "T00:00:00");
    var diff = Math.round((today - d) / 86400000);
    if (diff === 0) return T("今天");
    if (diff === 1) return T("昨天");
    return d.toLocaleDateString(I.locale, { month: "long", day: "numeric", weekday: "short" });
  }
  function divider(day) { return '<div class="day-sep" data-day="' + esc(day) + '"><span>' + esc(dayLabel(day)) + "</span></div>"; }
  // 一串消息（从旧到新），每换一天插一条日期分隔线
  function msgList(items, animate) {
    var h = "", last = null;
    items.forEach(function (m, i) {
      var day = dayOf(m);
      if (day && day !== last) { h += divider(day); last = day; }
      h += msg(m, animate ? i : 0, !animate);
    });
    return h;
  }
  function loadOlder() {
    var box = document.getElementById("msgs");
    if (!box || !chatPage.more || chatPage.loading || !chatPage.cursor) return;
    chatPage.loading = true;
    var hint = document.getElementById("more-hint");
    hint.textContent = T("正在加载……");
    data.chat(chatPage.cursor).then(function (page) {
      chatPage.loading = false;
      chatPage.more = page.more;
      hint.textContent = T("往上滑，加载更早的聊天");
      hint.hidden = !page.more;
      if (!page.items.length) return;
      chatPage.cursor = page.items[0].id;
      var oldH = box.scrollHeight, oldTop = box.scrollTop;
      var tmp = document.createElement("div");
      tmp.innerHTML = msgList(page.items, false);
      var next = hint.nextSibling;
      // 新加载的最后一天和原来最上面的是同一天：去掉原来那条重复的日期线
      var lastDay = dayOf(page.items[page.items.length - 1]);
      if (next && next.classList && next.classList.contains("day-sep") && next.getAttribute("data-day") === lastDay) next.remove();
      next = hint.nextSibling;
      while (tmp.firstChild) box.insertBefore(tmp.firstChild, next);
      Sketch.init(box); loadImgs(box);
      box.scrollTop = box.scrollHeight - oldH + oldTop;   // 内容加在上面，眼前看到的位置不跳
    }).catch(function (e) { chatPage.loading = false; hint.textContent = (e && e.message) || T("出错了"); });
  }
  function msg(m, i, still) {
    var ai = m.role !== "me";
    return '<div class="msg ' + (ai ? "ai" : "me") + (still ? "" : " enter") + '" style="--i:' + Math.min(i || 0, 8) + '" data-sketch' + (ai ? "" : ' data-sketch-tone="soft"') + ">" +
      '<div class="who">' + (ai ? T("陪着你") : T("我")) + (m.via === "qq" ? ' <span class="via">QQ</span>' : "") + "</div>" +
      ((m.tools || []).map(function (t) { return '<div class="tool">' + ico("book") + esc(t) + "</div>"; }).join("")) +
      msgImgs(m.images) +
      (m.text || ai ? '<div class="body">' + (ai ? aiBody(m) : esc(m.text).replace(/\n/g, "<br>")) + "</div>" : "") + "</div>";
  }
  // QQ 上的回复：[不回] 显示成一行小字，[分条] 换段，表情包 / 发图 / 戳一戳显示成小标记
  function aiBody(m) {
    if (m.via !== "qq") return rich(m.text);
    if (/^\s*\[不回\][\s。.…]*$/.test(m.text || "")) return '<p class="small muted">' + T("（她看了，没回）") + "</p>";
    return rich(String(m.text || "").replace(/\[不回\]/g, "").replace(/\s*\[分条\]\s*/g, "\n\n")
      .replace(/\[表情包[:：]\s*([^\]\n]*)\]/g, "〔" + T("表情包") + "：$1〕").replace(/\[发图[:：]\s*([^\]\n]*)\]/g, "〔" + T("图片") + "：$1〕")
      .replace(/\[戳一戳\]/g, "〔" + T("戳了戳你") + "〕")
      .replace(/\[记一下[:：]\s*([^\]\n]*)\]/g, "〔" + T("记下了") + "：$1〕"));
  }
  // 消息里的图片：刚发的直接用 data: 地址；聊天记录里的是「日期/编号.jpg」，要带着钥匙去后台取（loadImgs）
  function msgImgs(list) {
    if (!list || !list.length) return "";
    return '<div class="msg-imgs">' + list.map(function (src) {
      var local = /^data:image\//.test(src);
      return '<button type="button" class="msg-img" data-act="img-view" aria-label="' + esc(T("看大图")) + '"><img ' +
        (local ? 'src="' + esc(src) + '"' : 'data-img="' + esc(src) + '"') + ' alt=""></button>';
    }).join("") + "</div>";
  }
  function loadImgs(root) {
    var box = document.getElementById("msgs");
    Array.prototype.forEach.call(root.querySelectorAll("img[data-img]"), function (im) {
      var ref = im.getAttribute("data-img");
      im.removeAttribute("data-img");
      if (!LIVE) { im.closest(".msg-img").classList.add("gone"); return; }
      A.blob("/api/chat/image/" + ref).then(function (b) {
        var nearBottom = box && box.scrollHeight - box.scrollTop - box.clientHeight < 60;
        im.onload = function () { if (nearBottom && box) box.scrollTop = box.scrollHeight; };
        im.src = URL.createObjectURL(b);
      }, function () {
        var btn = im.closest(".msg-img");
        btn.classList.add("gone"); btn.title = T("这张图片已经不在这台电脑上了");
      });
    });
  }
  function viewImg(src) {
    if (!src) return;
    var mask = document.createElement("div");
    mask.className = "img-view";
    mask.innerHTML = '<img src="' + esc(src) + '" alt="">';
    mask.addEventListener("click", function () { mask.remove(); });
    document.body.appendChild(mask);
  }

  /* 待发送的图片：选择 / 粘贴 / 拖进来的，先缩小成 JPEG（最长边 1600），发送时一起带上 */
  var MAX_IMAGES = 4, pending = [];
  function addImages(files) {
    files = Array.prototype.filter.call(files || [], function (f) { return /^image\//.test(f.type); });
    if (!files.length) return;
    if (chatPage.images === false) { toast(T("{name} 看不了图片。换一个能看图的大脑再发吧", { name: chatPage.brainName })); return; }
    files.forEach(function (f) {
      if (pending.length >= MAX_IMAGES) { toast(T("一次最多 {n} 张图片", { n: MAX_IMAGES })); return; }
      var item = { url: null, t: Date.now() };   // 先占位：缩小是异步的，这样顺序和张数都不会乱
      pending.push(item);
      shrink(f, false, 1600, function (url) { item.url = url; drawPending(); });
    });
  }
  function readyImages() { return pending.filter(function (p) { return p.url; }).map(function (p) { return p.url; }); }
  function drawPending() {
    var row = document.getElementById("attach-row");
    if (!row) return;
    row.hidden = !readyImages().length;
    row.innerHTML = pending.map(function (p, i) {
      return p.url ? '<span class="attach-item"><img src="' + esc(p.url) + '" alt=""><button type="button" data-act="attach-del" data-id="' + i +
        '" aria-label="' + esc(T("去掉这张")) + '">×</button></span>' : "";
    }).join("");
  }

  // 分类小标签：[全部 12] [偏好 5] ……，点了只看这一类
  function chips(group, counts, order, names, cur) {
    var total = 0; Object.keys(counts).forEach(function (k) { total += counts[k]; });
    var keys = order.filter(function (k) { return counts[k]; }).concat(Object.keys(counts).filter(function (k) { return order.indexOf(k) < 0; }));
    return '<div class="filter-row" role="group">' + [""].concat(keys).map(function (k) {
      var on = (cur || "") === k;
      return '<button class="chip filter' + (on ? " on" : "") + '" data-sketch' + (on ? ' data-sketch-tone="accent"' : ' data-sketch-tone="soft"') +
        ' data-act="filter" data-group="' + group + '" data-id="' + esc(k) + '" aria-pressed="' + on + '">' +
        esc(k ? names[k] || k : T("全部")) + ' <span class="n">' + (k ? counts[k] : total) + "</span></button>";
    }).join("") + "</div>";
  }
  function exportBtn(kind) {
    return '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="export" data-id="' + kind + '">' + ico("download") + T("导出 TXT") + "</button>";
  }
  var CAT_ORDER = ["trait", "preference", "habit", "relation", "health", "plan", "state", "event", "shared"];
  function factItem(f, i) {
    return '<li class="fact' + (f.gone ? " gone" : "") + ' enter" style="--i:' + Math.min(i + 1, 10) + '"><span class="txt">' +
      (f.confirmed ? '<span class="ok">' + ico("check") + "</span>" : "") + esc(f.text) +
      '</span><span class="tags"><span class="chip" data-sketch data-sketch-tone="soft">' + esc(f.cat) +
      '</span><span class="imp" title="' + esc(T("重要程度")) + '">' + "●●●".slice(0, f.imp) + "○○○".slice(f.imp) + "</span>" +
      (f.src ? '<span class="src src-' + esc(f.srcKey || "") + '" title="' + esc(T("这条记忆是谁说的")) + '">' + esc(f.src) + "</span>" : "") +
      "<span>" + esc(f.when) + "</span></span>" +
      (f.gone ? '<span class="small" style="grid-column:1/-1">' + esc(f.gone) + "</span>" : "") + "</li>";
  }

  var memState = { q: "", hist: false, cat: "" };
  loaders.memory = function () { return data.memory(memState.q, memState.hist); };
  render.memory = function (d) {
    var h = head(T("记忆"), T("AI 对你的了解。写错了的可以到「写入日志」里撤回，被推翻的旧事实会划掉保留。"), exportBtn("memory"));
    h += '<section class="card persona lined enter" style="--i:0" data-sketch><h2 style="margin-bottom:8px">' + T("核心画像") + "</h2>";
    if (!d.persona.length) h += '<p class="muted">' + T("还没有核心画像。") + "</p>";
    d.persona.forEach(function (p) { h += "<p>" + esc(p) + "</p>"; });
    h += '<p class="small meta">' + esc(d.personaMeta) + "</p></section>";
    h += '<section class="section"><div class="toolbar"><span class="input-wrap" data-sketch>' + ico("search") +
      '<input class="input" id="mem-q" placeholder="' + esc(T("按意思搜索，比如：最近睡得怎么样")) + '" value="' + esc(memState.q) + '"></span>' +
      sw("hist", memState.hist, T("也看已经不成立的")) + "</div>";
    var counts = {}, names = {};
    d.facts.forEach(function (f) { var k = f.catKey || f.cat; counts[k] = (counts[k] || 0) + 1; names[k] = f.cat; });
    if (memState.cat && !counts[memState.cat]) memState.cat = "";
    if (d.facts.length) h += chips("cat", counts, CAT_ORDER, names, memState.cat);
    var shown = d.facts.filter(function (f) { return !memState.cat || (f.catKey || f.cat) === memState.cat; });
    if (!shown.length) h += '<ul class="facts"><li class="fact"><span class="txt muted">' + (memState.q ? T("没有找到相关的记忆") : T("记忆库还是空的，整理几次以后这里会慢慢多起来")) + "</span></li></ul>";
    else if (memState.q || memState.cat) h += '<ul class="facts">' + shown.map(factItem).join("") + "</ul>";   // 搜索结果按相关度排，不分组
    else {
      // 「全部」时按大分类分组显示
      var keys = CAT_ORDER.filter(function (k) { return counts[k]; }).concat(Object.keys(counts).filter(function (k) { return CAT_ORDER.indexOf(k) < 0; }));
      keys.forEach(function (k) {
        var items = shown.filter(function (f) { return (f.catKey || f.cat) === k; });
        h += '<h3 class="group-head">' + esc(names[k]) + ' <span class="small">' + items.length + "</span></h3>" +
          '<ul class="facts">' + items.map(factItem).join("") + "</ul>";
      });
    }
    return h + "</section>";
  };

  var logState = { act: "" };
  var ACT_ORDER = ["add_fact", "invalidate_fact", "reinforce_fact", "set_persona", "add_entity", "mark_processed", "undo"];
  loaders.log = function () { return data.log(); };
  render.log = function (list) {
    var h = head(T("写入日志"), T("每一次对记忆的改动都在这里。点「撤销」可以撤回，不会真的删除。"), exportBtn("log"));
    var counts = {}, names = {};
    list.forEach(function (l) { var k = l.actKey || l.act; counts[k] = (counts[k] || 0) + 1; names[k] = l.act; });
    if (logState.act && !counts[logState.act]) logState.act = "";
    if (list.length) h += chips("act", counts, ACT_ORDER, names, logState.act);
    var shown = list.filter(function (l) { return !logState.act || (l.actKey || l.act) === logState.act; });
    h += '<ul class="log">';
    if (!shown.length) h += '<li><span class="small" style="grid-column:1/-1">' + T("还没有任何写入") + "</span></li>";
    var day = null;
    shown.forEach(function (l, i) {
      if (l.day && l.day !== day) { day = l.day; h += '<li class="log-day">' + divider(day) + "</li>"; }   // 按天分组
      h += '<li class="' + (l.undone ? "undone " : "") + 'enter" style="--i:' + Math.min(i, 10) + '"><span class="t">' + esc(l.t) +
        '</span><span class="who">' + esc(l.who) + '</span><span class="what"><span class="act">' + esc(l.act) + "</span>" + esc(l.what) +
        "</span>" + (l.undone ? '<span class="small">' + T("已撤销") + "</span>" : l.undoable ?
          '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="undo" data-id="' + l.id + '">' + ico("undo") + T("撤销") + "</button>" : "<span></span>") + "</li>";
    });
    return h + "</ul>";
  };

  loaders.brain = function () { return data.brains(); };
  // 模型选择：官方会换模型名，所以列表是从官方拿的（「刷新模型列表」），选的模型下架了会提示重选
  function brainModels(b) {
    if (!b.canRefresh && !(b.models && b.models.length)) return "";
    var list = (b.models || []).slice(), h = "";
    var inList = list.some(function (m) { return m.id === b.model; });
    if (b.model && !inList && list.length) {
      list.unshift({ id: b.model, name: b.model + (b.modelState === "legacy" ? T("（旧名字）") : T("（已下架）")) });
    }
    if (b.modelState === "missing") h += '<p class="small warn-text">' + T("你选的「{m}」官方已经没有了，现在先用默认模型。请从下面重新选一个。", { m: esc(b.model) }) + "</p>";
    if (b.modelState === "legacy") h += '<p class="small warn-text">' + T("「{m}」是官方的旧名字，现在还能用，但官方已宣布停用，建议换成列表里的新模型。", { m: esc(b.model) }) + "</p>";
    if (list.length) {
      h += '<label class="model-pick"><span class="small">' + T("模型") + "</span>" +
        '<span class="input-wrap" data-sketch data-sketch-tone="soft"><select class="input model-select" data-id="' + esc(b.id) + '">' +
        list.map(function (m) { return '<option value="' + esc(m.id) + '"' + (m.id === b.model ? " selected" : "") + ">" + esc(m.name) + "</option>"; }).join("") +
        '</select></span><span class="small">' + (b.id === "antigravity" ? T("聊天用 Low 最快；High 会先深度思考，一句话可能要几分钟。")
          : T("聊天和整理时默认关掉深度思考，更快也更省钱。")) + "</span></label>";
    } else {
      h += '<p class="small">' + T("还没拿到模型列表，点「刷新模型列表」。") + "</p>";
    }
    if (b.canRefresh) h += '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="models-refresh" data-id="' + esc(b.id) + '">' +
      ico("undo") + T("刷新模型列表") + "</button>";
    return '<div class="brain-models">' + h + "</div>";
  }
  render.brain = function (brains) {
    function nameOf(id) { var b = brains.filter(function (x) { return x.id === id; })[0]; return b ? b.name : T("未选择"); }
    var h = head(T("由谁来回答"), T("聊天在这里进行，背后的「大脑」由你选。你自己打开这些软件时，它们照常工作、看不到你的记忆。"));
    h += '<div class="grid-2 enter" style="--i:0">' +
      '<section class="card pick" data-sketch data-sketch-tone="accent">' + ico("chat") + '<div><div class="small">' + T("陪我聊聊") + "</div><h2>" + esc(nameOf(STATUS.chatBrain)) + "</h2></div></section>" +
      '<section class="card pick" data-sketch data-sketch-tone="accent">' + ico("spark") + '<div><div class="small">' + T("整理记忆") + "</div><h2>" + esc(nameOf(STATUS.organizeBrain)) + "</h2></div></section></div>";
    h += '<div class="tools section">';
    brains.forEach(function (b, i) {
      var dot = b.state === "ok" ? "" : b.state === "warn" ? " warn" : " off";
      var tags = (STATUS.chatBrain === b.id ? '<span class="chip" data-sketch data-sketch-tone="accent">' + T("聊天用它") + "</span>" : "") +
        (STATUS.organizeBrain === b.id ? '<span class="chip" data-sketch data-sketch-tone="accent">' + T("整理用它") + "</span>" : "");
      var acts = "";
      if (b.canChat && STATUS.chatBrain !== b.id) acts += '<button class="btn primary" data-sketch data-act="use-chat" data-id="' + b.id + '">' + ico("chat") + T("聊天用它") + "</button>";
      if (b.canOrganize && STATUS.organizeBrain !== b.id) acts += '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="use-org" data-id="' + b.id + '">' + ico("spark") + T("整理用它") + "</button>";
      if (b.install) acts += '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="install" data-id="' + b.id + '">' + ico("download") + T("一键安装") + "</button>";
      if (!acts && !tags) acts = '<span class="small">' + T("暂时不能用") + "</span>";
      h += '<div class="card tool-card enter" style="--i:' + (i + 1) + '" data-sketch' + (b.state === "off" ? ' data-sketch-tone="soft"' : "") + ">" +
        '<div class="head"><span class="logo" data-sketch="circle" data-sketch-tone="soft">' + esc(b.logo) + "</span><div><h3>" + esc(b.name) +
        '</h3><div class="small">' + esc(b.kind) + '</div></div><span class="state"><span class="dot' + dot + '"></span>' + esc(b.stateText) + "</span></div>" +
        '<p class="muted">' + esc(b.desc) + "</p>" + (tags ? '<div class="tags-row">' + tags + "</div>" : "") +
        brainModels(b) +
        '<div class="actions">' + acts + "</div></div>";
    });
    h += "</div>";
    return h + '<p class="small section">' + T("订阅制的 AI 会用你自己的账号和额度。把这个软件分享给别人时，对方需要用自己的账号登录自己的工具。") + "</p>";
  };

  function qqLoad() { return LIVE ? A.get("/api/qq") : Promise.resolve(M.qq); }
  loaders["qq-conn"] = loaders["qq-private"] = loaders["qq-group"] = qqLoad;
  loaders["qq-tools-private"] = loaders["qq-tools-group"] = loaders["qq-commands"] = qqLoad;
  render["qq-tools-private"] = function (st) {
    return head(T("私聊工具"), T("私人 Bot 在和你私聊时能用哪些工具。每样单独开关，马上生效。")) +
      '<section class="card section" data-sketch><div id="qq-box" data-view="tools-private">' + qqToolsPrivateBox(st) + "</div></section>";
  };
  render["qq-tools-group"] = function (st) {
    return head(T("群聊工具"), T("群聊 Bot 在群里能用哪些工具。和私聊的开关分开，马上生效。")) +
      '<section class="card section" data-sketch><div id="qq-box" data-view="tools-group">' + qqToolsGroupBox(st) + "</div></section>";
  };
  render["qq-commands"] = function (st) {
    return head(T("QQ 指令"), T("在 QQ 里发这些指令，程序直接处理，不交给 AI 聊天，也不存进聊天记录。")) +
      '<div id="qq-box" data-view="commands">' + qqCommandsBox(st) + "</div>" +
      '<section class="card section" data-sketch><h2 style="margin-bottom:4px">' + T("谁能在群里画图") + '</h2><div id="qq-draw-users"><p class="small">' + T("正在读取…") + "</p></div></section>";
  };
  render["qq-conn"] = function (st) {
    return head(T("连接"), T("QQ 小号通过 NapCat 接进来。")) +
      '<section class="card section" data-sketch><div id="qq-box" data-view="conn">' + qqConnBox(st) + "</div></section>";
  };
  render["qq-private"] = function (st) {
    return head(T("私人 Bot"), T("只和你（主人）私聊，和「陪我聊聊」是同一段对话，能用你的记忆。")) +
      '<section class="card section" data-sketch><div id="qq-box" data-view="private">' + qqPrivateBox(st) + "</div></section>";
  };
  render["qq-group"] = function (st) {
    return head(T("群聊 Bot"), T("在你勾选的群里，被 @ 或有人回复她时说话。用单独的人设和每个群自己的记忆，读不到你的私人记忆。")) +
      '<div id="qq-box" data-view="group">' + qqGroupBox(st) + "</div>" +
      '<section class="card section" data-sketch><h2 style="margin-bottom:4px">' + T("群") + '</h2><div id="qq-groups"><p class="small">' + T("正在读取…") + "</p></div></section>";
  };
  // 群聊 Bot 页按事情分成几张卡片；要打字的卡片各有自己的保存按钮，改了没存时亮起来
  function saveCardBtn() {
    return '<div class="avatar-row"><button class="btn primary card-save" data-sketch data-act="qq-group-save">' + ico("check") + T("保存") + "</button></div>";
  }
  function qqGroupBox(st) {
    if (!st) return '<section class="card section" data-sketch><p class="small">' + T("正在读取…") + "</p></section>";
    var g = st.group || {}, top = "";
    if (!st.enabled) top += '<p class="small" style="color:var(--warm)">' + T("QQ 私人 Bot 还没打开：在「连接」里打开。群聊 Bot 用的是同一个小号。") + "</p>";
    if (g.lastError) top += '<p class="small" style="color:var(--warm)">' + esc(g.lastError) + "</p>";
    var numIn = function (id, v, max, w) {
      return '<span class="input-wrap" data-sketch data-sketch-tone="soft" style="width:' + (w || 100) + 'px"><input class="input" type="number" id="' + id + '" min="0" max="' + max + '" value="' + esc(v) + '"></span>';
    };
    var unit = function (input, text) { return '<div class="avatar-row">' + input + '<span class="small">' + text + "</span></div>"; };
    // 1. 开关、主人、单向门
    var c1 = top + phoneField(T("主人"), st.owner ?
        '<p class="small">' + T("她认得你的主号 {qq}：你在群里说话会标成「主人」，你叫她不受冷却限制。", { qq: '<span class="mono">' + esc(st.owner) + "</span>" }) + "</p>" :
        '<p class="small" style="color:var(--warm)">' + T("还没填主人的 QQ 号：在「私人 Bot」里填，她才认得你。") + "</p>",
        T("群里管她的指令（/close、/silence 这些）和画图指令在左边「QQ 指令」里；看图、表情包、戳一戳、读链接在「QQ 工具 → 群聊工具」里。")) +
      phoneField(T("写进你的记忆"), sw("qqt-groupDigest", g.digest, T("群里和你有关的要点，整理进你的记忆")),
        T("单向：各群先整理自己的记忆，再把「你可能想知道的事」交给你的记忆。群聊 Bot 永远读不到你的记忆。"));
    var h = cmdCard(T("群聊 Bot"), T("只管下面勾选的群；没勾的群的消息直接丢掉，不存也不交给 AI。不主动说自己是 AI，有人认真问也不说谎说自己是真人。"),
      c1, sw("qqt-groupEnabled", g.enabled, T("打开群聊 Bot")));
    // 2. 她是谁：人设、人设微调、用哪个 AI
    var brains = [["", T("和私人 Bot 用同一个 AI")], ["antigravity", "Google Antigravity"], ["deepseek", "DeepSeek API"]];
    h += cmdCard(T("她在群里是谁"), T("和私人 Bot 分开：人设、会话、记忆都是群聊自己的。"),
      phoneField(T("人设"), '<span class="input-wrap" data-sketch data-sketch-tone="soft"><textarea class="textarea" id="qq-group-persona" rows="3" placeholder="' +
        esc(T("空着就是默认：一个普通群友，性格温和、有点幽默，说话自然简短。")) + '">' + esc(g.persona || "") + "</textarea></span>",
        T("写她在群里是什么样的人、怎么说话。")) +
      phoneField(T("人设微调"), sw("qqt-groupStyle", g.style, T("跟着群聊慢慢养成每个群自己的说话习惯")),
        T("整理群记忆时她顺带写一段（500 字以内），每个群各养各的。上面的人设优先；某一个人单独要她改的不采纳。在下面每个群的「看记忆」里能看、能改、能清空。")) +
      phoneField(T("群里用哪个 AI"), '<span class="input-wrap" data-sketch data-sketch-tone="soft"><select class="input" id="qq-group-brain">' +
        brains.map(function (b) { return '<option value="' + b[0] + '"' + (b[0] === (g.brain || "") ? " selected" : "") + ">" + esc(b[1]) + "</option>"; }).join("") + "</select></span>",
        T("Antigravity 每个群一个单独的会话，不带你的记忆工具。")) + saveCardBtn());
    // 3. 额度：回复上限、冷却、读链接
    h += cmdCard(T("额度"), T("防止有人刷你的额度。"),
      phoneField(T("每个群每天最多回"), numIn("qq-group-limit", g.dailyLimit, 1000), T("用完了就不说话（不会在群里说「次数用完了」）。")) +
      phoneField(T("同一个人连着叫"), unit(numIn("qq-group-cool", g.cooldown, 3600), T("秒内只理一次")), T("你自己不受这个限制。")) +
      phoneField(T("读链接最多给她"), unit(numIn("qq-group-readlimit", g.readLimit, 1e6, 120), T("字 / 个（0 = 不限）")),
        T("有人 @ 她时，程序替她打开链接，每个网页最多给她这么多字。大仓库要总结可以调大或填 0，读得越多越费额度。")) + saveCardBtn());
    // 4. 群聊记忆放哪、留多久、多少条
    h += cmdCard(T("群聊记忆"), T("每个群一份，整理记忆时一起整理。"),
      phoneField(T("放在哪"), '<div><p class="small mono">' + esc(g.dir || "") + "</p>" +
        '<div class="avatar-row qq-nc-row"><button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-grp-folder">' + ico("folder") + T("换文件夹") + "</button>" +
        (g.customDir ? '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-grp-folder-reset">' + ico("undo") + T("搬回默认位置") + "</button>" : "") +
        '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-grp-export">' + ico("download") + T("导出") + "</button></div></div>",
        T("换文件夹时会把所有群的记忆和记录整个搬过去（在你选的位置里建一个「AlwaysWithYou-QQ群聊记忆」）。导出是一个压缩包，放在「文档」里，隐私会打码。")) +
      phoneField(T("群聊记录留多久"), unit(numIn("qq-group-keep", g.keepMonths, 60), T("个月（0 = 一直留）")),
        T("超过的记录会删掉，整理好的记忆不删。改短后保存会马上清理。")) +
      phoneField(T("每个群的记忆上限"), unit(numIn("qq-group-maxfacts", g.maxFacts, 200), T("条（10~200）")),
        T("满了以后，整理时删掉最旧、最不重要的。上限越大越费额度。")) + saveCardBtn());
    return h;
  }
  function groupsLoad() {
    var box = document.getElementById("qq-groups");
    if (!box) return;
    (LIVE ? A.get("/api/qq/groups") : Promise.resolve(M.qqGroups)).then(groupsShow, function (e) { box.innerHTML = '<p class="small">' + esc(e.message || e) + "</p>"; });
  }
  function groupsShow(d) {
    var box = document.getElementById("qq-groups");
    if (!box || !d) return;
    if (!d.groups.length) {
      box.innerHTML = '<p class="small">' + T("还列不出群：确认 NapCat 已经登录小号，并且小号加了群。") + "</p>";
      return;
    }
    box.innerHTML = '<p class="small">' + T("勾上的群：她会存下群消息（只给这个群自己的记忆用），被 @ 或被回复时说话。") + "</p>" +
      d.groups.map(function (g) {
        var id = esc(g.id);
        return '<div class="grp' + (g.on ? " on" : "") + '"><label class="grp-head"><input type="checkbox" class="grp-on" data-id="' + id + '"' + (g.on ? " checked" : "") + "> " +
          "<b>" + esc(g.name) + '</b> <span class="small mono">' + id + "</span>" + (g.members ? ' <span class="small">' + T("{n} 人", { n: g.members }) + "</span>" : "") + "</label>" +
          (g.on ? '<div class="avatar-row qq-nc-row"><span class="small">' + T("记忆 {n} 条 · 今天回了 {k} 次", { n: g.facts, k: g.today }) +
            (g.size ? " · " + T("占 {mb} MB", { mb: (g.size / 1048576).toFixed(g.size < 1048576 ? 2 : 1) }) : "") + "</span>" +
            (g.fully || g.closed || g.silentUntil ? '<span class="small" style="color:var(--warm)">' +
              (g.fully ? T("你用 /fully close 完全关闭了（不读也不回）") : g.closed ? T("你用 /close 关掉了") : T("安静到 {t}", { t: esc(g.silentUntil) })) + "</span>" +
              '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-grp-open" data-id="' + id + '">' + ico("undo") + T("让她回来") + "</button>" : "") +
            '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-grp-mem" data-id="' + id + '">' + ico("book") + T("看记忆") + "</button>" +
            '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-grp-org" data-id="' + id + '">' + ico("spark") + T("现在整理") + "</button>" +
            '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-grp-clear" data-id="' + id + '">' + ico("close") + T("清空这个群的记忆") + "</button></div>" +
            '<div class="grp-mem" id="grp-mem-' + id + '"></div>' : "") + "</div>";
      }).join("");
    Sketch.init(box);
  }
  function groupMemShow(gid, d) {
    var el = document.getElementById("grp-mem-" + gid);
    if (!el) return;
    el.innerHTML = d.facts.length ? '<ul class="qq-todos">' + d.facts.map(function (f) {
      return '<li><span class="small">' + esc(f.kind || "") + "</span> " + esc(f.text) + "</li>";
    }).join("") + "</ul>" + (d.organizedTo ? '<p class="small">' + T("整理到 {t}", { t: esc(String(d.organizedTo).replace("T", " ").slice(0, 16)) }) + "</p>" : "")
      : '<p class="small">' + T("还没有记忆：群里有消息以后，下次整理记忆时会整理，也可以点「现在整理」。") + "</p>";
    // 人设微调（决定 0022）：她在这个群里养成的说话习惯，主人能看、能改、能清空
    var when = d.styleUpdated ? String(d.styleUpdated).replace("T", " ").slice(0, 16) : "";
    el.innerHTML += '<div class="grp-style"><p class="small"><b>' + T("她在这个群里的说话习惯（人设微调）") + "</b>" +
      (when ? " · " + (d.styleBy === "owner" ? T("你 {t} 改的", { t: esc(when) }) : T("她 {t} 整理时写的", { t: esc(when) })) : "") + "</p>" +
      '<span class="input-wrap" data-sketch data-sketch-tone="soft"><textarea class="textarea" id="grp-style-' + esc(gid) + '" rows="4" maxlength="' + (d.styleMax || 500) +
      '" placeholder="' + esc(T("还没有：整理群记忆时她会自己写；也可以你先写几句。")) + '">' + esc(d.style || "") + "</textarea></span>" +
      '<div class="avatar-row qq-nc-row"><button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-grp-style-save" data-id="' + esc(gid) + '">' + ico("check") + T("保存说话习惯") + "</button>" +
      '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-grp-style-clear" data-id="' + esc(gid) + '">' + ico("undo") + T("清空，重新养") + "</button></div></div>";
    Sketch.init(el);
  }
  function groupAct(act, b) {
    var gid = b.getAttribute("data-id");
    if (act === "qq-group-save") {
      var el = function (id) { return document.getElementById(id); }, num = function (id) { var n = parseInt(el(id).value, 10); return isNaN(n) ? 0 : n; };
      A.post("/api/qq", { groupPersona: el("qq-group-persona").value, groupBrain: el("qq-group-brain").value,
        groupDailyLimit: num("qq-group-limit"), groupCooldown: num("qq-group-cool"), groupReadLimit: num("qq-group-readlimit"),
        groupKeepMonths: num("qq-group-keep"), groupMaxFacts: num("qq-group-maxfacts") }).then(function (st) {
        qqShow(st); groupsLoad(); toast(T("已保存"));
        document.querySelectorAll(".card-save.dirty").forEach(function (x) { x.classList.remove("dirty"); });
      }, fail);
    }
    if (act === "qq-grp-folder" || act === "qq-grp-folder-reset") {
      var go4 = act === "qq-grp-folder-reset" ? ask(T("把群聊记忆搬回默认位置？"), "<p>" + T("会把所有群的记忆和记录搬回程序的数据文件夹。") + "</p>") : Promise.resolve(true);
      go4.then(function (ok) {
        if (!ok) return;
        b.disabled = true;
        A.post("/api/qq/groups/folder", act === "qq-grp-folder-reset" ? { reset: true } : {}).then(function (r) {
          b.disabled = false;
          if (!r.cancelled) { qqShow(r); toast(T("搬好了")); }
        }, function (e) { b.disabled = false; fail(e); });
      });
    }
    if (act === "qq-grp-export") {
      b.disabled = true;
      A.post("/api/qq/groups/export").then(function (r) { b.disabled = false; toast(r.message); }, function (e) { b.disabled = false; fail(e); });
    }
    if (act === "qq-grp-open") A.post("/api/qq/groups/" + gid + "/open").then(function (d) { groupsShow(d); toast(T("她回来了")); }, fail);
    if (act === "qq-grp-mem") (LIVE ? A.get("/api/qq/groups/" + gid + "/memory") : Promise.resolve(M.qqGroupMemory)).then(function (d) { groupMemShow(gid, d); }, fail);
    if (act === "qq-grp-style-save" || act === "qq-grp-style-clear") {
      var clear = act === "qq-grp-style-clear";
      (clear ? ask(T("清空这个群的说话习惯？"), "<p>" + T("清空后，下次整理群记忆时她从头开始养。人设本身不受影响。") + "</p>") : Promise.resolve(true)).then(function (ok) {
        if (!ok) return;
        var box = document.getElementById("grp-style-" + gid), style = clear ? "" : (box ? box.value : "");
        if (!LIVE) { toast(T("已保存")); return; }
        A.post("/api/qq/groups/" + gid + "/style", { style: style }).then(function (d) { groupMemShow(gid, d); toast(clear ? T("已清空") : T("已保存")); }, fail);
      });
    }
    if (act === "qq-grp-org") {
      b.disabled = true; toast(T("正在整理这个群的记忆……"));
      A.post("/api/qq/groups/" + gid + "/organize").then(function (d) { b.disabled = false; groupMemShow(gid, d); toast(T("整理好了")); }, function (e) { b.disabled = false; fail(e); });
    }
    if (act === "qq-grp-clear") {
      ask(T("清空这个群的记忆？"), "<p>" + T("会删掉这个群的记忆和存下的群消息，删了找不回来。已经整理进你个人记忆的要点不受影响。") + "</p>").then(function (ok) {
        if (ok) A.post("/api/qq/groups/" + gid + "/clear").then(function () { groupsLoad(); toast(T("已清空")); }, fail);
      });
    }
  }
  // NapCat 管理页放进软件里（只许本机地址）；万一显示不正常，可以用浏览器打开
  loaders["qq-napcat"] = function () { return LIVE ? A.get("/api/qq/napcat/webui-url") : Promise.resolve({ url: "" }); };
  render["qq-napcat"] = function (d) {
    var right = '<div class="avatar-row"><a class="btn quiet" data-sketch data-sketch-tone="soft" href="#qq-conn">' + ico("arrow-left") + T("返回") + "</a>" +
      '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-nc-webui">' + ico("globe") + T("用浏览器打开") + "</button></div>";
    return head(T("NapCat 管理页"), "", right) + (d.url ? '<iframe class="napcat-frame" src="' + esc(d.url) + '" title="NapCat"></iframe>' :
      '<section class="card section" data-sketch><p>' + T("NapCat 管理页还没准备好：先在「连接」里启动 NapCat。") + "</p></section>");
  };
  loaders.settings = function () {
    return Promise.all([data.settings(), data.library()]).then(function (r) { r[0].library = r[1]; return r[0]; });
  };
  render.settings = function (s) {
    var h = head(T("设置"), T("改完点最下面的「保存」。"));
    function field(label, ctrl, hint, i) {
      return '<div class="field enter" style="--i:' + i + '"><label>' + label + "</label>" + ctrl + (hint ? '<p class="hint">' + hint + "</p>" : "") + "</div>";
    }
    function wrap(inner, style) { return '<span class="input-wrap" data-sketch data-sketch-tone="soft"' + (style ? ' style="' + style + '"' : "") + ">" + inner + "</span>"; }
    var sep = I.lang === "zh" ? "、" : ", ";
    h += '<section class="card" data-sketch><h2 style="margin-bottom:4px">' + T("整理记忆") + "</h2>";
    h += field("DeepSeek API Key", wrap('<input class="input" id="set-key" type="password" autocomplete="off" data-save placeholder="' + esc(s.keySaved ? T("已保存（加密）") : "sk-……") + '">'),
      T("只保存在这台电脑上，用 Windows 自带的加密功能锁住。聊天和整理都可以用它。"), 0);
    h += field(T("整理时间"), wrap('<input class="input" id="set-times" data-save value="' + esc(s.organize_times.join(sep)) + '">'), T("用顿号分开。电脑关着错过的，开机后会补一次。"), 1);
    h += field(T("我所在的地区"), tzPicker("set-tz", s.timezone),
      T("一般选「跟随电脑」。电脑时区和你实际生活的地方不一样时（比如人在英国、电脑是北京时间），可以搜城市或国家，选你所在的地方。整理时间、「今天」和记忆里的时间都按它算。"), 1);
    h += field(T("聊天内容参与整理"), sw("set-chatmem", s.chat_in_memory !== false, T("你和 AI 的聊天会和电脑活动一起整理进记忆"), true),
      T("整理时，这段时间的聊天原话（双方，太长的会截短）会交给整理记忆的 AI。你说的话最可信；AI 的话只用来记「聊过什么」，或者在你认同时才算数。"), 1);
    h += '</section><section class="card section" data-sketch><h2 style="margin-bottom:4px">' + T("隐私") + "</h2>";
    h += field(T("不记录的软件"), wrap('<textarea class="textarea" id="set-apps" data-save>' + esc(s.blocked_apps.join("\n")) + "</textarea>"), T("一行一个进程名。这些软件只会记成「隐私窗口」。"), 2);
    h += field(T("标题含这些词时不记"), wrap('<textarea class="textarea" id="set-words" data-save>' + esc(s.blocked_keywords.join("\n")) + "</textarea>"), "", 3);
    h += field(T("原始记录保留"), wrap('<input class="input" id="set-keep" data-save type="number" min="1" max="3650" value="' + esc(s.raw_retention_days) + '">', "max-width:160px"), T("天。到期自动删除，整理出来的记忆会一直保留。"), 4);
    h += '</section><section class="card section" data-sketch><h2 style="margin-bottom:4px">' + T("其他") + "</h2>";
    h += field(ico("globe") + " " + T("语言") + (I.lang === "zh" ? "" : " · 语言") + (I.lang === "en" ? "" : " · Language"), langButtons(s.language), T("切换后立刻生效，不用保存。"), 5);
    h += field(T("头像"), '<div class="avatar-row"><span class="avatar-preview" data-sketch="circle" data-sketch-tone="soft">' + avatarInner() + "</span>" +
      '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="avatar-pick">' + ico("image") + T("更换") + "</button>" +
      '<button class="btn quiet" data-act="avatar-reset">' + ico("undo") + T("恢复默认") + "</button></div>", T("显示在左上角的圆圈里。也可以直接点左上角的圆圈来换。"), 6);
    h += field(T("按意思搜索的模型"), modelBox(s),
      T("bge-m3（约 2.3GB），只在本机运行。不下载也能用，只是只能按关键词搜索。下载中途断了，再点一次会接着下。"), 7);
    h += field(T("浏览器扩展"), '<div><div class="avatar-row"><span id="ext-status" class="small"></span>' +
      '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="ext-install">' + ico("download") + T("安装浏览器扩展") + "</button></div>" +
      '<div class="small ext-note" id="ext-note"></div></div>',
      T("让它知道你在看哪个网页：只记 https 网页的网址（去掉参数）、域名、标题和搜索词，不读网页内容。支持 Edge 和 Chrome。"), 8);
    h += field(T("开机自动启动"), sw("set-auto", s.autostart, T("只在右下角托盘里"), true), "", 8);
    h += field(T("使用引导"), '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="guide-open">' + ico("arrow-right") + T("重新打开引导") + "</button>",
      T("第一次打开时那几步设置说明。"), 9);
    h += '</section><div class="save-bar section"><button class="btn primary save-btn" data-sketch data-act="save">' + ico("check") + T("保存") +
      '</button><span class="save-note" hidden>' + ico("arrow-left") + T("有修改还没保存，记得点「保存」") + "</span></div>";
    var lib = s.library || {};
    h += '<section class="card section" data-sketch><h2 style="margin-bottom:4px">' + T("记忆库") + "</h2>";
    // 路径和按钮包成一块：不然按钮那一行会被排进左边的标签列（只有 180px 宽）
    h += field(T("位置"), '<div><div class="lib-path"><code>' + esc(lib.path || "—") + "</code></div>" +
      '<div class="avatar-row"><button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="lib-open">' + ico("folder") + T("打开文件夹") + "</button>" +
      (lib.canMove === false ? "" : '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="lib-move">' + ico("arrow-right") + T("更改位置…") + "</button>") + "</div></div>",
      T("你的记忆、聊天记录和设置都在这个文件夹里。最外层有一份「{f}」，是写给 AI 看的：每个文件是什么、怎么读。", { f: esc(lib.readme || "记忆库说明.md") }), 10);
    h += field(T("导出记忆库"), '<div class="avatar-row">' +
      '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="lib-export">' + ico("download") + T("导出压缩包") + "</button></div>",
      T("压缩包里有说明、整理好的「记忆.md」、完整的记忆库和全部聊天记录（单独一个文件夹）。导出时密码、密钥、手机号、证件号这类内容会换成「[已隐藏]」。在别的电脑上解压，把文件夹拖给任意 Agent，它读了说明就能接着了解你。不含 API Key 和原始窗口记录。压缩包没有密码，请自己保管好。"), 11);
    h += field(T("记忆存档"), '<div class="avatar-row"><button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="lib-archives">' + ico("box") + T("打开记忆存档") + "</button>" +
      '<span class="small">' + T("{n} 个压缩包", { n: (lib.archives || []).length }) + "</span></div>",
      T("导入的记忆库压缩包和自动备份都放在这里。选一个点「启用」就换成那份记忆；换之前，当前的记忆会自动备份成压缩包放进来，随时能换回去。"), 12);
    h += "</section>";
    // 手机（决定 0014）：内容由 phoneBox() 画，状态单独去取（打开、配对都是立刻生效，不走「保存」）
    h += '<section class="card section" data-sketch><h2 style="margin-bottom:4px">' + T("手机") + '</h2><div id="phone-box">' +
      phoneBox(LIVE ? null : M.phone) + "</div></section>";
    h += '<section class="card section" data-sketch><h2 style="margin-bottom:4px">' + T("关于与更新") + "</h2>";
    h += field(T("当前版本"), '<div><div class="avatar-row"><span>' + esc(STATUS.version || "—") + "</span>" +
      '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="update-check" id="update-btn">' + ico("download") + T("检查更新") + "</button></div>" +
      '<div class="bar" id="update-bar" data-sketch data-sketch-tone="soft" hidden><i style="width:0"></i></div><p class="small" id="update-note"></p></div>',
      T("只在你点这个按钮时联网，去 GitHub 上的发布仓库看有没有新版本。更新时记忆和设置都会保留。"), 9);
    h += "</section>";
    return h;
  };
  function modelBox(s) {
    var btn = s.modelEnabled ? "" : '<button class="btn primary" data-sketch data-act="model-dl" id="model-btn" data-installed="' + (s.modelInstalled ? 1 : 0) + '">' + ico("download") +
      "<span>" + (s.modelInstalled ? T("启用模型") : T("下载并启用")) + "</span></button>";
    return '<div class="model-box"><div class="avatar-row"><span id="model-text">' + esc(s.model) + "</span>" + btn + "</div>" +
      '<div class="bar" id="model-bar" data-sketch data-sketch-tone="soft" hidden><i style="width:0"></i></div><p class="small" id="model-note"></p></div>';
  }
  // 「我所在的地区」：上面一个搜索框，下面是选项（名字按界面语言显示，如「英国 · 伦敦」）
  function tzPicker(id, cur) {
    function wrap(inner) { return '<span class="input-wrap" data-sketch data-sketch-tone="soft">' + inner + "</span>"; }
    return '<div class="tz-pick">' + wrap('<input class="input" id="' + id + '-q" autocomplete="off" placeholder="' + esc(T("搜索城市或国家，如 伦敦 / 英国 / London")) + '">') +
      wrap('<select class="input" id="' + id + '" data-save><option value="">' + esc(T("跟随电脑")) + "</option>" +
        (cur ? '<option value="' + esc(cur) + '" selected>' + esc(cur) + "</option>" : "") + "</select>") + "</div>";
  }
  // 语言按钮：跟随系统 + 每种语言（语言名用它自己的文字写，看不懂当前语言的人也能找到自己的）
  function langButtons(setting) {
    var opts = [{ code: "", name: T("跟随系统") }].concat(I.LANGS);
    return '<div class="lang-row">' + opts.map(function (l) {
      var on = (setting || "") === l.code;
      return '<button class="btn ' + (on ? "primary" : "quiet") + '" data-sketch' + (on ? "" : ' data-sketch-tone="soft"') +
        ' data-act="set-lang" data-id="' + l.code + '" aria-pressed="' + on + '">' + esc(l.name) + "</button>";
    }).join("") + "</div>";
  }

  /* ---------- 边栏 ---------- */
  function renderNav(cur) {
    var nav = document.getElementById("nav"), h = "";
    var inQQ = /^qq-(conn|private|group|napcat)$/.test(cur || ""), inTools = String(cur || "").indexOf("qq-tools-") === 0;
    if (inQQ) navQQOpen = true;
    if (inTools) navToolsOpen = true;
    function navGroup(act, icon, name, active, open, subs) {
      var g = '<button type="button" class="nav-group' + (active ? " on" : "") + '" data-act="' + act + '" aria-expanded="' + open + '" title="' + esc(name) + '">' +
        ico(icon) + '<span class="label">' + name + '</span><span class="caret label" aria-hidden="true">' + (open ? "▾" : "▸") + "</span></button>";
      if (open) g += '<div class="nav-sub">' + subs.map(function (q) {
        return '<a href="#' + q.id + '" title="' + esc(q.name) + '" class="' + (q.id === cur || (q.id === "qq-conn" && cur === "qq-napcat") ? "on" : "") + '">' + ico(q.icon) + '<span class="label">' + q.name + "</span></a>";
      }).join("") + "</div>";
      return g;
    }
    pages().forEach(function (p) {
      if (p.id === "settings") {   // QQ 的几项放在「设置」上面
        h += navGroup("nav-qq", "link", T("QQ 连接"), inQQ, navQQOpen, qqPages());
        h += navGroup("nav-qqtools", "box", T("QQ 工具"), inTools, navToolsOpen, qqToolPages());
        h += '<a href="#qq-commands" title="' + esc(T("QQ 指令")) + '" class="' + (cur === "qq-commands" ? "on" : "") + '">' + ico("pencil") + '<span class="label">' + T("QQ 指令") + "</span></a>";
      }
      h += '<a href="#' + p.id + '" title="' + esc(p.name) + '" class="' + (p.id === cur ? "on" : "") + '">' + ico(p.icon) + '<span class="label">' + p.name + "</span></a>";
    });
    // 「设置」下面：主题（铅笔手绘 / 液态玻璃，决定 0013）。液态玻璃暂时关闭时不显示这个入口
    if (GLASS_ENABLED) {
      var tpOpen = !!document.getElementById("theme-panel");
      h += '<span class="nav-sep" aria-hidden="true"></span><button type="button" class="nav-theme" data-act="theme-panel" aria-haspopup="dialog" aria-expanded="' + tpOpen +
        '" title="' + esc(T("主题")) + '">' + ico("palette") + '<span class="label">' + T("主题") + "</span></button>";
    }
    nav.innerHTML = h;
    var s = STATUS, on = s.collecting !== false;
    var curLang = I.LANGS.filter(function (l) { return l.code === I.lang; })[0];
    document.getElementById("side-foot").innerHTML =
      '<div class="status-line" title="' + (on ? T("正在记录") : T("已暂停记录")) + '"><span class="dot' + (on ? "" : " off") + '"></span><span class="label">' + (on ? T("正在记录") : T("已暂停记录")) + "</span></div>" +
      '<div class="small label">' + T("下次整理 {time}", { time: esc(s.nextOrganize || "—") }) + "</div>" +
      '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="pause">' + ico(on ? "pause" : "play") + '<span class="label">' + (on ? T("暂停记录") : T("继续记录")) + "</span></button>" +
      '<div class="lang-pick"><button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="lang-menu" aria-haspopup="true" aria-expanded="false" title="语言 / Language" aria-label="语言 / Language">' +
      ico("globe") + '<span class="label">' + esc(curLang.name) + "</span></button>" +
      '<div class="lang-menu card" id="lang-menu" data-sketch hidden>' + I.LANGS.map(function (l) {
        return '<button class="lang-item' + (l.code === I.lang ? " on" : "") + '" data-act="set-lang" data-id="' + l.code + '">' + esc(l.name) + "</button>";
      }).join("") + "</div></div>";
    window.Sketch && Sketch.init(document.querySelector(".side"));
  }

  var seq = 0, shownPage = null;
  function go() {
    var id = (location.hash || "#today").slice(1);
    if (!render[id]) id = "today";
    var my = ++seq;
    Promise.all([data.status(), loaders[id]()]).then(function (r) {
      if (my !== seq) return;           // 用户已经点到别的页了
      STATUS = r[0];
      dirty.root = null;
      app.innerHTML = render[id](r[1]);
      if (shownPage !== id) { app.scrollTop = 0; shownPage = id; }   // 液态玻璃主题里内容区自己滚动：换页回到顶上
      app.classList.toggle("is-chat", id === "chat");   // 聊天页铺满窗口高度，输入框贴底
      renderNav(id);
      window.Sketch && Sketch.init(app);
      var msgs = document.getElementById("msgs");
      if (msgs) {
        applyWallpaper(); msgs.scrollTop = msgs.scrollHeight;
        pending.length = 0; loadImgs(msgs); chatPoll();
        msgs.addEventListener("scroll", function () { if (msgs.scrollTop < 80) loadOlder(); }, { passive: true });
        if (LIVE) A.post("/api/chat/warmup").catch(function () {});
      }
      if (id === "settings") { trackForm(app, saveSettings); fillZones("set-tz"); }
      if (id === "settings" && LIVE) { pollModel(); extStatus(); phoneRefresh(); }
      if (/^qq-(conn|private|group|tools-private|tools-group|commands)$/.test(id)) { if (LIVE) qqShow(r[1]); else stickersLoad(); groupsLoad(); drawUsersLoad(); }   // 下载进行中时，回到设置页能接着看到进度
    }).catch(function (e) {
      app.innerHTML = head(T("出错了"), esc(e.message || e)) + '<button class="btn primary" data-sketch data-act="retry">' + ico("undo") + T("再试一次") + "</button>";
      Sketch.init(app);
    });
  }

  /* ---------- 浏览器扩展 ---------- */
  function extStatus() {
    var el = document.getElementById("ext-status");
    if (!el) return;
    A.get("/api/browser/status").then(function (st) {
      el.textContent = st.connected ? T("已连接") : st.minutesAgo != null ? T("{n} 分钟前收到过数据", { n: st.minutesAgo }) : T("还没连上（没装，或浏览器没开）");
    }).catch(function () {});
  }
  function installExt(btn) {
    ask(T("安装浏览器扩展？"),
      "<p>" + T("会把程序自带的扩展复制到你选的文件夹，然后你自己在浏览器里装上。它只记：") + "</p><ul>" +
      "<li>" + T("https 网页的网址（去掉 ? 后面的全部参数）、域名、标题，以及搜索词") + "</li>" +
      "<li>" + T("http（不加密）网页、无痕窗口一律不记；不读网页内容和输入框") + "</li>" +
      "<li>" + T("数据只发给本机这个程序") + "</li></ul>"
    ).then(function (ok) {
      if (!ok) return;
      if (!LIVE) { toast(T("（预览演示）这里会让你选文件夹并复制扩展")); return; }
      btn.disabled = true;
      A.post("/api/browser/install").then(function (r) {
        btn.disabled = false;
        if (r.cancelled) return;
        var note = document.getElementById("ext-note");
        note.innerHTML = "<p>" + T("已保存到：") + " <code>" + esc(r.path) + "</code></p><ol>" +
          "<li>" + T("Edge 地址栏输入 edge://extensions（Chrome 是 chrome://extensions）") + "</li>" +
          "<li>" + T("打开「开发人员模式」") + "</li>" +
          "<li>" + T("点「加载解压缩的扩展」，选上面这个文件夹") + "</li></ol>" +
          "<p>" + T("装好后这个文件夹不要删除，删了浏览器里的扩展就没了。") + "</p>";
      }, function (e) { btn.disabled = false; fail(e); });
    });
  }

  /* ---------- 手机（决定 0014）---------- */
  function phoneField(label, ctrl, hint) {
    return '<div class="field"><label>' + label + "</label>" + ctrl + (hint ? '<p class="hint">' + hint + "</p>" : "") + "</div>";
  }
  function phoneBox(st) {
    if (!st) return '<p class="small">' + T("正在读取…") + "</p>";
    var on = !!st.enabled, h = "";
    var state = !on ? T("已关闭") : st.error ? T("没能打开") : st.running ? T("已打开，等手机来连") : T("正在打开…");
    h += phoneField(T("接收手机数据"), '<div><div class="avatar-row"><span class="dot' + (on && st.running ? "" : on ? " warn" : " off") + '"></span><span>' + state + "</span>" +
      '<button class="btn ' + (on ? "quiet" : "primary") + '" data-sketch' + (on ? ' data-sketch-tone="soft"' : "") + ' data-act="phone-toggle">' +
      ico(on ? "pause" : "play") + (on ? T("关闭") : T("打开")) + "</button></div>" +
      (st.error ? '<p class="small" style="color:var(--warm)">' + esc(st.error) + "</p>" : "") + "</div>",
      T("手机上装好 AwyRead 并配对后，它会在你和电脑连同一个 Wi-Fi 时，把应用使用时长、步数、心率、睡眠加密传过来，和电脑活动一起整理成记忆。打开后，这台电脑会在家里的局域网上等手机来连（其他设备没有配对钥匙，传不进来）。第一次打开时 Windows 可能会问是否允许它访问网络，请选「专用网络」并允许。"));
    if (!on) return h;
    var addrs = (st.addresses || []).map(function (a) { return "<code>" + esc(a) + "</code>"; }).join(" ");
    h += phoneField(T("这台电脑的地址"), "<div>" + (addrs || '<span class="small">' + T("没查到（电脑可能没连网）") + "</span>") + "</div>",
      T("手机找不到电脑时，把这个地址填到手机 AwyRead 的「电脑地址」里。只显示真实的 Wi-Fi / 有线网卡，VPN、组网工具、虚拟机的网卡不用来配对。") + "<br>" +
      T("填了地址还是连不上：公司、学校这类 Wi-Fi 常常不让连在上面的设备互相连接，这时在家里的 Wi-Fi 下配对和传输；或者让手机连这台电脑开的「移动热点」。"));
    var pair;
    if (st.pairing) {
      pair = '<div><div class="pair-code" data-sketch>' + esc(st.pairing.code) + "</div>" +
        '<p class="small">' + T("在手机 AwyRead 的「电脑」里填这个配对码。{m} 分钟内有效，只能用一次。", { m: Math.max(1, Math.ceil(st.pairing.expiresIn / 60)) }) + "</p>" +
        '<div class="avatar-row"><button class="btn primary" data-sketch data-act="phone-copy" data-code="' + esc(st.pairing.code) + '">' + ico("check") + T("复制配对码") + "</button>" +
        '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="phone-pair-cancel">' + ico("undo") + T("不配对了") + "</button></div></div>";
    } else {
      pair = '<div class="avatar-row"><button class="btn primary" data-sketch data-act="phone-pair">' + ico("arrow-right") + T("配对新手机") + "</button></div>";
    }
    h += phoneField(T("配对"), pair, T("配对码只用来让手机和电脑互相认出对方，不会在网络上传。"));
    var devs = st.devices || [];
    h += phoneField(T("已配对的手机"), devs.length ? '<div class="phone-list">' + devs.map(function (d) {
      var seen = d.lastSeen ? T("上次收到：{t}", { t: esc(d.lastSeen.slice(5, 16).replace("T", " ")) }) : T("还没收到过数据");
      return '<div class="avatar-row"><span>' + esc(d.name || T("手机")) + '</span><span class="small">' + seen + "</span>" +
        '<button class="btn danger" data-act="phone-unpair" data-id="' + esc(d.id) + '">' + T("取消配对") + "</button></div>";
    }).join("") + "</div>" : '<span class="small">' + T("还没有") + "</span>", "");
    return h;
  }
  var phoneTimer = null;
  function phoneShow(st) {
    var box = document.getElementById("phone-box");
    if (!box) return;
    var before = box._devs, now = (st.devices || []).length;
    phoneShow.last = st;
    box.innerHTML = phoneBox(st);
    box._devs = now;
    Sketch.init(box);
    if (before != null && now > before) toast(T("新手机配对好了"));
    clearTimeout(phoneTimer);
    // 显示配对码时每 3 秒看一次：手机配对成功后自动刷新；配对码过期了也会自动消失
    if (st.pairing || (st.enabled && !st.running && !st.error)) phoneTimer = setTimeout(phoneRefresh, 3000);
  }
  function phoneRefresh() {
    if (!document.getElementById("phone-box")) return;
    A.get("/api/phone").then(phoneShow, function () {});
  }
  // 复制到剪贴板：先用浏览器的剪贴板接口，不行（桌面窗口里有时不给）就退回老办法
  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).catch(function () { return copyFallback(text); });
    }
    return copyFallback(text);
  }
  function copyFallback(text) {
    return new Promise(function (resolve, reject) {
      var ta = document.createElement("textarea");
      ta.value = text; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      document.body.removeChild(ta);
      if (ok) resolve(); else reject(new Error("copy"));
    });
  }
  function phoneAct(act, b) {
    if (act === "phone-copy" && !LIVE) { copyText(b.getAttribute("data-code") || "").then(function () { toast(T("已复制配对码")); }); return; }
    if (!LIVE) { toast(T("（预览演示）这里会打开接收、生成配对码或取消配对")); return; }
    if (act === "phone-toggle") {
      var on = !!(phoneShow.last && phoneShow.last.enabled);
      b.disabled = true;
      A.post("/api/phone/enable", { enabled: !on }).then(phoneShow, function (e) { b.disabled = false; fail(e); });
    }
    if (act === "phone-copy") copyText(b.getAttribute("data-code") || "").then(function () { toast(T("已复制配对码")); }, function () { toast(T("复制失败，请照着输入")); });
    if (act === "phone-pair") A.post("/api/phone/pair").then(phoneShow, fail);
    if (act === "phone-pair-cancel") A.del("/api/phone/pair").then(phoneShow, fail);
    if (act === "phone-unpair") {
      ask(T("取消这台手机的配对？"), "<p>" + T("取消后它传来的数据电脑不再收。已经收到的数据和整理出的记忆不受影响。以后想用，在手机上重新配对就行。") + "</p>")
        .then(function (ok) { if (ok) A.post("/api/phone/unpair", { id: b.getAttribute("data-id") }).then(phoneShow, fail); });
    }
  }

  /* ---------- QQ 私人 Bot（决定 0015）---------- */
  function qqConnBox(st) {
    if (!st) return '<p class="small">' + T("正在读取…") + "</p>";
    var on = !!st.enabled, h = "", nc = st.napcat || {}, managed = !!nc.dir;
    var ncState = { off: T("NapCat 没在运行"), starting: T("NapCat 正在启动…"), scan: T("请用小号的手机 QQ 扫下面的二维码"),
      scanned: T("已扫码，请在手机 QQ 上点确认"), exited: T("NapCat 退出了"),
      online: T("已连上（小号 {id}）", { id: esc(nc.napcatSelfId || "?") }),
      external: T("已连上（小号 {id}，NapCat 是你自己开的）", { id: esc(nc.napcatSelfId || "?") }) };
    var good = managed ? (nc.phase === "online" || nc.phase === "external") : st.receiving;
    var state = !on ? T("已关闭") : st.error ? T("没能打开") : !st.running ? T("正在打开…") :
      managed ? ncState[nc.phase] || nc.phase :
      st.receiving ? T("已连上（小号 {id}）", { id: esc(st.selfId || "?") }) : T("已打开，等 NapCat 发消息过来");
    h += phoneField(T("QQ 私人 Bot"), '<div><div class="avatar-row"><span class="dot' + (on && st.running && good ? "" : on ? " warn" : " off") + '"></span><span>' + state + "</span>" +
      '<button class="btn ' + (on ? "quiet" : "primary") + '" data-sketch' + (on ? ' data-sketch-tone="soft"' : "") + ' data-act="qq-toggle">' +
      ico(on ? "pause" : "play") + (on ? T("关闭") : T("打开")) + "</button></div>" +
      (st.error ? '<p class="small" style="color:var(--warm)">' + esc(st.error) + "</p>" : "") +
      (st.lastError ? '<p class="small" style="color:var(--warm)">' + esc(st.lastError) + "</p>" : "") + "</div>",
      T("用你自己的 QQ 小号，通过 NapCat（第三方工具）接进来，在手机 QQ 上也能和 AI 聊天。只回复「主人」的私聊，和「陪我聊聊」是同一段对话；群消息和其他人的消息直接丢掉，不存也不交给 AI。") + "<br>" +
      '<span style="color:var(--warm)">' + T("这种接入方式可能违反 QQ 用户协议，账号可能被限制甚至封号：请只用小号。") + "</span>");
    h += napcatField(st, on);
    h += phoneField(T("NapCat 的地址"), '<span class="input-wrap" data-sketch data-sketch-tone="soft"><input class="input mono" id="qq-api" value="' + esc(st.apiUrl || "") + '"></span>',
      T("NapCat「HTTP 服务器」的地址，只能是本机（127.0.0.1）。改了要点下面的「保存」。"));
    h += '<div class="avatar-row"><button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-save">' + ico("check") + T("保存") + "</button></div>";
    h += phoneField(T("访问密码"), '<div class="avatar-row">' + (st.hasToken ?
      '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-token-copy">' + ico("check") + T("复制访问密码") + "</button>" +
      '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-token-new">' + ico("undo") + T("换一个新的") + "</button>" :
      '<button class="btn primary" data-sketch data-act="qq-token-new">' + ico("check") + T("生成访问密码") + "</button>") + "</div>",
      managed ? T("NapCat 和本程序之间用它互相确认身份。由本程序管 NapCat 时会自动填进 NapCat，不用复制；换了新的会自动重启 NapCat。") :
      T("NapCat 和本程序之间用它互相确认身份，两边要填同一个。换了新的以后，NapCat 那边也要改。"));
    if (!managed) h += phoneField(T("NapCat 里怎么设置"), '<ol class="small qq-steps">' +
      "<li>" + T("在 NapCat 管理页面的「网络配置」里新建「HTTP 服务器」：主机 127.0.0.1，端口 3000，Token 填上面的访问密码。") + "</li>" +
      "<li>" + T("再新建「HTTP 客户端」：地址 {url}，Token 填同一个访问密码，消息格式选 array。", { url: "<code>http://127.0.0.1:" + esc(st.listenPort) + "/onebot</code>" }) + "</li>" +
      "<li>" + T("NapCat 的管理页面只允许本机访问，并改一个强密码（暴露到公网的话，别人能用你的小号发消息）。") + "</li>" +
      "<li>" + T("都填好后点下面的「测试」：会问 NapCat 登录的是谁，再给主人发一句「连上了」。") + "</li></ol>", "");
    h += '<div class="avatar-row"><button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-test">' + ico("send") + T("测试") + "</button></div>";
    return h;
  }
  function qqPrivateBox(st) {
    if (!st) return '<p class="small">' + T("正在读取…") + "</p>";
    var h = "", tl = st.tools || {};
    if (!st.enabled) h += '<p class="small" style="color:var(--warm)">' + T("QQ 私人 Bot 还没打开：在「连接」里打开。") + "</p>";
    h += phoneField(T("主人的 QQ 号"), '<span class="input-wrap" data-sketch data-sketch-tone="soft"><input class="input" id="qq-owner" inputmode="numeric" value="' + esc(st.owner || "") + '" placeholder="' + esc(T("你的大号")) + '"></span>',
      T("只回这个号发来的私聊。NapCat 那边登录小号，这里填你自己的大号。"));
    var brains = [["", T("跟「陪我聊聊」一样")], ["antigravity", "Google Antigravity"], ["deepseek", "DeepSeek API"]];
    h += phoneField(T("QQ 上由谁回答"), '<span class="input-wrap" data-sketch data-sketch-tone="soft"><select class="input" id="qq-brain">' +
      brains.map(function (b) { return '<option value="' + b[0] + '"' + (b[0] === (st.brain || "") ? " selected" : "") + ">" + esc(b[1]) + "</option>"; }).join("") + "</select></span>",
      T("模型在「由谁来回答」里选。Antigravity 用订阅额度，一句话要等 10~40 秒；DeepSeek 几秒就回，按用量付费。"));
    h += phoneField(T("每天最多回复"), '<div class="avatar-row"><span class="input-wrap" data-sketch data-sketch-tone="soft"><input class="input" id="qq-limit" type="number" min="0" max="10000" value="' + esc(st.dailyLimit) + '"></span>' +
      '<span class="small">' + T("今天已回 {n} 次", { n: st.repliesToday || 0 }) + "</span></div>",
      T("防止额度被刷光。用完后只回一句固定的话，第二天（按你设的地区算）自动恢复。"));
    h += '<div class="avatar-row"><button class="btn primary" data-sketch data-act="qq-save">' + ico("check") + T("保存这几项") + "</button></div>";
    h += '<h3 class="qq-h3">' + T("回复方式") + "</h3>";
    h += phoneField(T("自己决定怎么回"), sw("qqt-selfDecide", tl.selfDecide, T("让她自己决定回不回、要不要分几条发")),
      T("她觉得不用回（比如你只回了个「嗯」）就不回；想像真人一样一句一句发，就分几条发。不管回不回，这一次都已经用了一次 AI。"));
    h += '<h3 class="qq-h3">' + T("主动找你") + "</h3>";
    var pr = st.proactive || {}, timeIn = function (id, v) {
      return '<span class="input-wrap" data-sketch data-sketch-tone="soft"><input class="input" type="time" id="' + id + '" value="' + esc(v || "") + '"></span>';
    }, numIn = function (id, v, min, max) {
      return '<span class="input-wrap" data-sketch data-sketch-tone="soft" style="width:90px"><input class="input" type="number" id="' + id + '" min="' + min + '" max="' + max + '" value="' + esc(v) + '"></span>';
    };
    h += '<p class="small">' + T("程序在电脑上看「有没有到点的事」，真到点了才叫醒她写一条（不会隔一会儿就问 AI，不白花额度）。她觉得没必要也可以不发。") + "</p>";
    h += phoneField(T("跟进"), sw("qqt-followups", tl.followups, T("她记下要跟进的事，到点来找你")),
      T("比如你说明天考试，她会记下「明天下午问问考得怎么样」。记下的事在下面能看到，也能删。"));
    h += phoneField(T("早上问候"), '<div class="avatar-row qq-nc-row">' + sw("qqt-morning", tl.morning, "") + timeIn("qq-morning-at", tl.morningAt) + "</div>",
      T("到点后 3 小时内（电脑开着、程序开着）发一次；刚聊过就跳过。"));
    h += phoneField(T("晚上问候"), '<div class="avatar-row qq-nc-row">' + sw("qqt-evening", tl.evening, "") + timeIn("qq-evening-at", tl.eveningAt) + "</div>", "");
    h += phoneField(T("很久没聊"), '<div class="avatar-row qq-nc-row">' + sw("qqt-idle", tl.idle, "") + numIn("qq-idle-hours", tl.idleHours, 1, 72) +
      '<span class="small">' + T("小时没说话就来问一句") + "</span></div>", T("同一段沉默只问一次。"));
    h += phoneField(T("免打扰"), '<div class="avatar-row qq-nc-row">' + timeIn("qq-quiet-from", tl.quietFrom) + "<span>~</span>" + timeIn("qq-quiet-to", tl.quietTo) + "</div>",
      T("这段时间不主动找你（按「设置」里的地区算时间）。可以跨午夜。"));
    h += phoneField(T("每天最多主动"), '<div class="avatar-row">' + numIn("qq-pro-max", tl.proactiveMax, 0, 20) +
      '<span class="small">' + T("今天主动找了 {n} 次", { n: pr.sentToday || 0 }) + "</span></div>",
      (pr.awaiting ? '<span style="color:var(--warm)">' + T("上一条主动消息你还没回：在你回之前她不会再主动找你。") + "</span> " : "") +
      T("上一条你没回，她就不再追着发。主动消息也算进每天回复次数。"));
    h += '<div class="avatar-row"><button class="btn primary" data-sketch data-act="qq-save">' + ico("check") + T("保存时间和次数") + "</button></div>";
    if ((pr.todos || []).length) {
      h += phoneField(T("她记下的事"), '<ul class="qq-todos">' + pr.todos.map(function (x) {
        return "<li><span class=\"mono small\">" + esc(String(x.at).replace("T", " ").slice(0, 16)) + "</span> " + esc(x.text) +
          ' <button class="btn quiet" data-act="qq-todo-del" data-id="' + esc(x.id) + '">' + ico("close") + T("删掉") + "</button></li>";
      }).join("") + "</ul>", "");
    }
    h += '<p class="small section">' + T("看图、表情包、戳一戳、发图片、画图这些工具在左边「QQ 工具 → 私聊工具」里开关。") + "</p>";
    return h;
  }
  function qqToolsPrivateBox(st) {
    if (!st) return '<p class="small">' + T("正在读取…") + "</p>";
    var h = "", tl = st.tools || {}, d = st.draw || {};
    if (!st.enabled) h += '<p class="small" style="color:var(--warm)">' + T("QQ 私人 Bot 还没打开：在「连接」里打开。") + "</p>";
    h += phoneField(T("看图片"), sw("qqt-receiveImages", tl.receiveImages, T("你发的图片和表情包交给她看")),
      T("关掉的话，她只知道你发了一张图片。看图比看文字费额度。"));
    h += phoneField(T("戳一戳"), sw("qqt-poke", tl.poke, T("你戳她，她会知道；她也会戳你")), T("只认私聊里戳她；在群里戳她归「群聊工具」管。"));
    h += phoneField(T("表情包"), '<div>' + sw("qqt-stickers", tl.stickers, T("从你的表情包文件夹里挑着发")) +
      folderRow("stickers", tl.stickerDir) + '<div id="qq-stickers"></div></div>',
      T("最多认 50 张。她看图起名、分类以后，聊天时只把「分类」告诉她，挑哪张由程序在电脑上按名字找，不额外花额度。群聊工具也用这个文件夹。"));
    h += phoneField(T("发图片"), '<div>' + sw("qqt-sendImages", tl.sendImages, T("从你指定的文件夹里找图片发给你")) +
      folderRow("images", tl.imageDir) + "</div>",
      T("她只能发这个文件夹里的图片（按文件名找），文件夹外面的一律发不了。群聊工具也用这个文件夹。"));
    h += phoneField(T("画图"), sw("qqt-draw", d.enabled, T("你发画图指令，她用电脑上的 ComfyUI 画好发给你")),
      T("私聊里只有你能用。指令、尺寸、次数在「QQ 指令」里设。画的时候电脑会很忙。"));
    h += phoneField(T("跟进"), '<p class="small">' + T("在「私人 Bot → 主动找你」里开关。") + "</p>", "");
    var hp = tl.helper || {}, hl = hp.last || {};
    var hm = tl.helperModel || "", models = tl.agyModels || [];
    if (hm && !models.some(function (m) { return m.id === hm; })) models = [{ id: hm, name: hm }].concat(models);
    var modelSel = models.length ? '<span class="input-wrap" data-sketch data-sketch-tone="soft" style="max-width:260px"><select class="input" id="qq-helper-model">' +
      models.map(function (m) { return '<option value="' + esc(m.id) + '"' + (m.id === hm ? " selected" : "") + ">" + esc(m.name) + "</option>"; }).join("") + "</select></span>" :
      '<p class="small">' + esc(hm) + "</p>";
    h += phoneField(T("助手"), '<div>' + sw("qqt-fullAccess", tl.fullAccess, T("给她配一个能用电脑的助手（试验）")) +
      (tl.fullAccess && tl.helperWhy ? '<p class="small" style="color:var(--warm)">' + esc(tl.helperWhy) + "</p>" : "") +
      (hp.busy ? '<p class="small">' + T("助手正在做：{task}（{s} 秒）", { task: esc(hp.task), s: hp.seconds }) + "</p>" :
        (hl.task ? '<p class="small">' + T("上一件（{at}）：{task} · {r}", { at: esc(hl.at), task: esc(hl.task), r: hl.ok ? T("做完了") : esc(T("没做成：") + (hl.reason || "")) }) + "</p>" : "")) + "</div>",
      '<span style="color:var(--warm)">' + T("私聊里你让她画图、找文件、跑脚本时，她把事情写清楚交给助手（单独一个 Antigravity 会话，能用你装的技能）；助手做完，她来告诉你，图片直接发过来。画图时你们照样能聊。风险：助手能动你电脑上的任何文件；网页、转发的消息里藏的坏指令也可能借她的嘴交给助手。她自己的聊天和群聊还是动不了电脑。") + "</span>");
    h += phoneField(T("助手用的模型"), modelSel, T("助手单独用这个 Antigravity 模型，括号里是思考强度（Low 快、省额度）。默认 Gemini 4 Neon (Low)，画图审美好。和聊天用的模型分开。"));
    return h;
  }
  function qqToolsGroupBox(st) {
    if (!st) return '<p class="small">' + T("正在读取…") + "</p>";
    var h = "", g = st.group || {}, d = st.draw || {};
    if (!g.enabled) h += '<p class="small" style="color:var(--warm)">' + T("群聊 Bot 还没打开：在「QQ 连接 → 群聊 Bot」里打开。") + "</p>";
    h += phoneField(T("看图片"), sw("qqt-groupReceiveImages", g.receiveImages, T("叫她的那条消息里的图片交给她看")),
      T("只看 @ 她、回复她那一条里的图，别的群消息里的图不看。看图比看文字费额度。"));
    h += phoneField(T("读链接"), sw("qqt-groupReadLinks", g.readLinks, T("有人 @ 她时，程序替她打开链接")),
      T("群里的网址平时只记成 [链接]。有人 @ 她时带着链接、或引用一条带链接（分享卡片也算）的消息再 @ 她，程序才去读网页交给她；GitHub 仓库读简介、README 和文件列表。只读公网，本机和局域网地址不去。每个网页给她多少字在「群聊 Bot」里设。"));
    h += phoneField(T("表情包"), sw("qqt-groupStickers", g.stickers, T("群里也发表情包")), T("用「私聊工具」里的表情包文件夹。"));
    h += phoneField(T("戳一戳"), sw("qqt-groupPoke", g.poke, T("群里戳一戳")),
      T("她可以戳叫她的人；有人在群里戳她，也算叫她（和被 @ 一样有冷却、算次数）。"));
    h += phoneField(T("发图片"), sw("qqt-groupSendImages", g.sendImages, T("群里也从发图文件夹里找图片发")),
      '<span style="color:var(--warm)">' + T("用「私聊工具」里的同一个文件夹，发出去群里所有人都看得到，放进去的图要自己把关。") + "</span>");
    h += phoneField(T("画图"), sw("qqt-groupDraw", d.groupEnabled, T("群里能用画图指令")),
      T("只有你，和你在「QQ 指令」里给某个群授权的人能用（只能在那个群里）。别人发了就是普通消息。"));
    h += phoneField(T("跟进"), '<p class="small">' + T("群里不适用：她记下要跟进的事，只会在私聊里找你。") + "</p>", "");
    return h;
  }
  // 指令表：一行一条，左边指令、中间说明、右边（可选）开关
  function cmdRows(rows) {
    return '<div class="cmd-list">' + rows.map(function (r) {
      return '<div class="cmd-row"><span class="cmd">' + r[0] + '</span><span class="cmd-desc">' + r[1] + "</span>" +
        (r[2] ? '<span class="cmd-sw">' + r[2] + "</span>" : "") + "</div>";
    }).join("") + "</div>";
  }
  function cmdCard(title, sub, body, side) {
    return '<section class="card section cmd-card" data-sketch><div class="cmd-head"><div><h2>' + title + "</h2>" +
      (sub ? '<p class="small">' + sub + "</p>" : "") + "</div>" + (side ? '<div class="cmd-side">' + side + "</div>" : "") + "</div>" + body + "</section>";
  }
  // 画图指令表（决定 0021）：每条指令用哪个出图脚本、写法说明、画风……存在本机设置里，代码里不写任何人的技能
  var drawDraft = null;   // 正在改、还没保存的指令表（null = 没在改）
  function presetEditor(list) {
    if (!drawDraft) return '<div class="avatar-row"><button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qqp-edit">' + ico("pencil") + T("编辑指令表") + "</button></div>";
    var inp = function (id, v, ph, w) {
      return '<span class="input-wrap" data-sketch data-sketch-tone="soft"' + (w ? ' style="width:' + w + '"' : "") + '><input class="input" id="' + id + '" value="' + esc(v || "") + '" placeholder="' + esc(ph || "") + '"></span>';
    };
    var h = '<div class="preset-edit">';
    drawDraft.forEach(function (p, i) {
      h += '<div class="preset-card" data-sketch data-sketch-tone="soft"><div class="preset-grid">' +
        '<label class="small">' + T("指令名（英文）") + inp("qqp-cmd-" + i, p.cmd, "draw-night") + "</label>" +
        '<label class="small">' + T("显示名") + inp("qqp-name-" + i, p.name, T("夜景")) + "</label>" +
        '<label class="small wide">' + T("出图脚本（技能文件夹里的相对路径）") + inp("qqp-script-" + i, p.script, "some-skill/scripts/gen.py") + "</label>" +
        '<label class="small wide">' + T("写法说明（可不填）") + inp("qqp-guide-" + i, p.guide, "some-skill/SKILL.md") + "</label>" +
        '<label class="small">' + T("只取哪一节（可不填）") + inp("qqp-section-" + i, p.section, "## 1. 写提示词") + "</label>" +
        '<label class="small">' + T("画风参数（--style，可不填）") + inp("qqp-style-" + i, p.style, "") + "</label>" +
        '<label class="small">' + T("角色 LoRA（提到角色名时自动带，可不填）") + inp("qqp-lora-" + i, p.lora, "") + "</label>" +
        '<label class="small preset-check"><input type="checkbox" id="qqp-hires-' + i + '"' + (p.hires ? " checked" : "") + "> " + T("放大精修（先出一半尺寸再放大，更清楚）") + "</label>" +
        '<label class="small preset-check"><input type="checkbox" id="qqp-standalone-' + i + '"' + (p.standalone ? " checked" : "") + "> " + T("不依赖 ComfyUI（独立脚本，原话直出，支持附带或引用参考图）") + "</label>" +
        '<label class="small preset-check"><input type="checkbox" id="qqp-everyone-' + i + '"' + (p.everyone ? " checked" : "") + "> " + T("群里所有人都能用（不限白名单，仍受每人每天上限限制）") + "</label>" +
        '</div><div class="avatar-row"><button class="btn quiet" data-act="qqp-del" data-i="' + i + '">' + ico("close") + T("删掉这条") + "</button></div></div>";
    });
    h += '<div class="avatar-row"><button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qqp-add">' + ico("spark") + T("加一条") + "</button>" +
      '<button class="btn primary" data-sketch data-act="qqp-save">' + ico("check") + T("保存指令表") + "</button>" +
      '<button class="btn quiet" data-act="qqp-cancel">' + T("不改了") + "</button></div>" +
      '<p class="small cmd-note">' + T("出图脚本需要支持 --prompt-file、--mp 等约定参数（独立引擎支持 --ref-image）。路径都写技能文件夹里的相对路径；技能文件夹在下面「出图程序和规矩」里看。") + "</p></div>";
    return h;
  }
  function presetCollect() {
    return drawDraft.map(function (p, i) {
      var v = function (k) { var el = document.getElementById("qqp-" + k + "-" + i); return el ? el.value.trim() : ""; };
      var hi = document.getElementById("qqp-hires-" + i);
      var sa = document.getElementById("qqp-standalone-" + i);
      var ev = document.getElementById("qqp-everyone-" + i);
      return { cmd: v("cmd"), name: v("name"), script: v("script"), guide: v("guide"), section: v("section"), style: v("style"),
        lora: v("lora"), hires: !!(hi && hi.checked), standalone: !!(sa && sa.checked), everyone: !!(ev && ev.checked), on: p.on !== false };
    });
  }
  function presetPlain(list) {   // 去掉界面用的 files，只留存进设置的那些
    return list.map(function (p) {
      return { cmd: p.cmd, name: p.name, script: p.script, guide: p.guide, section: p.section, style: p.style, lora: p.lora,
        hires: !!p.hires, standalone: !!p.standalone, everyone: !!p.everyone, on: p.on !== false };
    });
  }
  function qqCommandsBox(st) {
    if (!st) return '<section class="card section" data-sketch><p class="small">' + T("正在读取…") + "</p></section>";
    var h = "", g = st.group || {}, d = st.draw || {}, tl = st.tools || {}, hp = tl.helper || {};
    var off = function (text) { return '<p class="small cmd-warn">' + text + "</p>"; };
    var pill = function (on, yes, no) { return '<span class="cmd-pill' + (on ? " on" : "") + '">' + (on ? yes : no) + "</span>"; };
    if (!st.owner) h += '<p class="small cmd-warn">' + T("还没填主人的 QQ 号：在「私人 Bot」里填，指令才认得你。") + "</p>";
    else h += '<p class="small cmd-owner">' + T("只认你的主号 {qq}。", { qq: '<span class="mono">' + esc(st.owner) + "</span>" }) + "</p>";

    // 1. 私聊里
    h += cmdCard(T("私聊里"), T("你发给小号的私聊。"),
      cmdRows([["/open-agent", T("打开助手：之后让她画图、改图、找文件，她会交给助手")],
               ["/close-agent", T("关掉助手：她不再交活，正在做的那件后面的操作会被拦下")]]) +
      '<p class="small cmd-note">' + T("也认中文：/打开助手 /关闭助手。和「私聊工具」里的「助手」开关是同一个，两边同步。") +
      (hp.busy ? " " + T("助手正在做：{task}", { task: esc(hp.task) }) : "") + "</p>",
      pill(tl.fullAccess, T("助手开着"), T("助手关着")));

    // 2. 群里管她
    h += cmdCard(T("群里管她"), T("在勾选的群里发，只认你。"),
      cmdRows([["/close", T("这个群先不说话（消息照样存）")], ["/open", T("让她回来，也取消安静")],
               ["/silence", T("安静 10 分钟；/silence 30 就是 30 分钟")],
               ["/fully close", T("完全关闭：群消息也不读不存，跟没勾一样")], ["/fully open", T("完全打开：又读又回")]]) +
      '<p class="small cmd-note">' + T("也认中文：/关闭 /打开 /安静 /完全关闭 /完全打开。") + "</p>",
      sw("qqt-groupCommands", g.commands, T("能用")));

    // 3. 画图
    var where = [];
    if (d.enabled) where.push(T("私聊（只有你）"));
    if (d.groupEnabled) where.push(T("勾选的群（你和授权的人）"));
    var drawBody = (where.length ? '<p class="small">' + T("现在能用的地方：{list}", { list: where.join("、") }) + "</p>" :
      off(T("私聊工具、群聊工具里的「画图」都还关着，下面的指令暂时不管用。")));
    var list = drawDraft || d.presets || [];
    drawBody += list.length ? cmdRows(list.map(function (p, i) {
      var f = p.files || {}, warn = drawDraft ? "" : (f.script === false ? T("没找到出图脚本") : f.guide === false ? T("没找到写法说明") : "");
      var tags = [];
      if (p.standalone) tags.push(T("独立引擎"));
      if (p.everyone) tags.push(T("全群可用"));
      return ["/" + esc(p.cmd || "?") + ' <span class="cmd-arg">' + T("描述") + "</span>",
        esc(p.name || "") + (tags.length ? ' <span class="cmd-pill on">' + tags.join(" · ") + "</span>" : "") + (warn ? ' <span class="cmd-bad">' + warn + "</span>" : ""),
        drawDraft ? "" : sw("qqp-on-" + i, p.on !== false, "")];
    })) : '<p class="small cmd-note">' + T("还没有画图指令。点下面「编辑指令表」加一条：选你电脑上的出图脚本和写法说明。") + "</p>";
    drawBody += '<p class="small cmd-note">' + T("全是文生图，例如：/指令名 傍晚阳台上吃冰淇淋的女孩。只用指令后面这句话，不看聊天；想结合聊天、或者图生图，在私聊里直接跟她说（要开着助手）。") + "</p>";
    drawBody += presetEditor(list);
    var mpSel = '<span class="input-wrap" data-sketch data-sketch-tone="soft" style="width:110px"><select class="input" id="qq-draw-mp">' + [1, 2, 4].map(function (n) {
      return '<option value="' + n + '"' + (n === d.mp ? " selected" : "") + ">" + n + " MP</option>";
    }).join("") + "</select></span>";
    var dailyIn = '<span class="input-wrap" data-sketch data-sketch-tone="soft" style="width:90px"><input class="input" type="number" id="qq-draw-daily" min="0" max="100" value="' + esc(d.daily) + '"></span>';
    drawBody += '<div class="cmd-set"><div><label class="small">' + T("出图尺寸") + "</label>" + mpSel + "</div>" +
      '<div><label class="small">' + T("每人每天最多（你不限）") + '</label><div class="avatar-row">' + dailyIn + '<span class="small">' + T("张") + "</span></div></div>" +
      '<button class="btn primary" data-sketch data-act="qq-draw-save">' + ico("check") + T("保存") + "</button></div>";
    var stLine = d.running ? T("正在画：/{cmd}，已经 {s} 秒", { cmd: esc(d.running.cmd), s: d.running.seconds }) :
      d.lastDone ? T("上一张：{x}", { x: esc(d.lastDone) }) : T("还没画过");
    drawBody += '<p class="small cmd-note">' + stLine + "</p>";
    if (d.lastError) drawBody += off(esc(d.lastError));
    drawBody += '<details class="stk-box cmd-more"><summary>' + T("出图程序和规矩") + "</summary>" +
      '<p class="small">' + T("一次只画一张：正在画（或你在电脑上用 ComfyUI 出图）时，新的画图指令一律不接，会回一句「正在画别的」，不排队。只发最终成图的原图，底图留在电脑上。按 QQ 号算次数，第二天重新算，没画成的不算。") + "</p>" +
      (d.skillsDir ? '<p class="small">' + T("出图 Skill：") + '<span class="mono">' + esc(d.skillsDir) + "</span></p>" :
        off(T("没找到技能文件夹（可以在下面「换文件夹」里指定）。"))) +
      (d.python ? "" : off(T("没找到 Python：出图脚本要用电脑上装的 Python 运行。"))) +
      '<div class="avatar-row qq-nc-row"><button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-draw-skills">' + ico("folder") + T("换文件夹") + "</button>" +
      (d.customSkillsDir ? '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-draw-skills-reset">' + ico("undo") + T("用默认位置") + "</button>" : "") + "</div>" +
      '<p class="small">' + T("默认用你用户文件夹里 .claude 下的 skills。电脑上要开着 ComfyUI。") + "</p></details>";
    h += cmdCard(T("画图指令"), T("指令后面写想画什么。"), drawBody, "");
    return h;
  }
  // 每个群授权谁能画图（只在那个群里有效）
  function drawUsersLoad() {
    var box = document.getElementById("qq-draw-users");
    if (!box) return;
    Promise.all([LIVE ? A.get("/api/qq/groups") : Promise.resolve(M.qqGroups), qqLoad()]).then(function (r) {
      var rows = r[0].groups.filter(function (g) { return g.on; }), users = ((r[1] || {}).draw || {}).users || {};
      if (!rows.length) { box.innerHTML = '<p class="small">' + T("还没有勾选的群：先在「群聊 Bot」里勾上群。") + "</p>"; return; }
      box.innerHTML = '<p class="small">' + T("你自己在所有勾选的群里都能用。这里填的人只能在对应的那个群里用，私聊她画不了。多个 QQ 号用逗号或空格隔开。") + "</p>" +
        rows.map(function (g) {
          var id = esc(g.id);
          return '<div class="grp on"><div class="grp-head"><b>' + esc(g.name) + '</b> <span class="small mono">' + id + "</span></div>" +
            '<div class="avatar-row qq-nc-row"><span class="input-wrap" data-sketch data-sketch-tone="soft" style="flex:1"><input class="input" id="qq-du-' + id + '" value="' + esc((users[g.id] || []).join(", ")) +
            '" placeholder="' + esc(T("QQ 号，比如 12345678, 23456789")) + '"></span>' +
            '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-draw-users" data-id="' + id + '">' + ico("check") + T("保存") + "</button></div></div>";
        }).join("");
      Sketch.init(box);
    }, function (e) { box.innerHTML = '<p class="small">' + esc(e.message || e) + "</p>"; });
  }
  function folderRow(kind, dir) {
    return '<div class="avatar-row qq-nc-row" style="margin-top:8px">' + (dir ? '<span class="small mono">' + esc(dir) + "</span>" : "") +
      '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-folder" data-id="' + kind + '">' + ico("folder") + (dir ? T("换文件夹") : T("选择文件夹")) + "</button>" +
      (dir ? '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-folder-clear" data-id="' + kind + '">' + ico("close") + T("清掉") + "</button>" : "") + "</div>";
  }
  // 表情包清单：缩略图 + 名字 + 分类（可以自己改），「让她看图整理」
  var stickerTimer = null, stickersOpen = false;   // 表情包一多就很长：默认收起，点开再看（展开状态在刷新时保留）
  function stickersLoad() {
    var box = document.getElementById("qq-stickers");
    if (!box) return;
    (LIVE ? A.get("/api/qq/stickers") : Promise.resolve(M.qqStickers)).then(function (d) { stickersShow(d); }, function () {});
  }
  function stickersShow(d) {
    var box = document.getElementById("qq-stickers");
    if (!box || !d) return;
    var pr = d.progress || {}, todo = d.entries.filter(function (e) { return !e.category; }).length, h = "";
    if (!d.entries.length) { box.innerHTML = ""; return; }
    h += '<div class="avatar-row qq-nc-row" style="margin:10px 0 6px"><span class="small">' +
      T("{n} 张，{m} 张还没整理", { n: d.entries.length, m: todo }) + (d.inFolder > d.max ? T("（文件夹里有 {k} 张，只认前 {max} 张）", { k: d.inFolder, max: d.max }) : "") + "</span>" +
      (pr.running ? '<span class="small">' + T("正在看图整理 {done}/{total}…", { done: pr.done || 0, total: pr.total || 0 }) + "</span>" :
        todo ? '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="qq-stk-organize">' + ico("spark") + T("让她看图整理") + "</button>" : "") + "</div>";
    if (pr.error) h += '<p class="small" style="color:var(--warm)">' + esc(pr.error) + "</p>";
    if (d.categories && d.categories.length) h += '<p class="small">' + T("分类：{list}", { list: esc(d.categories.join("、")) }) + "</p>";
    h += '<details class="stk-box"' + (stickersOpen ? " open" : "") + '><summary>' + T("展开看看每一张（{n} 张，可以改名字和分类）", { n: d.entries.length }) + "</summary>";
    h += '<div class="stk-grid">' + d.entries.map(function (e) {
      return '<div class="stk"><img data-stk="' + esc(e.file) + '" alt=""><input class="input stk-in" data-file="' + esc(e.file) + '" data-k="name" value="' + esc(e.name) + '" placeholder="' + esc(T("名字")) + '">' +
        '<input class="input stk-in" data-file="' + esc(e.file) + '" data-k="category" value="' + esc(e.category) + '" placeholder="' + esc(T("分类")) + '"></div>';
    }).join("") + "</div></details>";
    box.innerHTML = h;
    var det = box.querySelector(".stk-box");
    if (det) det.addEventListener("toggle", function () { stickersOpen = det.open; });
    Sketch.init(box);
    if (LIVE) Array.prototype.forEach.call(box.querySelectorAll("img[data-stk]"), function (im) {
      A.blob("/api/qq/stickers/img/" + encodeURIComponent(im.getAttribute("data-stk"))).then(function (b) { im.src = URL.createObjectURL(b); }, function () {});
    });
    clearTimeout(stickerTimer);
    if (pr.running) stickerTimer = setTimeout(stickersLoad, 2000);
  }
  function stickerEdit(input) {
    var row = input.closest(".stk"), ins = row.querySelectorAll(".stk-in");
    if (!LIVE) { toast(T("已保存")); return; }
    A.post("/api/qq/stickers/edit", { file: input.getAttribute("data-file"), name: ins[0].value.trim(), category: ins[1].value.trim() })
      .then(function () { toast(T("已保存")); }, fail);
  }
  function napcatField(st, on) {
    var nc = st.napcat || {}, btn = function (act, icon, label, primary) {
      return '<button class="btn ' + (primary ? "primary" : "quiet") + '" data-sketch' + (primary ? "" : ' data-sketch-tone="soft"') + ' data-act="' + act + '">' + ico(icon) + label + "</button>";
    };
    if (!nc.dir) {
      return phoneField("NapCat", '<div class="avatar-row">' + btn("qq-nc-pick", "folder", T("选择 NapCat 文件夹"), true) + "</div>",
        T("选了以后由本程序在后台启动和关闭 NapCat：不弹命令行，关掉本程序时它也跟着关，配置也自动填好。不选的话，就自己开 NapCat，按下面的步骤手动设置。"));
    }
    var running = ["starting", "scan", "scanned", "online"].indexOf(nc.phase) >= 0, h = '<div><p class="small mono">' + esc(nc.dir) + "</p>";
    if (!nc.found) h += '<p class="small" style="color:var(--warm)">' + T("这个文件夹里找不到 NapCat 了（被移走或删掉了？），请重新选。") + "</p>";
    if (nc.qr && on) h += '<div class="qq-qr"><img data-qr alt="' + esc(T("登录二维码")) + '"></div>';
    h += '<div class="avatar-row qq-nc-row">' +
      (!on ? "" : running ? btn("qq-nc-stop", "pause", T("停止")) + btn("qq-nc-restart", "undo", T("重启")) : nc.phase === "external" ? "" : btn("qq-nc-start", "play", T("启动"), true)) +
      (nc.webui ? '<a class="btn quiet" data-sketch data-sketch-tone="soft" href="#qq-napcat">' + ico("window") + T("NapCat 管理页") + "</a>" : "") +
      btn("qq-nc-pick", "folder", T("换文件夹")) + btn("qq-nc-clear", "close", T("不再由本程序管")) + "</div>";
    if (nc.napcatError) h += '<p class="small" style="color:var(--warm)">' + esc(nc.napcatError) + "</p>";
    if (nc.phase === "exited" && nc.logTail && nc.logTail.length) {
      h += '<p class="small">' + T("NapCat 最后说的话（退出码 {code}）：", { code: esc(nc.exitCode) }) + '</p><pre class="qq-log">' + esc(nc.logTail.join("\n")) + "</pre>";
    }
    return phoneField("NapCat", h + "</div>", on ? T("打开 QQ 私人 Bot 时自动启动 NapCat，关掉时一起关。登录过一次以后，下次一般不用再扫码。") :
      T("打开 QQ 私人 Bot 后会自动启动 NapCat。"));
  }
  function loadQr(box) {
    var im = box.querySelector("img[data-qr]");
    if (!im || !LIVE) return;
    A.blob("/api/qq/napcat/qr.png?_=" + Date.now()).then(function (b) { im.src = URL.createObjectURL(b); }, function () {});
  }
  var qqTimer = null;
  function qqShow(st) {
    var box = document.getElementById("qq-box");
    if (!box) return;
    qqShow.last = st;
    // 定时刷新时，状态没变就不重画（以前每 3 秒整块重画一次，页面会闪、滚动位置会跳）；
    // 「上次收到消息是几秒前」每次都变，不算
    var view = box.getAttribute("data-view") || "conn";
    var key = view + JSON.stringify(st, function (k, v) { return k === "lastEventAgo" ? undefined : v; });
    if (box.getAttribute("data-key") !== key) {
      var sc = document.scrollingElement || document.documentElement, y = sc.scrollTop, y2 = app.scrollTop;
      box.innerHTML = view === "private" ? qqPrivateBox(st) : view === "group" ? qqGroupBox(st) : view === "tools-private" ? qqToolsPrivateBox(st) :
        view === "tools-group" ? qqToolsGroupBox(st) : view === "commands" ? qqCommandsBox(st) : qqConnBox(st);
      box.setAttribute("data-key", key);
      Sketch.init(box);
      loadQr(box);
      stickersLoad();
      sc.scrollTop = y; app.scrollTop = y2;   // 重画后留在原来的位置
    }
    clearTimeout(qqTimer);
    var waiting = st.napcat && ["starting", "scan", "scanned"].indexOf(st.napcat.phase) >= 0;
    var drawing = (view === "commands" && st.draw && st.draw.running) || (st.tools && st.tools.helper && st.tools.helper.busy);
    if (st.enabled) qqTimer = setTimeout(qqRefresh, waiting || drawing ? 3000 : 15000);   // 等扫码、正在画图时 3 秒看一次，平时 15 秒
  }
  function qqRefresh() {
    if (!document.getElementById("qq-box")) return;
    if (drawDraft || (document.activeElement && document.activeElement.closest && document.activeElement.closest("#qq-box"))) {   // 正在填就先不刷新
      clearTimeout(qqTimer); qqTimer = setTimeout(qqRefresh, 5000); return;
    }
    A.get("/api/qq").then(qqShow, function () {});
  }
  // 画图指令表的按钮：编辑 / 加一条 / 删掉 / 保存 / 不改了（预览里也能点）
  function presetAct(act, b) {
      var lastSt = qqShow.last || (LIVE ? null : M.qq), dd = (lastSt && lastSt.draw) || {};
      if (act === "qqp-edit") drawDraft = presetPlain(dd.presets || []);
      else if (act === "qqp-cancel") drawDraft = null;
      else drawDraft = presetCollect();
      if (act === "qqp-add") drawDraft.push({ cmd: "", name: "", script: "", guide: "", section: "", style: "", lora: "", hires: false, standalone: false, everyone: false, on: true });
      if (act === "qqp-del") drawDraft.splice(parseInt(b.getAttribute("data-i"), 10), 1);
      if (act === "qqp-save") {
        var send = drawDraft;
        if (!LIVE) { drawDraft = null; toast(T("已保存")); qqShow(Object.assign({}, lastSt, { draw: Object.assign({}, dd, { presets: send }) })); return; }
        return A.post("/api/qq", { drawPresets: send }).then(function (st) { drawDraft = null; qqShow(st); toast(T("已保存")); }, fail);
      }
      var box = document.getElementById("qq-box");
      if (box && lastSt) { box.removeAttribute("data-key"); qqShow(lastSt); }
      return;
  }
  function qqAct(act, b) {
    if (!LIVE && /^qq-grp-(mem|style)/.test(act)) { groupAct(act, b); return; }   // 预览：看记忆和说话习惯用假数据
    if (!LIVE) { toast(T("（预览演示）这里会保存设置、生成访问密码或测试连接")); return; }
    if (act === "qq-toggle") {
      var on = !!(qqShow.last && qqShow.last.enabled);
      b.disabled = true;
      A.post("/api/qq/enable", { enabled: !on }).then(qqShow, function (e) { b.disabled = false; fail(e); });
    }
    if (act === "qq-save") {
      var body = {}, el = function (id) { return document.getElementById(id); };
      if (el("qq-owner")) body.owner = el("qq-owner").value.trim();
      if (el("qq-api")) body.apiUrl = el("qq-api").value.trim();
      if (el("qq-brain")) body.brain = el("qq-brain").value;
      if (el("qq-limit")) { var limit = parseInt(el("qq-limit").value, 10); body.dailyLimit = isNaN(limit) ? 0 : limit; }
      [["qq-morning-at", "morningAt"], ["qq-evening-at", "eveningAt"], ["qq-quiet-from", "quietFrom"], ["qq-quiet-to", "quietTo"]].forEach(function (x) {
        if (el(x[0])) body[x[1]] = el(x[0]).value;
      });
      [["qq-idle-hours", "idleHours"], ["qq-pro-max", "proactiveMax"]].forEach(function (x) {
        if (el(x[0])) { var n = parseInt(el(x[0]).value, 10); body[x[1]] = isNaN(n) ? 0 : n; }
      });
      A.post("/api/qq", body).then(function (st) { qqShow(st); toast(T("已保存")); }, fail);
    }
    if (act === "qq-folder" || act === "qq-folder-clear") {
      b.disabled = true;
      A.post("/api/qq/folder/" + b.getAttribute("data-id"), act === "qq-folder-clear" ? { clear: true } : {}).then(function (r) {
        b.disabled = false;
        if (!r.cancelled) qqShow(r);
      }, function (e) { b.disabled = false; fail(e); });
    }
    if (/^qq-(group-save|grp-)/.test(act)) groupAct(act, b);
    if (act === "qq-draw-save") {
      var dn = parseInt(document.getElementById("qq-draw-daily").value, 10);
      A.post("/api/qq", { drawMp: parseInt(document.getElementById("qq-draw-mp").value, 10), drawDaily: isNaN(dn) ? 0 : dn })
        .then(function (st) { qqShow(st); toast(T("已保存")); }, fail);
    }
    if (act === "qq-draw-skills" || act === "qq-draw-skills-reset") {
      b.disabled = true;
      A.post("/api/qq/draw/skills", act === "qq-draw-skills-reset" ? { reset: true } : {}).then(function (r) {
        b.disabled = false;
        if (!r.cancelled) qqShow(r);
      }, function (e) { b.disabled = false; fail(e); });
    }
    if (act === "qq-draw-users") {
      var gidU = b.getAttribute("data-id");
      A.post("/api/qq/draw/users", { gid: gidU, users: document.getElementById("qq-du-" + gidU).value }).then(function (st) {
        qqShow(st); drawUsersLoad(); toast(T("已保存"));
      }, fail);
    }
    if (act === "qq-todo-del") {
      A.post("/api/qq/todos/delete", { id: b.getAttribute("data-id") }).then(qqShow, fail);
    }
    if (act === "qq-stk-organize") {
      b.disabled = true;
      A.post("/api/qq/stickers/organize").then(stickersShow, function (e) { b.disabled = false; fail(e); });
    }
    if (act === "qq-token-copy" || act === "qq-token-new") {
      var go2 = act === "qq-token-new" && qqShow.last && qqShow.last.hasToken ?
        ask(T("换一个新的访问密码？"), "<p>" + T("换了以后，NapCat 那边两个地方都要改成新的，否则连不上。") + "</p>") : Promise.resolve(true);
      go2.then(function (ok) {
        if (!ok) return;
        A.post("/api/qq/token", { "new": act === "qq-token-new" }).then(function (r) {
          copyText(r.token).then(function () { toast(T("访问密码已复制，去 NapCat 里粘贴")); }, function () {
            choose(T("访问密码"), '<p class="mono">' + esc(r.token) + "</p><p>" + T("复制失败，请照着输入。") + "</p>",
              [{ key: "ok", label: T("好"), primary: true }]);
          });
          qqRefresh();
        }, fail);
      });
    }
    if (act === "qq-nc-pick" || act === "qq-nc-clear") {
      var go3 = act === "qq-nc-clear" ? ask(T("不再由本程序管 NapCat？"), "<p>" + T("会先关掉在后台运行的 NapCat。以后要自己开 NapCat，按设置页的步骤手动设置。") + "</p>") : Promise.resolve(true);
      go3.then(function (ok) {
        if (!ok) return;
        b.disabled = true;
        A.post("/api/qq/napcat/pick", act === "qq-nc-clear" ? { clear: true } : {}).then(function (r) {
          b.disabled = false;
          if (r.cancelled) return;
          qqShow(r);
          if (act === "qq-nc-pick" && r.enabled) A.post("/api/qq/napcat/restart").then(qqShow, fail);
        }, function (e) { b.disabled = false; fail(e); });
      });
    }
    if (act === "qq-nc-start" || act === "qq-nc-stop" || act === "qq-nc-restart" || act === "qq-nc-webui") {
      b.disabled = true;
      A.post("/api/qq/napcat/" + act.slice(6)).then(function (r) { b.disabled = false; qqShow(r); }, function (e) { b.disabled = false; fail(e); qqRefresh(); });
    }
    if (act === "qq-test") {
      b.disabled = true; toast(T("正在测试……"));
      A.post("/api/qq/test").then(function (r) {
        b.disabled = false; toast(T("连上了：小号是 {name}（{id}），已经给主人发了一句", { name: r.nickname || "?", id: r.user_id || "?" })); qqRefresh();
      }, function (e) { b.disabled = false; fail(e); });
    }
  }

  var zoneCache = null;
  // 地区名按界面语言：国家 / 地区名用浏览器自带的 Intl.DisplayNames，城市中文名见 zones-zh.js（没有的用英文）
  function zoneLabel(z) {
    var city = z.id.split("/").pop().replace(/_/g, " "), region = "";
    if (I.lang === "zh" && window.ZONE_ZH && ZONE_ZH[z.id]) city = ZONE_ZH[z.id];
    try { if (z.cc && window.Intl && Intl.DisplayNames) region = new Intl.DisplayNames([I.locale || I.lang], { type: "region" }).of(z.cc) || ""; } catch (e) {}
    var off = "UTC" + z.offset.slice(0, 3) + ":" + z.offset.slice(3);
    return (region && region !== city ? region + " · " : "") + city + (I.lang === "zh" ? "（" + off + "）" : " (" + off + ")");
  }
  function fillZones(id) {
    var sel = document.getElementById(id), q = document.getElementById(id + "-q");
    if (!sel) return;
    (zoneCache ? Promise.resolve(zoneCache) : LIVE ? A.get("/api/timezones") : Promise.resolve(M.zones || [])).then(function (list) {
      zoneCache = list;
      var cur = sel.value;
      var items = list.map(function (z) { return { id: z.id, label: zoneLabel(z) }; });
      if (cur && !items.some(function (x) { return x.id === cur; })) items.push({ id: cur, label: cur });
      items.sort(function (a, b) { return a.label.localeCompare(b.label, I.locale || I.lang); });
      function draw() {
        var k = (q ? q.value : "").trim().toLowerCase(), now = sel.value;
        var shown = items.filter(function (x) { return !k || x.id === now || x.label.toLowerCase().indexOf(k) >= 0 || x.id.toLowerCase().indexOf(k) >= 0; });
        sel.innerHTML = '<option value="">' + esc(T("跟随电脑")) + "</option>" + shown.map(function (x) {
          return '<option value="' + esc(x.id) + '"' + (x.id === now ? " selected" : "") + ">" + esc(x.label) + "</option>"; }).join("");
        sel.size = k ? Math.max(2, Math.min(8, shown.length + 1)) : 1;   // 搜索时直接展开成列表，点一下就选上
      }
      draw();
      if (q) q.addEventListener("input", draw);
    }).catch(function () {});
  }

  /* ---------- 语言 ---------- */
  // 程序里：存进设置（后台的提示、托盘、AI 整理用的语言也跟着变）；预览时：存浏览器
  function setLanguage(code) {
    leaveOk().then(function (ok) { if (ok) doSetLanguage(code); });
  }
  function doSetLanguage(code) {
    var save = LIVE ? A.post("/api/settings", { language: code }).then(function () { return data.status(); })
      : prefs.set("lang", code || null).then(function () { return { language: code || I.guess() }; });
    save.then(function (st) { return I.load(st.language); }).then(function () {
      I.apply();
      setSide(shell.classList.contains("collapsed"), false);
      go();
      if (guide.el) renderGuide();
    }).catch(fail);
  }

  /* ---------- 侧边栏收起 ---------- */
  var shell = document.querySelector(".shell");
  function setSide(collapsed, save) {
    shell.classList.toggle("collapsed", collapsed);
    var b = document.getElementById("side-toggle");
    var label = collapsed ? T("展开侧边栏") : T("收起侧边栏");
    b.setAttribute("aria-label", label); b.title = label;
    b.innerHTML = ico(collapsed ? "side-open" : "side-close");
    window.Sketch && Sketch.init(b);
    if (save) prefs.set("side", collapsed ? "collapsed" : null);
  }
  document.getElementById("side-toggle").addEventListener("click", function () { setSide(!shell.classList.contains("collapsed"), true); });

  /* ---------- 图片：缩小后存 ---------- */
  function shrink(file, square, maxSide, done) {
    if (!file || !/^image\//.test(file.type)) { toast(T("请选择一张图片")); return; }
    var reader = new FileReader();
    reader.onload = function () {
      var im = new Image();
      im.onload = function () {
        var c = document.createElement("canvas"), g = c.getContext("2d");
        if (square) {
          var side = Math.min(im.width, im.height);
          c.width = c.height = maxSide;
          g.drawImage(im, (im.width - side) / 2, (im.height - side) / 2, side, side, 0, 0, maxSide, maxSide);
        } else {
          var k = Math.min(1, maxSide / Math.max(im.width, im.height));
          c.width = Math.round(im.width * k); c.height = Math.round(im.height * k);
          g.drawImage(im, 0, 0, c.width, c.height);
        }
        done(c.toDataURL("image/jpeg", square ? 0.9 : 0.85));
      };
      im.onerror = function () { toast(T("这张图片打不开")); };
      im.src = reader.result;
    };
    reader.readAsDataURL(file);
  }

  /* ---------- 头像 ---------- */
  function avatarInner() {
    var img = prefs.get("avatar");
    return img ? '<img src="' + esc(img) + '" alt="' + esc(T("我的头像")) + '">' : ico("heart");
  }
  function applyAvatar() {
    document.getElementById("avatar-slot").innerHTML = avatarInner();
    var prev = document.querySelector(".avatar-preview");
    if (prev) { var svg = prev.querySelector(".sk-svg"); prev.innerHTML = avatarInner(); if (svg) prev.insertBefore(svg, prev.firstChild); }
    window.Sketch && Sketch.init(document.querySelector(".brand"));
  }
  document.getElementById("avatar-btn").addEventListener("click", function () { document.getElementById("avatar-file").click(); });
  document.getElementById("avatar-file").addEventListener("change", function (e) {
    shrink(e.target.files[0], true, 256, function (url) {
      prefs.set("avatar", url).then(function () { applyAvatar(); toast(T("头像换好了")); }, fail);
    });
    e.target.value = "";
  });

  /* ---------- 聊天壁纸 ---------- */
  var DEFAULT_VEIL = 55;
  function applyWallpaper() {
    var wall = document.getElementById("chat-wall"), wrap = document.getElementById("msgs-wrap");
    if (!wall) return;
    var img = prefs.get("wallpaper"), veil = +(prefs.get("veil") || DEFAULT_VEIL);
    wall.style.backgroundImage = img ? 'url("' + img + '")' : "";
    wall.style.setProperty("--veil", veil / 100);
    wrap.classList.toggle("has-wall", !!img);
    var slider = document.getElementById("wall-veil");
    if (slider) slider.value = String(veil);
  }

  /* ---------- 主题：铅笔手绘 / 液态玻璃（决定 0013） ---------- */
  // 偏好里只存「不是默认」的值：skin=glass、glassbg=wall、glassmode=light|dark、motion=full|off、glassveil=0~100
  function glassCfg() {
    var veil = parseInt(prefs.get("glassveil"), 10);
    return {
      skin: GLASS_ENABLED && prefs.get("skin") === "glass" ? "glass" : "pencil",   // 关闭时：以前选过玻璃也按铅笔显示
      bg: prefs.get("glassbg") === "wall" ? "wall" : "bubbles",
      mode: prefs.get("glassmode") === "light" || prefs.get("glassmode") === "dark" ? prefs.get("glassmode") : "auto",
      motion: prefs.get("motion") === "full" || prefs.get("motion") === "off" ? prefs.get("motion") : "calm",
      veil: (isNaN(veil) ? 50 : Math.max(0, Math.min(100, veil))) / 100,
      wall: prefs.get("wallpaper") || null
    };
  }
  function applySkin() { return window.Glass ? Glass.set(glassCfg()) : Promise.resolve(false); }

  function themePanelHtml() {
    var c = glassCfg();
    function opt(k, v, label) {
      var on = (k === "skin" ? c.skin : k === "glassbg" ? c.bg : k === "glassmode" ? c.mode : c.motion) === v;
      return '<button type="button" class="btn ' + (on ? "primary" : "quiet") + '" data-sketch' + (on ? "" : ' data-sketch-tone="soft"') +
        ' data-act="theme-set" data-k="' + k + '" data-v="' + v + '" aria-pressed="' + on + '">' + esc(label) + "</button>";
    }
    var h = "<h3>" + T("主题") + "</h3>" +
      '<div><div class="tp-lab">' + T("风格") + '</div><div class="tp-row">' + opt("skin", "pencil", T("铅笔手绘")) + opt("skin", "glass", T("液态玻璃")) + "</div></div>";
    if (c.skin !== "glass") return h + '<p class="tp-note">' + T("铅笔手绘是原来的样子。换成液态玻璃后，可以选背景、明暗和动效。") + "</p>";
    return h +
      '<div><div class="tp-lab">' + T("背景") + '</div><div class="tp-row">' + opt("glassbg", "bubbles", T("紫白气泡")) + opt("glassbg", "wall", T("我的壁纸")) +
      '<button type="button" class="btn quiet" data-sketch data-sketch-tone="soft" data-act="glass-wall-pick">' + ico("image") + T("选择图片…") + "</button></div>" +
      '<p class="tp-note">' + T("壁纸铺满整个窗口，按钮和卡片的边缘会折射它。图片只存在这台电脑上，和聊天壁纸是同一张。") + "</p></div>" +
      '<div><div class="tp-lab">' + T("明暗") + '</div><div class="tp-row">' + opt("glassmode", "auto", T("跟随系统")) + opt("glassmode", "light", T("偏亮")) + opt("glassmode", "dark", T("偏暗")) + "</div></div>" +
      '<div><div class="tp-lab">' + T("玻璃浓淡") + '</div><label class="range"><span>' + T("更透") + '</span><input type="range" id="glass-veil" min="0" max="100" step="5" value="' +
      Math.round(c.veil * 100) + '"><span>' + T("字更清楚") + "</span></label></div>" +
      '<div><div class="tp-lab">' + T("动效") + '</div><div class="tp-row">' + opt("motion", "full", T("完整")) + opt("motion", "calm", T("收敛")) + opt("motion", "off", T("关闭")) + "</div>" +
      '<p class="tp-note">' + T("长按按钮或卡片往外拉，松手会弹回来；侧边栏选中的那一块可以按住上下拖。") + "</p></div>";
  }
  function themePanel() { return document.getElementById("theme-panel"); }
  function placeThemePanel() {
    var p = themePanel(), b = document.querySelector('[data-act="theme-panel"]');
    if (!p || !b) return;
    var r = b.getBoundingClientRect(), side = document.querySelector(".side").getBoundingClientRect();
    p.style.left = Math.min(side.right + 12, window.innerWidth - p.offsetWidth - 12) + "px";
    p.style.top = Math.max(12, Math.min(r.top - 24, window.innerHeight - p.offsetHeight - 12)) + "px";
  }
  function renderThemePanel() {
    var p = themePanel();
    if (!p) return;
    p.innerHTML = themePanelHtml();
    window.Sketch && Sketch.init(p);
    placeThemePanel();
  }
  function openThemePanel(open) {
    var p = themePanel(), b = document.querySelector('[data-act="theme-panel"]');
    if (!open) { if (p) p.remove(); if (b) b.setAttribute("aria-expanded", "false"); return; }
    if (!p) {
      p = document.createElement("div");
      p.id = "theme-panel"; p.className = "card theme-panel"; p.setAttribute("role", "dialog");
      p.setAttribute("aria-label", T("主题")); p.setAttribute("data-sketch", "");
      document.body.appendChild(p);
    }
    renderThemePanel();
    if (b) b.setAttribute("aria-expanded", "true");
  }
  function setThemePref(k, v) {
    var stored = { skin: v === "glass" ? "glass" : null, glassbg: v === "wall" ? "wall" : null,
      glassmode: v === "light" || v === "dark" ? v : null, motion: v === "full" || v === "off" ? v : null }[k];
    if (k === "glassbg" && v === "wall" && !prefs.get("wallpaper")) { glassWallInput().click(); return; }   // 还没有壁纸：先选一张
    var wasGlass = glassCfg().skin === "glass";
    prefs.set(k, stored).then(applySkin).then(function () {
      var isGlass = glassCfg().skin === "glass";
      if (wasGlass !== isGlass) { go(); window.Sketch && Sketch.init(document); }   // 换风格：整页重画
      renderThemePanel();
    }).catch(fail);
  }
  function glassWallInput() {
    var inp = document.getElementById("glass-wall-file");
    if (!inp) {
      inp = document.createElement("input");
      inp.type = "file"; inp.accept = "image/*"; inp.id = "glass-wall-file"; inp.hidden = true;
      document.body.appendChild(inp);
    }
    return inp;
  }
  document.addEventListener("pointerdown", function (e) {
    var p = themePanel();
    if (p && !p.contains(e.target) && !e.target.closest('[data-act="theme-panel"]')) openThemePanel(false);
  });
  window.addEventListener("resize", placeThemePanel);

  /* ---------- 聊天 ---------- */
  var sending = false;
  function send() {
    var box = document.getElementById("say"), text = box ? box.value.trim() : "", images = readyImages();
    if ((!text && !images.length) || sending) return;
    // 还在缩小的图片：10 秒内的等一等；更久的是打不开的图，直接丢掉
    if (pending.some(function (p) { return !p.url && Date.now() - p.t < 10000; })) { toast(T("图片还在处理，稍等一下")); return; }
    var msgs = document.getElementById("msgs");
    var today = todayStr();
    var seps = msgs.querySelectorAll(".day-sep");
    if (!seps.length || seps[seps.length - 1].getAttribute("data-day") !== today) msgs.insertAdjacentHTML("beforeend", divider(today));
    msgs.insertAdjacentHTML("beforeend", msg({ role: "me", text: text, images: images }));
    box.value = ""; pending.length = 0; drawPending();
    var holder = document.createElement("div");
    holder.innerHTML = msg({ role: "ai", text: "" });
    var bubble = holder.firstChild, body = bubble.querySelector(".body"), thinking = T("正在想……");
    body.innerHTML = '<span class="small waiting">' + thinking + "</span>";
    var started = Date.now(), gotText = false;
    var timer = setInterval(function () {   // 等得久时让人知道它还在干活
      var w = body.querySelector(".waiting");
      if (!w || gotText) { clearInterval(timer); return; }
      w.textContent = T("正在想…… 已等 {n} 秒", { n: Math.round((Date.now() - started) / 1000) });
    }, 1000);
    msgs.appendChild(bubble);
    Sketch.init(msgs); msgs.scrollTop = msgs.scrollHeight;
    if (!LIVE) {
      setTimeout(function () { body.textContent = T("（这是静态预览：由程序打开时，这里会是 AI 的真实回复。）"); }, 600);
      return;
    }
    sending = true; document.getElementById("send-btn").disabled = true;
    var answer = "";
    A.chat(text, images, function (ev) {
      if (ev.type === "tool") body.insertAdjacentHTML("beforebegin", '<div class="tool">' + ico("book") + esc(ev.text) + "</div>");
      if (ev.type === "delta") { gotText = true; answer += ev.text; body.innerHTML = rich(answer); }
      if (ev.type === "error") { gotText = true; body.innerHTML = '<span style="color:var(--warm)">' + esc(ev.text) + "</span>"; }
      Sketch.init(bubble); msgs.scrollTop = msgs.scrollHeight;
    }).catch(function (e) {
      body.innerHTML = '<span style="color:var(--warm)">' + esc(e.message) + "</span>";
    }).then(function () {
      sending = false; clearInterval(timer); var b = document.getElementById("send-btn"); if (b) b.disabled = false;
      if (!answer && body.querySelector(".waiting")) body.innerHTML = '<span class="small">' + T("（没有收到回复）") + "</span>";
      var secs = Math.round((Date.now() - started) / 1000);
      if (answer && secs >= 5) body.insertAdjacentHTML("afterend", '<div class="small took">' + T("用时 {n} 秒", { n: secs }) + "</div>");
      chatPoll(0);   // 聊天期间 QQ 上可能也来了消息：马上看一眼
    });
  }

  /* ---------- 向量模型下载 ---------- */
  var modelArmed = false, modelTimer = 0;
  function startModel(btn) {
    if (!LIVE) { toast(T("预览模式不会真的下载")); return; }
    var label = btn.querySelector("span:last-child");
    if (!modelArmed && btn.getAttribute("data-installed") !== "1") {   // 第一次点：先提醒大小，防止误点
      modelArmed = true;
      label.textContent = T("确定下载约 2.3GB？再点一次");
      setTimeout(function () { modelArmed = false; var b = document.getElementById("model-btn"); if (b) b.querySelector("span:last-child").textContent = T("下载并启用"); }, 6000);
      return;
    }
    modelArmed = false; btn.disabled = true;
    A.post("/api/model/download").then(pollModel, fail);
  }
  function pollModel() {
    clearTimeout(modelTimer);
    A.get("/api/model").then(function (m) {
      var bar = document.getElementById("model-bar"), note = document.getElementById("model-note"),
        text = document.getElementById("model-text"), j = m.job;
      if (!bar) return;                       // 已经离开设置页，停止查询
      text.textContent = m.text;
      if (j.state === "downloading" || j.state === "indexing") {
        bar.hidden = false; Sketch.init(bar.parentNode);
        var pct = j.total ? Math.min(100, j.done / j.total * 100) : 0;
        bar.querySelector("i").style.width = "calc(" + pct.toFixed(1) + "% - 6px)";
        note.textContent = j.state === "downloading"
          ? T("正在下载 {file}：{done} / {total} MB", { file: j.file || "", done: (j.done / 1048576).toFixed(0), total: (j.total / 1048576).toFixed(0) })
          : T("下载完成、校验通过，正在给已有的记忆建索引：{done} / {total}", { done: j.done, total: j.total });
        modelTimer = setTimeout(pollModel, 1000);
      } else if (j.state === "done") {
        bar.hidden = true; note.textContent = j.message || T("完成"); toast(T("模型已启用"));
        var b = document.getElementById("model-btn"); if (b) b.remove();
      } else if (j.state === "error") {
        bar.hidden = true; note.textContent = T("没成功：{msg}（再点一次会接着下）", { msg: j.message });
        var b2 = document.getElementById("model-btn"); if (b2) b2.disabled = false;
      }
    }).catch(function () { modelTimer = setTimeout(pollModel, 2000); });
  }

  /* ---------- 检查更新 ---------- */
  function checkUpdate(btn) {
    var note = document.getElementById("update-note");
    if (!LIVE) { toast(T("预览模式不会联网检查")); return; }
    btn.disabled = true; note.textContent = T("正在检查……");
    A.get("/api/update/check").then(function (u) {
      btn.disabled = false;
      if (!u.latest || !u.newer) { note.textContent = T("已经是最新版本（{v}）", { v: u.current }); return; }
      note.textContent = T("发现新版本 {v}", { v: u.latest });
      var notes = esc(u.notes || T("（没有写更新说明）")).replace(/\r?\n/g, "<br>");
      var size = u.size ? T("大小约 {n} MB", { n: Math.round(u.size / 1048576) }) : "";
      var body = "<p>" + T("当前 {cur} → 新版本 {v}", { cur: esc(u.current), v: esc(u.latest) }) +
        (u.prerelease ? ' <span class="chip" data-sketch data-sketch-tone="soft">' + T("测试版") + "</span>" : "") +
        (u.published ? ' <span class="small">' + esc(u.published) + "</span>" : "") + "</p>" +
        '<div class="update-notes">' + notes + "</div>" +
        (u.canInstall
          ? "<p>" + T("现在更新吗？程序会先下载并核对校验码，然后自动关闭、安装、再重新打开；记忆和设置都会保留。") + (size ? "（" + size + "）" : "") + "</p>"
          : "<p>" + T("这个版本没有可校验的安装包，为了安全不自动安装。点「是」打开发布页面，手动下载。") + "</p>");
      return ask(T("发现新版本 {v}", { v: u.latest }), body).then(function (ok) {
        if (!ok) return;
        if (!u.canInstall) { if (u.page) window.open(u.page, "_blank"); return; }
        btn.disabled = true;
        return A.post("/api/update/install").then(function () { pollUpdate(); });
      });
    }).catch(function (e) { btn.disabled = false; note.textContent = e.message || T("出错了"); });
  }
  function pollUpdate() {
    A.get("/api/update/status").then(function (j) {
      var bar = document.getElementById("update-bar"), note = document.getElementById("update-note"), btn = document.getElementById("update-btn");
      if (!bar) return;
      if (j.state === "downloading") {
        bar.hidden = false; Sketch.init(bar.parentNode);
        var pct = j.total ? Math.min(100, j.done / j.total * 100) : 0;
        bar.querySelector("i").style.width = "calc(" + pct.toFixed(1) + "% - 6px)";
        note.textContent = T("正在下载新版本：{done} / {total} MB", { done: (j.done / 1048576).toFixed(0), total: (j.total / 1048576).toFixed(0) });
        setTimeout(pollUpdate, 800);
      } else if (j.state === "installing") {
        bar.hidden = true; note.textContent = T("校验通过，正在安装。程序马上会自动关闭，装好后会重新打开。");
      } else if (j.state === "error") {
        bar.hidden = true; note.textContent = T("没成功：{msg}", { msg: j.message }); if (btn) btn.disabled = false;
      }
    }).catch(function () { /* 程序已经关掉去安装了 */ });
  }

  /* ---------- 交互 ---------- */
  function saveSettings() {
    var times = document.getElementById("set-times").value.split(/[、,，\s]+/).filter(Boolean);
    var body = {
      organize_times: times,
      blocked_apps: document.getElementById("set-apps").value.split("\n").map(function (x) { return x.trim(); }).filter(Boolean),
      blocked_keywords: document.getElementById("set-words").value.split("\n").map(function (x) { return x.trim(); }).filter(Boolean),
      raw_retention_days: Math.min(3650, Math.max(1, parseInt(document.getElementById("set-keep").value, 10) || 30)),
      autostart: document.getElementById("set-auto").checked,
      timezone: document.getElementById("set-tz").value,
      chat_in_memory: document.getElementById("set-chatmem").checked
    };
    var key = document.getElementById("set-key").value.trim();
    if (key) body.deepseek_api_key = key;
    if (!LIVE) { toast(T("已保存（预览模式不会真的保存）")); trackForm(app, saveSettings); return Promise.resolve(); }
    return A.post("/api/settings", body).then(function () { toast(T("已保存")); dirty.root = null; go(); });
  }

  function closeLangMenu() {
    var m = document.getElementById("lang-menu"), b = document.querySelector('[data-act="lang-menu"]');
    if (m && !m.hidden) { m.hidden = true; if (b) b.setAttribute("aria-expanded", "false"); }
  }

  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-act]");
    if (!b || b.getAttribute("data-act") !== "lang-menu") closeLangMenu();
    if (!b) return;
    var act = b.getAttribute("data-act"), id = b.getAttribute("data-id");
    if (act === "retry") go();
    if (act === "tl-order") toggleTimelineOrder();
    if (act === "theme-panel") openThemePanel(!themePanel());
    if (act === "theme-set") setThemePref(b.getAttribute("data-k"), b.getAttribute("data-v"));
    if (act === "glass-wall-pick") glassWallInput().click();
    if (act === "organize") {
      if (!LIVE) { toast(T("开始整理……（预览演示）")); return; }
      A.post("/api/organize").then(function (r) { toast(r.message + " " + T("完成后托盘会提醒你")); }, fail);
    }
    if (act === "undo") {
      if (!LIVE) { toast(T("已撤销（预览演示）")); return; }
      A.post("/api/log/" + id + "/undo").then(function (r) { toast(r.message); go(); }, fail);
    }
    if (act === "save") saveSettings().catch(fail);
    if (act === "g-save") guideSave().catch(fail);
    if (act === "g-qq") { closeGuide(true); location.hash = "#qq-conn"; return; }
    if (act === "guide-open") openGuide(0);
    if (act === "g-phone-on") {
      if (!LIVE) { toast(T("（预览演示）这里会打开接收手机数据")); return; }
      A.post("/api/phone/enable", { enabled: true }).then(function () {
        toast(T("已打开。之后在「设置 → 手机」里点「配对新手机」，把配对码填到手机上"));
      }, fail);
    }
    if (act === "g-next" || act === "g-prev" || act === "g-skip") {
      leaveOk().then(function (ok) {
        if (!ok) return;
        if (act === "g-skip" || (act === "g-next" && guide.step === GUIDE_STEPS - 1)) return closeGuide(true);
        guide.step += act === "g-next" ? 1 : -1;
        renderGuide();
      });
    }
    if (act === "lib-open") { if (LIVE) A.post("/api/library/open").catch(fail); else toast(T("（预览演示）这里会打开记忆库文件夹")); }
    if (act === "lib-move") moveLibrary();
    if (act === "lib-archives") openArchives();
    if (act === "lib-export") {
      ask(T("导出记忆库？"), "<p>" + T("压缩包会连同你和 AI 的全部聊天记录一起导出。") + "</p><ul>" +
        "<li>" + T("密码、密钥、手机号、证件号、银行卡这类内容会换成「[已隐藏]」，但规则不是万能的，别的隐私（比如聊到的人名、地址）会原样保留。") + "</li>" +
        "<li>" + T("压缩包没有密码，拿到它的人能看到关于你的全部记忆。请自己保管好，不要随便发给别人。") + "</li></ul>"
      ).then(function (ok) {
        if (!ok) return;
        if (!LIVE) { toast(T("（预览演示）这里会导出压缩包并打开所在文件夹")); return; }
        b.disabled = true;
        A.post("/api/library/export", {})
          .then(function (r) { b.disabled = false; toast(r.message); }, function (e) { b.disabled = false; fail(e); });
      });
    }
    if (act === "model-dl") startModel(b);
    if (act === "pause") {
      var on = STATUS.collecting !== false;
      if (!LIVE) { STATUS.collecting = !on; renderNav((location.hash || "#today").slice(1)); toast(on ? T("已暂停记录") : T("继续记录")); return; }
      A.post("/api/settings", { collect_enabled: !on }).then(function () { toast(on ? T("已暂停记录") : T("继续记录")); go(); }, fail);
    }
    if (act === "models-refresh") {
      if (!LIVE) { toast(T("预览模式不会真的去拿模型列表")); return; }
      b.disabled = true; toast(T("正在获取模型列表……"));
      A.post("/api/brains/" + id + "/models").then(function (r) {
        toast(T("拿到 {n} 个模型", { n: r.models.length })); go();
      }, function (e) { b.disabled = false; fail(e); });
    }
    if (act === "use-chat" || act === "use-org") {
      var body = act === "use-chat" ? { chat_brain: id } : { organize_brain: id };
      if (!LIVE) { if (act === "use-chat") STATUS.chatBrain = id; else STATUS.organizeBrain = id; go(); return; }
      A.post("/api/settings", body).then(function () { toast(act === "use-chat" ? T("以后聊天由它来回答") : T("以后整理记忆由它来做")); go(); }, fail);
    }
    if (act === "install") startInstall(id);
    if (act === "update-check") checkUpdate(b);
    if (act === "ext-install") installExt(b);
    if (act && act.indexOf("phone-") === 0) phoneAct(act, b);
    if (act && act.indexOf("qq-") === 0) qqAct(act, b);
    if (act && act.indexOf("qqp-") === 0) presetAct(act, b);
    if (act === "nav-qq") { navQQOpen = !navQQOpen; renderNav(shownPage); }
    if (act === "nav-qqtools") { navToolsOpen = !navToolsOpen; renderNav(shownPage); }
    if (act === "filter") {
      if (b.getAttribute("data-group") === "cat") memState.cat = id || ""; else logState.act = id || "";
      go();
    }
    if (act === "export") {
      if (!LIVE) { toast(T("（预览演示）这里会导出 TXT 并打开所在文件夹")); return; }
      b.disabled = true;
      A.post("/api/export/" + id).then(function (r) { b.disabled = false; toast(r.message); }, function (e) { b.disabled = false; fail(e); });
    }
    if (act === "lang-menu") {
      var menu = document.getElementById("lang-menu"), open = menu.hidden;
      menu.hidden = !open; b.setAttribute("aria-expanded", String(open));
      if (open) { Sketch.init(menu); var first = menu.querySelector(".lang-item"); if (first) first.focus(); }
    }
    if (act === "set-lang") setLanguage(id || "");
    if (act === "avatar-pick") document.getElementById("avatar-file").click();
    if (act === "avatar-reset") prefs.set("avatar", null).then(function () { applyAvatar(); toast(T("已恢复默认")); }, fail);
    if (act === "wall-panel") {
      var panel = document.getElementById("wall-panel"), opened = panel.hasAttribute("hidden");
      if (opened) { panel.removeAttribute("hidden"); Sketch.init(panel); } else panel.setAttribute("hidden", "");
      b.setAttribute("aria-expanded", String(opened));
    }
    if (act === "wall-reset") Promise.all([prefs.set("wallpaper", null), prefs.set("veil", null)]).then(function () { applyWallpaper(); applySkin(); toast(T("已恢复默认")); }, fail);
    if (act === "send") send();
    if (act === "attach") {
      if (chatPage.images === false) { toast(T("{name} 看不了图片。换一个能看图的大脑再发吧", { name: chatPage.brainName })); return; }
      document.getElementById("attach-file").click();
    }
    if (act === "attach-del") { pending.splice(+id, 1); drawPending(); }
    if (act === "img-view") { var im = b.querySelector("img"); if (im && im.src) viewImg(im.src); }
    if (act === "md-copy") {
      var pre = b.closest(".md-code").querySelector("pre");
      copyText(pre ? pre.textContent : "").then(function () { toast(T("已复制")); }, function () { toast(T("复制失败")); });
    }
  });
  // 聊天输入框：粘贴图片；整个聊天区：拖进图片
  document.addEventListener("paste", function (e) {
    if (e.target.id !== "say" || !e.clipboardData) return;
    var files = Array.prototype.map.call(e.clipboardData.items || [], function (it) { return it.kind === "file" ? it.getAsFile() : null; })
      .filter(function (f) { return f && /^image\//.test(f.type); });
    if (files.length) { e.preventDefault(); addImages(files); }
  });
  // 拖到别处的文件一律不处理：不拦的话，窗口会直接打开那个文件，整个程序界面就没了
  document.addEventListener("dragover", function (e) { e.preventDefault(); });
  document.addEventListener("drop", function (e) {
    e.preventDefault();
    if (e.target.closest && e.target.closest(".chat") && e.dataTransfer) addImages(e.dataTransfer.files);
  });
  document.addEventListener("change", function (e) {
    if (e.target.id === "attach-file") { addImages(e.target.files); e.target.value = ""; }
    if (e.target.id === "wall-file") {
      shrink(e.target.files[0], false, 2560, function (url) {
        prefs.set("wallpaper", url).then(function () { applyWallpaper(); applySkin(); toast(T("壁纸换好了")); }, fail);
      });
      e.target.value = "";
    }
    if (e.target.id === "glass-wall-file") {   // 液态玻璃主题：选壁纸后铺满整个窗口
      shrink(e.target.files[0], false, 2560, function (url) {
        prefs.set("wallpaper", url).then(function () { return prefs.set("glassbg", "wall"); }).then(applySkin).then(function () {
          applyWallpaper(); renderThemePanel(); toast(T("壁纸换好了"));
        }).catch(fail);
      });
      e.target.value = "";
    }
    if (e.target.id === "hist") { memState.hist = e.target.checked; go(); }
    if (e.target.id && e.target.id.indexOf("qqt-") === 0) {   // QQ 私人 Bot 的回复方式和小工具：立刻生效
      var ch = {};
      ch[e.target.id.slice(4)] = e.target.checked;
      if (!LIVE) { toast(T("已保存")); return; }
      A.post("/api/qq", ch).then(function (st) { qqShow(st); toast(T("已保存")); }, fail);
    }
    if (e.target.id === "qq-helper-model") {   // 助手用的模型
      if (!LIVE) { toast(T("已保存")); return; }
      A.post("/api/qq", { helperModel: e.target.value }).then(function (st) { qqShow(st); toast(T("已保存")); }, fail);
    }
    if (e.target.id && e.target.id.indexOf("qqp-on-") === 0) {   // 画图指令各自的开关：一点就存
      var pl = presetPlain(((qqShow.last && qqShow.last.draw) || {}).presets || []), k = parseInt(e.target.id.slice(7), 10);
      if (pl[k]) pl[k].on = e.target.checked;
      if (!LIVE) { toast(T("已保存")); return; }
      A.post("/api/qq", { drawPresets: pl }).then(function (st) { qqShow(st); toast(T("已保存")); }, fail);
    }
    if (e.target.classList && e.target.classList.contains("stk-in")) stickerEdit(e.target);
    if (e.target.classList && e.target.classList.contains("grp-on")) {   // 勾选 / 取消一个群
      if (!LIVE) { toast(T("已保存")); return; }
      A.post("/api/qq/groups/toggle", { id: e.target.getAttribute("data-id"), on: e.target.checked }).then(groupsShow, fail);
    }
    if (e.target.classList && e.target.classList.contains("model-select")) {
      if (!LIVE) { toast(T("已切换模型")); return; }
      var change = {};
      change[e.target.getAttribute("data-id") === "deepseek" ? "deepseek_model" : "antigravity_model"] = e.target.value;
      A.post("/api/settings", change).then(function () { toast(T("已切换模型")); go(); }, fail);
    }
  });
  document.addEventListener("change", updateDirty);
  document.addEventListener("click", function (e) {
    var a = e.target.closest('a[href^="#"]');
    if (!a || !isDirty()) return;
    e.preventDefault(); e.stopPropagation();
    leaveOk().then(function (ok) { if (ok) { dirty.root = null; location.hash = a.getAttribute("href"); } });
  }, true);
  var veilTimer = 0, glassVeilTimer = {};
  document.addEventListener("input", function (e) {
    updateDirty();
    var cardEl = e.target.closest && !/^qqt-/.test(e.target.id || "") ? e.target.closest(".cmd-card") : null;   // 卡片里改了没存：那张卡的保存按钮亮起来
    var cardBtn = cardEl && cardEl.querySelector(".card-save");
    if (cardBtn) cardBtn.classList.add("dirty");
    if (e.target.id === "wall-veil") {
      prefs.cache.veil = e.target.value; applyWallpaper();
      clearTimeout(veilTimer); veilTimer = setTimeout(function () { prefs.set("veil", e.target.value); }, 400);
    }
    if (e.target.id === "glass-veil") {   // 玻璃浓淡：拖动时先看效果，停下来再存
      var gv = e.target.value;
      prefs.cache.glassveil = gv;
      clearTimeout(glassVeilTimer.apply); glassVeilTimer.apply = setTimeout(applySkin, 90);
      clearTimeout(glassVeilTimer.save); glassVeilTimer.save = setTimeout(function () { prefs.set("glassveil", gv).catch(fail); }, 500);
    }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { closeLangMenu(); openThemePanel(false); var iv = document.querySelector(".img-view"); if (iv) iv.remove(); }
    if (e.target.id === "say" && e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
    if (e.target.id === "mem-q" && e.key === "Enter") { memState.q = e.target.value.trim(); go(); }
  });

  /* ---------- 第一次打开：先确认风险，再看引导（决定 0012） ---------- */
  function termsItems() {
    return [
      T("它会一直记录你在电脑上做什么：窗口标题和软件名，离开、锁屏和电脑睡眠的时间，正在播放的歌和视频，最近打开的文件名；装了浏览器扩展的话，还有看过的网页和搜索词。隐私过滤（密码、银行等关键词和「不记录的软件」）会尽量拦住敏感内容，但做不到 100%。"),
      T("如果你在「设置 → 手机」里打开接收并配对了手机端 AwyRead，还会收到手机上的数据：每个 App 用了多久、亮屏时间，以及步数、心率、睡眠这类健康数据。打开期间，这台电脑会在你所在的局域网（同一个 Wi-Fi）上等手机来连；没有配对钥匙的设备传不进来。这项默认关着。"),
      T("整理记忆和聊天时，这些内容会发给你选的 AI 服务（比如 DeepSeek、Google Antigravity），由它们按各自的隐私政策处理。"),
      T("聊天时 AI 可能会上网搜索，搜索词里可能带着你问的问题。"),
      T("所有数据只存在你自己的电脑上，没有云端备份：请自己保管、自己备份。用这台电脑的其他人也可能看到这些数据。"),
      T("因使用本软件造成的任何直接或间接损失（包括但不限于隐私泄露、数据丢失），与项目作者本人无关，作者不承担责任。")
    ];
  }
  function showTerms() {
    var mask = document.createElement("div");
    mask.className = "first-mask";
    mask.innerHTML = '<div class="card first-card terms" role="dialog" aria-modal="true" aria-labelledby="terms-t" data-sketch>' +
      '<h2 id="terms-t">' + T("使用前，请先了解这些风险") + "</h2>" +
      '<p class="muted">' + T("在你点「我了解风险并接受使用」之前，它不会记录任何东西。") + '</p><ol class="terms-list">' +
      termsItems().map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ol>" +
      '<div class="ask-btns"><button class="btn quiet" data-sketch data-sketch-tone="soft" data-ans="quit">' + ico("close") + T("退出软件") + "</button>" +
      '<button class="btn primary" data-sketch data-ans="ok">' + ico("check") + T("我了解风险并接受使用") + "</button></div></div>";
    document.body.appendChild(mask);
    window.Sketch && Sketch.init(mask);
    mask.addEventListener("click", function (e) {
      var a = e.target.closest("[data-ans]");
      if (!a) return;
      if (a.getAttribute("data-ans") === "quit") {
        if (!LIVE) { toast(T("（预览演示）这里会退出软件")); return; }
        mask.querySelector(".terms").innerHTML = "<h2>" + T("正在退出……") + '</h2><p class="muted">' + T("下次打开时还会先看到这一页。") + "</p>";
        A.post("/api/quit").catch(function () {});
        return;
      }
      (LIVE ? A.post("/api/terms/accept") : Promise.resolve()).then(function () {
        mask.remove();
        return data.status().then(function (st) { STATUS = st; if (st.onboarded === false || !LIVE) openGuide(0); });
      }).catch(fail);
    });
  }

  var guide = { step: 0, el: null, s: null, brains: [], lib: null };
  var GUIDE_STEPS = 6;   // 5 步必看 + 最后一页「还可以加」（2026-12-06 重做：加上 QQ，可选的都挪到最后）
  function openGuide(step) {
    leaveOk().then(function (ok) {
      if (!ok) return;
      dirty.root = null;
      if ((location.hash || "#today") !== "#today") location.hash = "#today";   // 底下换成「今天」，免得和引导里的控件重名
      return Promise.all([data.settings(), data.brains(), data.library()]).then(function (r) {
        guide.s = r[0]; guide.brains = r[1]; guide.lib = r[2]; guide.step = step || 0;
        if (!guide.el) { guide.el = document.createElement("div"); guide.el.className = "first-mask"; document.body.appendChild(guide.el); }
        renderGuide();
      });
    }).catch(fail);
  }
  function closeGuide(done) {
    if (guide.el) { guide.el.remove(); guide.el = null; }
    dirty.root = null;
    if (done && LIVE) A.post("/api/onboarded", { done: true }).catch(function () {});
    go();
  }
  // 有要填的步骤最下面都有这一行：箭头指着「保存设置」，提醒一定要点
  function gSaveRow() {
    return '<div class="g-save-row"><span class="g-arrow">' + T("填完一定要点「保存设置」，不然不会生效") + ico("arrow-right") + "</span>" +
      '<button class="btn primary save-btn" data-sketch data-act="g-save">' + ico("check") + T("保存设置") + "</button></div>";
  }
  function guideBody(i) {
    var s = guide.s;
    function wrap(inner) { return '<span class="input-wrap" data-sketch data-sketch-tone="soft">' + inner + "</span>"; }
    function list(items) { return "<ul>" + items.map(function (x) { return "<li>" + x + "</li>"; }).join("") + "</ul>"; }
    if (i === 0) return { t: T("欢迎！"), b: "<p>" + T("我会一直陪着你：记下你在电脑上做了什么，定时整理成记忆，聊天时像老朋友一样懂你。也能接进手机和 QQ。") + "</p><p>" +
      T("接下来几步把它设置好，大概两三分钟。不想看的话，点左下角「跳过所有」；以后在「设置」里还能重新打开。") + "</p>" +
      '<h3 class="g-h">' + ico("globe") + T("先选语言") + " · Language</h3>" + langButtons(s.language) +
      '<p class="small">' + T("切换后立刻生效，不用保存。") + "</p>" };
    if (i === 1) return { t: T("我所在的地区"), b: "<p>" + T("整理时间、「今天」和记忆里的时间都按这里算。一般选「跟随电脑」就行；电脑时区和你实际生活的地方不一样时（比如人在英国、电脑还是北京时间），搜一下你所在的城市或国家，选上它。") + "</p>" +
      tzPicker("g-tz", s.timezone) + gSaveRow() };
    if (i === 2) return { t: T("记什么，不记什么"), b: '<div class="grid-2 g-two"><div><h3 class="g-h">' + ico("check") + T("会记下") + "</h3>" +
      list([T("最前面的窗口标题和软件名"), T("离开、锁屏、电脑睡眠和关机的时间"), T("正在播放的歌和视频（包括后台播放）"), T("最近打开的文件名（不读内容）"),
        T("你和 AI 的聊天"), T("装了浏览器扩展的话：看过的 https 网页和搜索词"),
        T("配对了手机的话：每个 App 用了多久、亮屏时间、步数、心率、睡眠")]) +
      '</div><div><h3 class="g-h">' + ico("lock") + T("不会记") + "</h3>" +
      list([T("按了哪些键、输入了什么"), T("屏幕截图、声音、摄像头"), T("文件内容、剪贴板"), T("你在哪里（不看 Wi-Fi 和定位）"), T("无痕窗口和 http 网页")]) + "</div></div>" +
      "<p>" + T("下面两项可以按需要再加：用这些软件时只记成「隐私窗口」；窗口标题里有这些词时整条不记。") + "</p>" +
      '<div class="grid-2"><label class="g-lab">' + T("不记录的软件（一行一个进程名）") + wrap('<textarea class="textarea" id="g-apps" data-save>' + esc(s.blocked_apps.join("\n")) + "</textarea>") + "</label>" +
      '<label class="g-lab">' + T("标题含这些词时不记") + wrap('<textarea class="textarea" id="g-words" data-save>' + esc(s.blocked_keywords.join("\n")) + "</textarea>") + "</label></div>" + gSaveRow() };
    if (i === 3) {
      var agy = guide.brains.filter(function (b) { return b.id === "antigravity"; })[0];
      return { t: T("由谁来回答"), b: "<p>" + T("聊天和整理记忆都要用到 AI。先选一个陪你聊天：") + "</p>" +
        '<label class="g-lab">' + T("聊天由谁来回答") + wrap('<select class="input" id="g-brain" data-save>' +
          [["deepseek", "DeepSeek"], ["antigravity", "Google Antigravity"]].map(function (o) {
            return '<option value="' + o[0] + '"' + (STATUS.chatBrain === o[0] ? " selected" : "") + ">" + o[1] + "</option>"; }).join("") + "</select>") + "</label>" +
        '<label class="g-lab">DeepSeek API Key' + wrap('<input class="input" id="g-key" type="password" autocomplete="off" data-save placeholder="' +
          esc(s.keySaved ? T("已保存（加密）") : "sk-……") + '">') + "</label>" +
        '<p class="small">' + T("整理记忆用 DeepSeek，需要这个 Key（在 platform.deepseek.com 申请）。只保存在这台电脑上，用 Windows 自带的加密功能锁住。") + "</p>" +
        (agy && agy.install ? '<p><button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="install" data-id="antigravity">' + ico("download") + T("一键安装 Google Antigravity") + "</button></p>"
          : agy ? '<p class="small">Google Antigravity：' + esc(agy.stateText) + "</p>" : "") +
        '<p class="small">' + T("用哪个模型、思考多深，以后在「由谁来回答」页里换。聊天时 AI 可以直接上网搜索、看网页；陪你聊天的她动不了你的电脑（不能读写文件、运行命令）。") + "</p>" + gSaveRow() };
    }
    if (i === 4) {
      var lib = guide.lib || {};
      return { t: T("你的记忆库"), b: "<p>" + T("记下的一切都在这个文件夹里，只在你的电脑上：") + "</p>" +
        '<div class="lib-path"><code>' + esc(lib.path || "—") + "</code></div>" +
        '<p><button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="lib-open">' + ico("folder") + T("打开文件夹") + "</button></p>" +
        list([T("文件夹最外层有一份「{f}」，是写给 AI 看的说明。", { f: esc(lib.readme || "记忆库说明.md") }),
          T("C 盘空间紧张的话，可以在「设置 → 记忆库」里把它搬到别的盘。"),
          T("「导出记忆库」会生成一个压缩包（连同聊天记录，密码之类的会换成「[已隐藏]」）。在别的电脑上解压，把文件夹拖给任意 Agent，它读了说明就能接着了解你。"),
          T("没有云端备份，记得偶尔导出一份存好。")]) };
    }
    // 最后一页：都好了 + 还可以加（都是可选的，点了就去对应的地方）
    var card = function (title, text, ctrl) {
      return '<div class="g-add" data-sketch data-sketch-tone="soft"><h3 class="g-h">' + title + '</h3><p class="small">' + text + "</p>" + (ctrl || "") + "</div>";
    };
    return { t: T("都设置好了"), b: "<p>" + T("现在它会开始陪着你。点左边的「陪我聊聊」就能和它说话。") + "</p>" +
      '<div class="avatar-row"><span class="avatar-preview" data-sketch="circle" data-sketch-tone="soft">' + avatarInner() + "</span>" +
      '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="avatar-pick">' + ico("image") + T("换一个头像（可选）") + "</button></div>" +
      '<h3 class="g-h g-more">' + T("还可以加（都可以以后再弄）") + "</h3>" +
      '<div class="g-adds">' +
      card(T("QQ"), T("用你的 QQ 小号接进来：私聊里陪你聊、会主动找你；也可以进你勾选的群。还能配一个会用电脑的「助手」帮你画图、找文件。要用第三方工具 NapCat，可能违反 QQ 用户协议，只用小号。"),
        '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="g-qq">' + ico("arrow-right") + T("去设置 QQ") + "</button>") +
      card(T("手机"), T("手机上装了 AwyRead 的话，连同一个 Wi-Fi 时把应用使用时长、步数、心率、睡眠加密传过来。"),
        '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="g-phone-on">' + ico("play") + T("打开接收手机数据") + "</button>") +
      card(T("浏览器扩展"), T("记下你看过的 https 网页和搜索词（不进无痕窗口）。"),
        '<div class="avatar-row"><span id="ext-status" class="small"></span><button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="ext-install">' + ico("download") + T("安装浏览器扩展") + "</button></div>" +
        '<div class="small ext-note" id="ext-note"></div>') +
      card(T("按意思搜索的模型"), T("bge-m3（约 2.3GB），只在本机运行。不下载也能用，只是只能按关键词搜索。"), modelBox(s)) +
      card(T("开机自动启动"), T("只在右下角托盘里。"), sw("g-auto", s.autostart, T("开机自动启动"), true)) +
      "</div>" + gSaveRow() +
      list([T("以后改设置，改完都要点「保存」。"), T("想再看一遍这个引导：「设置 → 其他 → 重新打开引导」。")]) };
  }
  function renderGuide() {
    var i = guide.step, st = guideBody(i), last = i === GUIDE_STEPS - 1, dots = "";
    for (var k = 0; k < GUIDE_STEPS; k++) dots += '<i class="' + (k === i ? "on" : k < i ? "done" : "") + '"></i>';
    guide.el.innerHTML = '<div class="card first-card guide" role="dialog" aria-modal="true" aria-labelledby="g-t" data-sketch>' +
      '<div class="g-top"><span class="small">' + T("第 {n} 步，共 {m} 步", { n: i + 1, m: GUIDE_STEPS }) + '</span><span class="g-dots">' + dots + "</span></div>" +
      '<h2 id="g-t">' + esc(st.t) + '</h2><div class="g-body" id="g-body">' + st.b + "</div>" +
      '<div class="g-foot">' + (last ? "<span></span>" : '<button class="btn quiet" data-act="g-skip">' + T("跳过所有") + "</button>") +
      '<span class="g-nav">' + (i > 0 ? '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-act="g-prev">' + ico("arrow-left") + T("上一步") + "</button>" : "") +
      '<button class="btn primary" data-sketch data-act="g-next">' + (last ? T("开始使用") : T("下一步")) + ico(last ? "check" : "arrow-right") + "</button></span></div></div>";
    window.Sketch && Sketch.init(guide.el);
    var body = document.getElementById("g-body");
    trackForm(body.querySelector("[data-save]") ? body : null, guideSave);
    if (i === 1) fillZones("g-tz");
    if (i === GUIDE_STEPS - 1 && LIVE) { pollModel(); extStatus(); }
  }
  function guideSave() {
    var body = {}, g = function (id) { return document.getElementById(id); };
    if (g("g-tz")) body.timezone = g("g-tz").value;
    if (g("g-apps")) body.blocked_apps = lines(g("g-apps").value);
    if (g("g-words")) body.blocked_keywords = lines(g("g-words").value);
    if (g("g-brain")) body.chat_brain = g("g-brain").value;
    if (g("g-key") && g("g-key").value.trim()) body.deepseek_api_key = g("g-key").value.trim();
    if (g("g-auto")) body.autostart = g("g-auto").checked;
    return (LIVE ? A.post("/api/settings", body) : Promise.resolve()).then(function () {
      toast(LIVE ? T("已保存") : T("已保存（预览模式不会真的保存）"));
      if (LIVE) return Promise.all([data.settings(), data.status()]).then(function (r) { guide.s = r[0]; STATUS = r[1]; });
    }).then(function () {
      if (g("g-key") && g("g-key").value) { g("g-key").value = ""; g("g-key").placeholder = T("已保存（加密）"); }
      trackForm(document.getElementById("g-body"), guideSave);
    });
  }

  /* ---------- 记忆库：存档、搬家（决定 0012） ---------- */
  // 换记忆库 / 搬家的进度。做完（或失败）后程序会自动重启，这个窗口会关掉，新的会自己打开。
  function libJob(title) {
    var mask = document.createElement("div");
    mask.className = "first-mask";
    mask.innerHTML = '<div class="card first-card job" data-sketch><h2>' + esc(title) + '</h2><p class="muted" id="job-stage">' + T("正在停下记录……") + "</p>" +
      '<div class="bar" data-sketch data-sketch-tone="soft"><i id="job-bar" style="width:0"></i></div>' +
      '<p class="small" id="job-note">' + T("请不要关掉这个窗口。做完后程序会自动重新打开。") + "</p></div>";
    document.body.appendChild(mask);
    window.Sketch && Sketch.init(mask);
    var timer = setInterval(function () {
      A.get("/api/library/job").then(function (j) {
        var st = document.getElementById("job-stage"), bar = document.getElementById("job-bar"), note = document.getElementById("job-note");
        if (j.stage) st.textContent = j.stage;
        if (j.total) bar.style.width = Math.min(100, Math.round(j.done / j.total * 100)) + "%";
        if (j.state === "restarting") { st.textContent = T("完成，正在重新打开……"); bar.style.width = "100%"; }
        if (j.state === "error") { st.textContent = T("没成功：{msg}", { msg: j.message }); note.textContent = T("原来的数据没有动。程序会自动重新打开。"); }
        if (j.manual) { clearInterval(timer); note.textContent = T("请手动重新打开程序。"); }
      }).catch(function () { clearInterval(timer); });   // 连不上了：程序已经退出去重启了
    }, 700);
  }
  function openArchives() {
    data.library().then(function (lib) {
      var items = lib.archives || [];
      function kind(k) { return k === "backup" ? T("自动备份") : T("导出的记忆库"); }
      var body = '<p class="small">' + T("点「启用」换成那一份记忆，程序会自动重启；换之前，当前的记忆会自动备份成压缩包放进这里。两份记忆不会合并。") + "</p>" +
        (items.length ? '<ul class="arch-list">' + items.map(function (a) {
          return "<li><div><b>" + esc(a.name) + '</b><div class="small">' + (a.ok ? esc(kind(a.kind)) + " · " + esc(a.exportedAt) + " · " +
            T("{n} 条记忆", { n: Number(a.facts) || 0 }) + (a.chats ? " · " + T("含聊天记录") : "") : T("这个压缩包读不出来")) +
            " · " + (a.size / 1048576).toFixed(1) + " MB</div></div>" +
            (a.ok ? '<button class="btn quiet" data-sketch data-sketch-tone="soft" data-ans="enable:' + esc(a.name) + '">' + ico("check") + T("启用") + "</button>" : "<span></span>") + "</li>";
        }).join("") + "</ul>" : '<p class="muted">' + T("还没有存档。可以导入别的电脑上导出的记忆库压缩包。") + "</p>");
      return choose(T("记忆存档"), body, [{ key: "folder", label: T("打开存档文件夹") }, { key: "import", label: T("导入压缩包…") },
        { key: "close", label: T("关闭"), primary: true }], { wide: true });
    }).then(function (k) {
      if (!k || k === "close") return;
      if (!LIVE) { toast(T("（预览演示）这里会真的操作记忆存档")); return; }
      if (k === "folder") return A.post("/api/library/archives/open");
      if (k === "import") {
        return A.post("/api/library/import").then(function (r) {
          if (!r.cancelled) toast(T("已导入：{name}（{n} 条记忆）", { name: r.name, n: r.facts }));
          openArchives();
        }, function (e) { fail(e); openArchives(); });
      }
      if (k.indexOf("enable:") === 0) {
        var name = k.slice(7);
        return ask(T("启用这份记忆？"), "<p><code>" + esc(name) + "</code></p><p>" +
          T("当前的记忆会先自动备份成压缩包放进记忆存档，然后换成这一份。程序会自动重启。") + "</p>").then(function (yes) {
          if (!yes) return openArchives();
          return A.post("/api/library/enable", { name: name }).then(function () { libJob(T("正在启用选中的记忆")); });
        });
      }
    }).catch(fail);
  }
  function moveLibrary() {
    if (!LIVE) { toast(T("（预览演示）这里会让你选一个新文件夹")); return; }
    leaveOk().then(function (ok) {
      if (!ok) return;
      return A.post("/api/library/move/pick").then(function (r) {
        if (r.cancelled) return;
        return ask(T("把记忆库搬到这里？"), "<p>" + T("从：") + " <code>" + esc(r.from) + "</code></p><p>" + T("到：") + " <code>" + esc(r.dest) + "</code></p><p>" +
          T("程序会先暂停记录，复制所有文件并逐个核对，核对无误后才删掉旧位置的文件，然后自动重启。下载过向量模型的话有 2GB 多，可能要一两分钟。") + "</p>").then(function (yes) {
          if (!yes) return;
          return A.post("/api/library/move").then(function () { libJob(T("正在把记忆库搬到新位置")); });
        });
      });
    }).catch(fail);
  }

  window.addEventListener("hashchange", go);
  // 启动：先读偏好和语言，翻译好再画页面（避免先闪一下中文）
  prefs.load().then(function () {
    if (LIVE) return data.status().then(function (st) { return st.language; }, function () { return "zh"; });
    return prefs.get("lang") || I.guess();
  }).then(I.load).then(function () {
    I.apply();
    applySkin();   // 主题先定下来（同步换上），再画页面
    setSide(prefs.get("side") === "collapsed", false);
    applyAvatar();
    go();
    // 第一次打开：先风险确认，再引导。预览时在地址后面加 #first 可以看这两页。
    if (LIVE) data.status().then(function (st) { if (st.termsAccepted === false) showTerms(); else if (st.onboarded === false) openGuide(0); }).catch(function () {});
    else if (location.hash === "#first") showTerms();
  });
})();

/* AI 回复的格式显示：把 Markdown 变成网页。自己写的小解析器，不引入第三方库（防供应链风险）。

   支持：标题、加粗 / 斜体 / 删除线、行内代码、代码块（带「复制」）、引用、列表（可嵌套、可带勾选框）、
        表格、分隔线、链接（用系统浏览器打开）。
   安全：所有文字先转义再加标签；链接只认 http / https / mailto。
        回复里的网络图片「不」自动加载（加载等于告诉对方网站你什么时候在看），只显示成可点的链接。
   边收边显示：每来一段就整段重画；代码块还没收完时，后面的内容先当代码显示。 */
(function () {
  "use strict";
  var T = window.T || function (s) { return s; };

  function esc(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function safeUrl(u) {
    u = String(u || "").trim();
    return /^(https?:\/\/|mailto:)/i.test(u) ? u : null;
  }
  function link(url, label) {
    return '<a class="md-a" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer" title="' + esc(url) + '">' + label + "</a>";
  }

  /* ---------- 行内 ---------- */
  // 先把代码、链接、网址换成占位符（\u0000编号\u0000），剩下的文字转义后再处理加粗斜体，最后换回来
  function inline(s) {
    var keep = [];
    function hold(html) { keep.push(html); return "\u0000" + (keep.length - 1) + "\u0000"; }
    s = String(s).replace(/\u0000/g, "");
    s = s.replace(/(`+)([^`\n]|[^`\n][\s\S]*?[^`\n])\1(?!`)/g, function (_, tick, code) {
      return hold("<code>" + esc(code.trim() ? code.replace(/^ (.*) $/, "$1") : code) + "</code>");
    });
    s = s.replace(/!\[([^\]\n]*)\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"\n]*")?\s*\)/g, function (all, alt, url) {
      var u = safeUrl(url);
      return u ? hold(link(u, '<span class="md-pic">' + esc(T("图片")) + "</span>" + esc(alt || u))) : all;
    });
    s = s.replace(/\[([^\]\n]+)\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"\n]*")?\s*\)/g, function (all, text, url) {
      var u = safeUrl(url);
      return u ? hold(link(u, emph(esc(text)))) : all;
    });
    s = s.replace(/<?(https?:\/\/[^\s<>"'`　-〿＀-￯]+[^\s<>"'`.,;:!?)\]}　-〿＀-￯])>?/g, function (all, url) {
      return hold(link(url, esc(url)));
    });
    s = emph(esc(s));
    return s.replace(/\u0000(\d+)\u0000/g, function (_, i) { return keep[+i]; });
  }
  function emph(h) {
    return h
      .replace(/\*\*(?=\S)([\s\S]*?\S)\*\*/g, "<b>$1</b>")
      .replace(/(^|[^\w])__(?=\S)([\s\S]*?\S)__(?!\w)/g, "$1<b>$2</b>")
      .replace(/~~(?=\S)([\s\S]*?\S)~~/g, "<s>$1</s>")
      .replace(/(^|[^*\w])\*(?=[^\s*])([^*\n]*?[^\s*])\*(?![*\w])/g, "$1<i>$2</i>")
      .replace(/(^|[^\w])_(?=[^\s_])([^_\n]*?[^\s_])_(?!\w)/g, "$1<i>$2</i>");
  }

  /* ---------- 段落级 ---------- */
  var RE = {
    fence: /^ {0,3}(`{3,}|~{3,})\s*([\w+#.-]*)/,
    head: /^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$/,
    hr: /^ {0,3}([-*_])(\s*\1){2,}\s*$/,
    quote: /^ {0,3}> ?(.*)$/,
    item: /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/,
    tsep: /^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$/
  };
  function cells(line) {
    var s = line.trim().replace(/^\|/, "").replace(/\|$/, "");
    var out = [], cur = "", code = false;
    for (var i = 0; i < s.length; i++) {
      var ch = s[i];
      if (ch === "`") code = !code;
      if (ch === "\\" && s[i + 1] === "|") { cur += "|"; i++; continue; }
      if (ch === "|" && !code) { out.push(cur.trim()); cur = ""; continue; }
      cur += ch;
    }
    out.push(cur.trim());
    return out;
  }
  function isTableStart(lines, i) {
    return lines[i].indexOf("|") >= 0 && i + 1 < lines.length && RE.tsep.test(lines[i + 1]) && lines[i + 1].indexOf("-") >= 0 &&
      cells(lines[i]).length === cells(lines[i + 1]).length;
  }
  function startsBlock(lines, i) {
    var l = lines[i];
    return RE.fence.test(l) || RE.head.test(l) || RE.hr.test(l) || RE.quote.test(l) || RE.item.test(l) || isTableStart(lines, i);
  }

  function blocks(lines) {
    var h = "", i = 0;
    while (i < lines.length) {
      var l = lines[i], m;
      if (!l.trim()) { i++; continue; }
      if ((m = RE.fence.exec(l))) {   // 代码块
        var fence = m[1], lang = m[2], code = [];
        i++;
        while (i < lines.length && !(lines[i].trim().indexOf(fence) === 0 && !lines[i].trim().slice(fence.length).trim())) code.push(lines[i++]);
        i++;
        h += '<div class="md-code"><div class="md-code-bar"><span>' + esc(lang) + '</span><button type="button" class="md-copy" data-act="md-copy">' +
          esc(T("复制")) + "</button></div><pre><code>" + esc(code.join("\n")) + "</code></pre></div>";
        continue;
      }
      if ((m = RE.head.exec(l))) { h += '<p class="md-h md-h' + m[1].length + '">' + inline(m[2]) + "</p>"; i++; continue; }
      if (RE.hr.test(l)) { h += '<hr class="md-hr">'; i++; continue; }
      if (RE.quote.test(l)) {
        var q = [];
        while (i < lines.length && lines[i].trim() && (m = RE.quote.exec(lines[i]))) { q.push(m[1]); i++; }
        h += '<blockquote class="md-quote">' + blocks(q) + "</blockquote>";
        continue;
      }
      if (isTableStart(lines, i)) { var r = table(lines, i); h += r.html; i = r.next; continue; }
      if (RE.item.test(l)) { var li = list(lines, i); h += li.html; i = li.next; continue; }
      var para = [];
      while (i < lines.length && lines[i].trim() && (!para.length || !startsBlock(lines, i))) para.push(lines[i++].trim());
      h += '<p class="md-p">' + para.map(inline).join("<br>") + "</p>";
    }
    return h;
  }

  function table(lines, i) {
    var head = cells(lines[i]), aligns = cells(lines[i + 1]).map(function (c) {
      var l = c[0] === ":", r = c[c.length - 1] === ":";
      return l && r ? "center" : r ? "right" : l ? "left" : "";
    });
    function row(cs, tag) {
      var h = "<tr>";
      for (var k = 0; k < head.length; k++) {
        h += "<" + tag + (aligns[k] ? ' style="text-align:' + aligns[k] + '"' : "") + ">" + inline(cs[k] || "") + "</" + tag + ">";
      }
      return h + "</tr>";
    }
    var h = '<div class="md-table"><table><thead>' + row(head, "th") + "</thead><tbody>";
    i += 2;
    while (i < lines.length && lines[i].trim() && lines[i].indexOf("|") >= 0) h += row(cells(lines[i++]), "td");
    return { html: h + "</tbody></table></div>", next: i };
  }

  // 列表：按缩进嵌套。空一行后接着还是列表项就算同一个列表；缩进的普通行接在上一项后面
  function list(lines, i) {
    var stack = [], h = "", m;
    function width(s) { return s.replace(/\t/g, "    ").length; }
    function open(indent, marker) {
      var ol = /\d/.test(marker), tag = ol ? "ol" : "ul", start = ol ? parseInt(marker, 10) : 1;
      stack.push({ indent: indent, tag: tag });
      h += "<" + tag + ' class="md-list"' + (ol && start !== 1 ? ' start="' + start + '"' : "") + "><li>";
    }
    function close() { h += "</li></" + stack.pop().tag + ">"; }
    function item(text) {
      var box = /^\[([ xX])\]\s+(.*)$/.exec(text);
      return box ? '<span class="md-check' + (box[1] === " " ? "" : " on") + '"></span>' + inline(box[2]) : inline(text);
    }
    while (i < lines.length) {
      var l = lines[i];
      if (!l.trim()) {
        var j = i + 1;
        while (j < lines.length && !lines[j].trim()) j++;
        if (j < lines.length && RE.item.test(lines[j])) { i = j; continue; }
        break;
      }
      if ((m = RE.item.exec(l))) {
        var ind = width(m[1]);
        while (stack.length && ind < stack[stack.length - 1].indent) close();
        var top = stack[stack.length - 1];
        if (!top || ind > top.indent) open(ind, m[2]);
        else if (top.tag !== (/\d/.test(m[2]) ? "ol" : "ul")) { close(); open(ind, m[2]); }   // 换了编号方式：另起一个列表
        else h += "</li><li>";
        h += item(m[3]);
        i++;
        continue;
      }
      if (stack.length && /^\s+\S/.test(l) && !RE.fence.test(l)) { h += "<br>" + inline(l.trim()); i++; continue; }
      break;
    }
    while (stack.length) close();
    return { html: h, next: i };
  }

  function render(s) {
    s = String(s == null ? "" : s).replace(/\r\n?/g, "\n");
    if (!s.trim()) return "";
    return blocks(s.split("\n"));
  }

  window.MD = { render: render, inline: inline };
})();

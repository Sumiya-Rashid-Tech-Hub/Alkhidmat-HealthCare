/* Alkhidmat Health AI Assistant — embeddable floating chat widget.
 * Usage: <script src="https://YOUR-DOMAIN/widget.js" data-api="https://YOUR-DOMAIN" async></script>
 */
(function () {
  "use strict";

  var script = document.currentScript;
  var API = (script && script.getAttribute("data-api")) || "";
  var TITLE = (script && script.getAttribute("data-title")) || "Alkhidmat Assistant";

  // ---------- styles ----------
  var css = `
#akh-widget-btn{position:fixed;bottom:20px;right:20px;width:60px;height:60px;border-radius:50%;
 background:linear-gradient(135deg,#0b7a3b,#12805c);color:#fff;border:none;cursor:pointer;
 box-shadow:0 4px 14px rgba(0,0,0,.25);z-index:99999;font-size:26px;display:flex;align-items:center;justify-content:center}
#akh-widget{position:fixed;bottom:90px;right:20px;width:370px;max-width:calc(100vw - 40px);height:520px;max-height:calc(100vh - 120px);
 background:#fff;border-radius:14px;box-shadow:0 10px 40px rgba(0,0,0,.25);z-index:99999;display:none;flex-direction:column;overflow:hidden;
 font-family:Segoe UI,Arial,sans-serif;border:1px solid #d7e8dd}
#akh-widget.open{display:flex}
#akh-head{background:linear-gradient(135deg,#0b7a3b,#12805c);color:#fff;padding:12px 14px;font-weight:600;font-size:15px;
 display:flex;justify-content:space-between;align-items:center}
#akh-head small{display:block;font-weight:400;font-size:11px;opacity:.85}
#akh-close{background:none;border:none;color:#fff;font-size:20px;cursor:pointer;line-height:1}
#akh-msgs{flex:1;overflow-y:auto;padding:12px;background:#f6faf7}
.akh-msg{margin:8px 0;max-width:85%;padding:9px 12px;border-radius:12px;font-size:13.5px;line-height:1.5;white-space:pre-wrap;word-wrap:break-word}
.akh-msg.user{background:#e8e8e8;color:#1c2b22;margin-left:auto;border-bottom-right-radius:4px}
.akh-msg.bot{background:#f7f7f7;border:1px solid #e0e0e0;border-bottom-left-radius:4px}
.akh-msg .akh-src{margin-top:8px;font-size:11px;color:#5a7a68}
.akh-msg .akh-src span{display:inline-block;background:#eef6f0;border:1px solid #cfe4d6;border-radius:10px;padding:1px 8px;margin:2px 3px 2px 0}
.akh-card{border:1px solid #dfe9e2;border-radius:10px;padding:10px;margin-top:8px;background:#fbfdfc;font-size:12.5px}
.akh-card h4{margin:0 0 6px;font-size:13px;color:#0b5c33}
.akh-card a{color:#12805c}
.akh-card img{max-width:100%;border-radius:8px;margin-top:6px}
.akh-card video{max-width:100%;border-radius:8px;margin-top:6px}
#akh-inputbar{display:flex;border-top:1px solid #e2ece5;background:#fff}
#akh-input{flex:1;border:none;padding:12px;font-size:14px;outline:none;font-family:inherit}
#akh-send{background:#12805c;color:#fff;border:none;padding:0 18px;cursor:pointer;font-size:15px}
#akh-send:disabled{opacity:.5}
.akh-typing{color:#8aa596;font-style:italic;font-size:12px;padding:4px 2px}
@media(max-width:480px){#akh-widget{right:10px;bottom:80px;width:calc(100vw - 20px)}}
`;

  var style = document.createElement("style");
  style.textContent = css;
  document.head.appendChild(style);

  // ---------- DOM ----------
  var btn = document.createElement("button");
  btn.id = "akh-widget-btn";
  btn.setAttribute("aria-label", "Open Alkhidmat Assistant");
  btn.innerHTML = '<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>';

  var box = document.createElement("div");
  box.id = "akh-widget";
  box.innerHTML =
    '<div id="akh-head"><div style="display:flex;align-items:center;gap:8px">' +
    '<img src="' + API + '/static/assets/alkhidmat-logo.png" alt="" style="height:22px;background:#fff;border-radius:4px;padding:1px 5px">' +
    '<div>' + TITLE + '<small>How can we help?</small></div></div>' +
    '<button id="akh-close" aria-label="Close">&times;</button></div>' +
    '<div id="akh-msgs"></div>' +
    '<div id="akh-inputbar"><input id="akh-input" placeholder="Ask about services, camps, locations…" maxlength="2000">' +
    '<button id="akh-send">➤</button></div>';

  document.body.appendChild(btn);
  document.body.appendChild(box);

  var msgs = box.querySelector("#akh-msgs");
  var input = box.querySelector("#akh-input");
  var sendBtn = box.querySelector("#akh-send");

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function fmt(t) {
    // minimal markdown: **bold**, bullets already as newlines, links
    var html = esc(t);
    html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    html = html.replace(/\n/g, "<br>");
    return html;
  }
  function scroll() { msgs.scrollTop = msgs.scrollHeight; }

  function addMsg(text, who, extra) {
    var d = document.createElement("div");
    d.className = "akh-msg " + who;
    d.innerHTML = (who === "bot" ? fmt(text) : esc(text));
    if (extra) d.appendChild(extra);
    msgs.appendChild(d);
    scroll();
    return d;
  }

  function centerCard(c) {
    var div = document.createElement("div");
    div.className = "akh-card";
    var maps = "https://www.google.com/maps/search/?api=1&query=" +
      encodeURIComponent((c.lat || "") + "," + (c.lng || ""));
    div.innerHTML = "<h4>" + esc(c.name || "Alkhidmat Center") + "</h4>" +
      "<div>" + esc(c.address || "") + "</div>" +
      "<div>" + esc(c.city || "") + (c.distance_km ? " · ~" + c.distance_km + " km away" : "") + "</div>" +
      "<div>Phone: " + esc(c.phone || "N/A") + " · Hours: " + esc(c.hours || "N/A") + "</div>" +
      '<div style="margin-top:6px"><a href="' + maps + '" target="_blank" rel="noopener">Open in Google Maps</a></div>';
    return div;
  }

  function mediaCards(media) {
    var frag = document.createDocumentFragment();
    Object.keys(media || {}).forEach(function (src) {
      var m = media[src];
      (m.images || []).slice(0, 3).forEach(function (u) {
        var c = document.createElement("div");
        c.className = "akh-card";
        c.innerHTML = '<img src="' + esc(u) + '" alt="" loading="lazy" onerror="this.parentNode.remove()">';
        frag.appendChild(c);
      });
      (m.videos || []).slice(0, 2).forEach(function (u) {
        var c = document.createElement("div");
        c.className = "akh-card";
        var isyt = /youtu\.?be/.test(u);
        c.innerHTML = isyt
          ? '<div style="margin-bottom:6px;font-weight:600">Video</div><a href="' + esc(u) + '" target="_blank" rel="noopener">▶ Watch video</a>'
          : '<video controls preload="metadata" src="' + esc(u) + '"></video>';
        frag.appendChild(c);
      });
    });
    return frag;
  }

  function send() {
    var text = input.value.trim();
    if (!text) return;
    input.value = "";
    addMsg(text, "user");
    sendBtn.disabled = true;
    var typing = document.createElement("div");
    typing.className = "akh-typing";
    typing.textContent = "Alkhidmat Assistant is thinking…";
    msgs.appendChild(typing);
    scroll();

    fetch(API + "/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text })
    }).then(function (r) { return r.json(); }).then(function (data) {
      typing.remove();
      sendBtn.disabled = false;
      var holder = document.createElement("div");
      // centers cards first
      (data.centers || []).forEach(function (c) { holder.appendChild(centerCard(c)); });
      // media
      if (data.media) {
        var mm = mediaCards(data.media);
        while (mm.firstChild) holder.appendChild(mm.firstChild);
      }
      // answer text + sources
      var srcHtml = "";
      if (data.sources && data.sources.length) {
        srcHtml = '<div class="akh-src">Sources: ' +
          data.sources.map(function (s) { return "<span>" + esc(s) + "</span>"; }).join("") + "</div>";
      }
      var d = document.createElement("div");
      d.className = "akh-msg bot";
      d.innerHTML = fmt(data.answer || "…") + srcHtml;
      // insert cards before the text bubble
      msgs.appendChild(holder);
      msgs.appendChild(d);
      scroll();
    }).catch(function () {
      typing.remove();
      sendBtn.disabled = false;
      addMsg("Sorry, something went wrong. Please try again.", "bot");
    });
  }

  btn.addEventListener("click", function () {
    box.classList.toggle("open");
    if (box.classList.contains("open") && !msgs.children.length) {
      addMsg("Assalam-o-Alaikum! Welcome to the Alkhidmat Health Assistant. I can help you with our health programs, free medical camps, donations, volunteering, and finding the nearest center. How may I assist you today?", "bot");
    }
    if (box.classList.contains("open")) input.focus();
  });
  box.querySelector("#akh-close").addEventListener("click", function () { box.classList.remove("open"); });
  sendBtn.addEventListener("click", send);
  input.addEventListener("keydown", function (e) { if (e.key === "Enter") send(); });
})();

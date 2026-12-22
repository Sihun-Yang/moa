// 파일 끌어다 놓기 · 붙여 넣기(Ctrl+V) · 📎 버튼 → 모아에게 파일 주고 묻기
// 쓰는 법: Drop.init({box: 입력칸을 감싼 요소, input: 입력칸}) / 보낼 때 Drop.take() → [파일 id] / Drop.has()
(function () {
  const MAX = 30 * 1024 * 1024;
  let files = [], opts = null, overlay, bar, depth = 0;
  const css = `
  .dropov{position:fixed;inset:6px;border:2px dashed var(--accent);border-radius:16px;background:color-mix(in srgb,var(--accent) 12%,transparent);
    display:none;align-items:center;justify-content:center;z-index:9999;pointer-events:none;font-size:15px;font-weight:600;color:var(--accent);text-align:center;backdrop-filter:blur(2px)}
  .dropov.on{display:flex}
  .fbar{display:flex;flex-wrap:wrap;gap:5px;padding:0 0 6px}
  .fbar:empty{display:none}
  .fchip{display:inline-flex;align-items:center;gap:4px;max-width:100%;font-size:12px;border:1px solid var(--line);background:var(--card2,var(--card));border-radius:9px;padding:2px 4px 2px 8px}
  .fchip span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:180px}
  .fchip small{color:var(--sub)}
  .fchip.up{opacity:.6}
  .fchip.bad{border-color:#e5484d;color:#e5484d}
  .fchip button{border:0;background:none;color:var(--sub);cursor:pointer;padding:0 3px;font-size:12px}
  .clip{border:0;background:none;cursor:pointer;font-size:16px;padding:0 6px;color:var(--sub);flex:none}
  .clip:hover{color:var(--accent)}`;
  const kb = n => n > 1048576 ? (n / 1048576).toFixed(1) + "MB" : Math.max(1, Math.round(n / 1024)) + "KB";
  const icon = n => /\.(png|jpe?g|gif|webp|bmp)$/i.test(n) ? "🖼" : /\.pdf$/i.test(n) ? "📕" : /\.(xlsx?|csv)$/i.test(n) ? "📊" : /\.(pptx?)$/i.test(n) ? "📙" : /\.(hwpx?)$/i.test(n) ? "📘" : "📄";

  function paint() {
    bar.innerHTML = files.map((f, i) => `<span class="fchip ${f.state}" title="${f.kind || ""}">${icon(f.name)} <span>${f.name.replace(/</g, "&lt;")}</span>
      <small>${f.state === "up" ? "올리는 중…" : f.state === "bad" ? f.err : kb(f.size)}</small><button data-i="${i}" title="빼기">✕</button></span>`).join("");
    bar.querySelectorAll("button").forEach(b => b.onclick = () => { files.splice(+b.dataset.i, 1); paint(); });
    if (opts.onChange) opts.onChange(files.length);
  }
  async function add(list) {
    for (const file of list) {
      if (files.length >= 6) break;
      const f = {name: file.name || "붙여넣은그림.png", size: file.size, state: "up"};
      files.push(f); paint();
      if (file.size > MAX) { f.state = "bad"; f.err = "30MB 넘음"; paint(); continue; }
      try {
        const data = await new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = no; r.readAsDataURL(file); });
        const res = await (await fetch("/api/upload", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({name: f.name, data})})).json();
        if (!res.ok) throw new Error(res.msg || "실패");
        Object.assign(f, res.file, {state: ""});
      } catch (e) { f.state = "bad"; f.err = "못 올림"; }
      paint();
    }
    opts.input?.focus();
  }
  function init(o) {
    opts = o;
    const st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);
    overlay = document.createElement("div"); overlay.className = "dropov";
    overlay.innerHTML = "📎 여기에 놓으면<br>모아가 파일을 읽고 답해요";
    document.body.appendChild(overlay);
    bar = document.createElement("div"); bar.className = "fbar";
    o.box.parentNode.insertBefore(bar, o.box);
    const clip = document.createElement("button"); clip.className = "clip"; clip.title = "파일 붙이기 (끌어다 놓거나 Ctrl+V 로도 돼요)"; clip.textContent = "📎";
    const pick = document.createElement("input"); pick.type = "file"; pick.multiple = true; pick.style.display = "none";
    clip.onclick = () => pick.click(); pick.onchange = () => { add([...pick.files]); pick.value = ""; };
    o.box.insertBefore(clip, o.box.firstChild); o.box.appendChild(pick);
    const isFile = e => [...(e.dataTransfer?.types || [])].includes("Files");
    window.addEventListener("dragenter", e => { if (!isFile(e)) return; e.preventDefault(); depth++; overlay.classList.add("on"); });
    window.addEventListener("dragover", e => { if (!isFile(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = "copy"; });
    window.addEventListener("dragleave", e => { if (!isFile(e)) return; depth = Math.max(0, depth - 1); if (!depth) overlay.classList.remove("on"); });
    window.addEventListener("drop", e => {
      if (!isFile(e)) return;
      e.preventDefault(); depth = 0; overlay.classList.remove("on");
      if (o.beforeDrop) o.beforeDrop();
      add([...e.dataTransfer.files]);
    });
    (o.input || document).addEventListener("paste", e => {
      const fl = [...(e.clipboardData?.files || [])];
      if (fl.length) { e.preventDefault(); add(fl); }
    });
  }
  window.Drop = {
    init, add,
    has: () => files.some(f => f.id),
    busy: () => files.some(f => f.state === "up"),
    names: () => files.filter(f => f.id).map(f => f.name),
    take: () => { const ids = files.filter(f => f.id).map(f => f.id); files = []; paint(); return ids; },
  };
})();

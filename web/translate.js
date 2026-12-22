// 언어 추정은 이 창에서만 한다. 명시적으로 누른 메일만 번역한다.
window.MailTranslation = (() => {
  const cache = new Map();
  function foreign(m) {
    const text = (m.body || "").slice(0, 4000)
      .split(/^(?:>|--\s*$|From:|보낸 사람:|-----Original Message-----)/im)[0]
      .replace(/https?:\/\/\S+|\S+@\S+/gi, "").trim();
    const sample = (text || m.subject || "").slice(0, 600);
    const korean = (sample.match(/\p{Script=Hangul}/gu) || []).length;
    const other = (sample.match(/\p{L}/gu) || []).length - korean;
    return other >= 2 && (!korean || other >= Math.max(15, korean * 2));
  }

  function bind(m, button, subject, body, tools, request, notify) {
    if (!(m.subject || "").trim() && !(m.body || "").trim()) return;
    const original = [subject.innerHTML, body.innerHTML];
    const prominent = foreign(m);
    if (!prominent) tools.appendChild(button);
    else button.className = "chip primary";
    button.hidden = false;
    button.title = "누르면 Claude가 제목과 본문(이전 메일 포함)을 번역해요. 긴 메일은 30초쯤 걸려요";
    let showing = false;
    function display(entry) {
      showing = true;
      subject.textContent = entry.result.subject || "(제목 없음)";
      body.textContent = entry.result.body;
      button.textContent = "원문 보기";
      button.title = "처음 받은 제목과 본문으로 돌아가요";
    }
    function lookup() {
      const entry = cache.get(m.id);
      return entry && entry.subject === m.subject && entry.body === m.body ? entry : null;
    }
    if (lookup()?.showing) display(lookup());
    button.onclick = async () => {
      if (button.disabled) return;
      let entry = lookup();
      if (showing) {
        if (entry) entry.showing = false;
        showing = false;
        [subject.innerHTML, body.innerHTML] = original;
        button.textContent = "한국어로 번역";
        button.title = "한국어 번역 보기";
        return;
      }
      button.disabled = true;
      button.textContent = "번역 중…";
      const t0 = Date.now();   // 오래 걸려도 멈춘 게 아니라는 걸 보이게 초를 센다
      const tick = setInterval(() => { if (button.disabled) button.textContent = `번역 중… ${Math.round((Date.now() - t0) / 1000)}초`; }, 1000);
      try {
        if (!entry) {
          entry = {subject:m.subject, body:m.body, pending:request("/api/translate", {id:m.id})};
          cache.set(m.id, entry);
          if (cache.size > 5) cache.delete(cache.keys().next().value);
        }
        entry.result = await entry.pending;
        if (!button.isConnected) return;
        entry.showing = true;
        display(entry);
        if (entry.result.partial && !entry.told) { entry.told = true; notify("일부는 번역하지 못해 원문 그대로 두었어요."); }
      } catch (e) {
        if (lookup() === entry) cache.delete(m.id);
        if (button.isConnected) notify(e.message || "번역을 다시 시도해 주세요.");
        button.textContent = "한국어로 번역";
      } finally {
        clearInterval(tick);
        button.disabled = false;
      }
    };
  }
  return {foreign, bind};
})();

// 메일 본문을 화면에 보일 때만 다듬는다. 저장된 본문과 AI에게 보내는 글은 그대로다.
// HTML 메일을 글로 바꾼 본문은 문단마다 빈 줄이 서너 줄씩 벌어져 있어서, 한 화면에 내용이 거의 안 들어온다.
(function (g) {
  function tidy(text) {
    const t = String(text || "").replace(/\r\n?/g, "\n").replace(/[ \t\u00a0\u3000]+\n/g, "\n").replace(/^\n+/, "").replace(/\s+$/, "")
      .replace(/^([ \t]*[*•·▪◦-])\n+(?=[ \t]*\S)/gm, "$1 ");   // 글머리표만 한 줄에 따로 떨어진 것은 다음 줄과 붙인다
    const runs = t.match(/\n+/g) || [];
    const two = runs.filter(r => r.length >= 2).length, big = runs.filter(r => r.length >= 3).length;
    // 줄마다 빈 줄이 하나씩 끼어 있고(대부분의 줄바꿈이 두 번) 문단 사이는 더 크게 벌어진 메일: 한 단계씩 줄인다.
    const wide = runs.length >= 4 && two / runs.length >= 0.7 && big / runs.length >= 0.1;
    return t.replace(/\n{2,}/g, r => wide && r.length === 2 ? "\n" : "\n\n");   // 그 밖에는 빈 줄을 한 줄까지만
  }
  g.MailText = { tidy };
})(typeof window !== "undefined" ? window : globalThis);

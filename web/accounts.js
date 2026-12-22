// 주소록 > 거래처 이력. 목록을 바꾸는 동안 도착한 이전 응답은 버린다.
window.Accounts = (() => {
  let seq = 0;
  const cancel = () => ++seq;
  async function request(b, render) {
    const id = cancel();
    try {
      const r = await api("/api/accounts", b);
      if (seq !== id) return;
      if (r.error) throw Error(r.error);
      render(r);
    } catch(e) {
      if (seq === id) say(e.message || "거래처 이력을 열지 못했어요.");
    }
  }
  function panel(title, html) {
    $("#ctN").textContent = title;
    $("#ctList").innerHTML = '<div id="acct">'+html+'</div>';
    $("#ctBar").scrollIntoView({block:"nearest"});
  }
  function list(q) {
    return request({}, ({groups}) => {
      const rows = groups.filter(g => [g.alias,g.key,...g.people.flatMap(p=>[p.name,p.email])]
        .some(s=>s.toLowerCase().includes(q.toLowerCase())));
      panel(rows.length+"곳", '<small>외부 연락처 · 최근 연락 순 · 아래 입력창에서 검색</small>'+
        (rows.map((g,i)=>`<button class="full" data-group="${i}"><b>${esc(g.alias||g.key)}</b> · ${g.people.length}명
        <small>${g.alias?esc(g.key)+" · ":""}${esc(g.last.slice(0,10))}　${esc(g.people.slice(0,2).map(p=>p.name).join(", "))}</small></button>`).join("") || "일치하는 거래처가 없어요."));
      $("#acct").querySelectorAll("[data-group]").forEach(btn=>btn.onclick=()=>{
        const key = rows[+btn.dataset.group].key;
        request({key}, detail);
      });
    });
  }
  function detail(d) {
    const {people,projects,mails,jobs}=d;
    const sent=mails.filter(m=>m.sent).length;
    const related=projects.filter(p=>p.linked||p.count);
    panel("거래처 이력",`<button id="aBack">‹ 목록</button> <b>${esc(d.alias||d.key)}</b>
      <small>${esc(d.key)} · 받은 ${mails.length-sent} · 보낸 ${sent} · 미결 ${jobs.length}</small>
      <details><summary>담당자 ${people.length}명</summary>${people.map(p=>`<div>${esc(p.name)} <small>${esc(p.email)}</small></div>`).join("")}</details>
      <details><summary>표시 이름과 프로젝트 연결 설정</summary>
        <input id="alias" maxlength="80" placeholder="거래처 표시 이름" value="${esc(d.alias)}">
        <small>업무판에 만든 프로젝트를 선택하세요. 추가 검색어는 쉼표로 구분하고 제목·첨부명 중 하나라도 맞으면 후보로 표시해요.</small>
        ${projects.map((p,i)=>`<label><input type="checkbox" id="link${i}" ${p.linked?'checked':''}> ${esc(p.name)} · ${esc(p.keyword)}</label>
          <input id="words${i}" maxlength="200" value="${esc(p.extra)}" placeholder="추가 검색어">`).join("")}
        <button class="focus" id="aSave">연결 저장</button></details>
      <div>${related.map(p=>`<details><summary>${p.linked?"연결":"후보"} · ${esc(p.name)} (${p.count}통)</summary>
        <div style="white-space:pre-wrap">${esc(p.note||"업무판 메모 없음")}</div></details>`).join("")}</div>
      <select id="aProject"><option value="">모든 프로젝트</option>${related.map(p=>`<option value="${p.id}">${esc(p.name)}</option>`).join("")}</select>
      <div id="aJobs"></div>
      <details><summary>견적·발주 비교 준비</summary>
        <small>프로젝트 안의 첨부 메일을 골라 원문을 확인하세요. 금액과 납기는 자동 판독하지 않아요.</small>
        <div id="aCompare"></div></details>
      <h5>최근 메일과 첨부</h5>
      <small>받은 메일은 보낸 주소, 보낸 메일은 수신·참조 주소 또는 주소록에서 유일한 표시 이름으로 찾았어요. 이름 연결과 문서 종류는 추정이에요.</small>
      <input id="aQuery" placeholder="제목·첨부명·주소 검색">
      <select id="aType">${["전체","받은","보낸","견적","발주","납기","첨부 있음"].map(s=>`<option>${s}</option>`).join("")}</select>
      <span id="aCount"></span><div id="aMails"></div>`);
    $("#aBack").onclick=()=>list($("#input").value.trim());
    projects.forEach((p,i)=>$("#words"+i).oninput=()=>$("#link"+i).checked=true);
    $("#aSave").onclick=()=>{
      const links={};
      projects.forEach((p,i)=>{if($("#link"+i).checked) links[p.id]=$("#words"+i).value;});
      request({op:"save",key:d.key,rev:d.rev,alias:$("#alias").value,projects:links},
        r=>{detail(r);say("거래처 이름과 프로젝트 연결을 저장했어요.");});
    };
    function compare(scoped) {
      const docs=scoped.filter(m=>m.files);
      const box=$("#aCompare");
      box.innerHTML=docs.length?["견적","발주"].map((tag,n)=>{
        const choices=docs.slice().sort((a,b)=>Number(b.tags.includes(tag))-Number(a.tags.includes(tag)));
        return `<label>${tag} 자료<select class="full" id="pick${n}"><option value="">메일 선택</option>${choices.map(m=>
          `<option value="${m.id}">${m.tags.includes(tag)?"[후보] ":""}${esc(m.date.slice(0,10))} ${esc(m.subject)}</option>`).join("")}</select></label>
          <div id="picked${n}"></div>`;
      }).join(""):"첨부가 있는 메일이 없어요.";
      if(!docs.length)return;
      for(const n of [0,1])$("#pick"+n).onchange=()=>{
        const mail=docs.find(m=>m.id===+$("#pick"+n).value);
        const target=$("#picked"+n);
        target.innerHTML=mail?`<button class="full">#${mail.id} · ${esc(mail.date)} · 원문 열기<small>${esc(mail.files)}</small></button>`:"";
        if(mail)target.querySelector("button").onclick=()=>openMail(null,mail.id);
      };
    }
    let lastProject=null;
    function draw(limit=30) {
      const pid=+$("#aProject").value, type=$("#aType").value, query=$("#aQuery").value.trim().toLowerCase();
      const scoped=mails.filter(m=>!pid||m.projects.includes(pid));
      if(lastProject!==pid){compare(scoped);lastProject=pid;}
      const ids=new Set(scoped.map(m=>m.id));
      const work=jobs.filter(j=>ids.has(j.mid));
      $("#aJobs").innerHTML=`<h5>미결 업무 ${work.length}건</h5>`+work.map(j=>`
        <button class="full" data-mid="${j.mid}"><b>${j.kind==="wait"?"회신 대기":"내 약속"} · ${esc(j.due||"기한 없음")}</b>
        ${j.evidence?"답변 후보 있음":j.urgent?"확인 필요":""} ${j.state==="new"?"(미확정)":""}<br>${esc(j.line)}</button>
        ${j.evidence?`<button data-mid="${j.evidence}">답변 후보 열기</button>`:""}`).join("");
      const rows=scoped.filter(m=>(type==="전체"||type===(m.sent?"보낸":"받은")||m.tags.includes(type)||(type==="첨부 있음"&&m.files)) &&
        [m.subject,m.files,...m.matches.map(a=>a[0])].join(" ").toLowerCase().includes(query));
      $("#aCount").textContent=rows.length+"통";
      $("#aMails").innerHTML=rows.slice(0,limit).map(m=>`
        <button class="full" data-mid="${m.id}"><small>${esc(m.date)} · ${m.sent?"보낸":"받은"} · ${esc(m.tags.join(" · "))}</small>
        ${esc(m.subject)}<small>${esc(m.matches.map(a=>a[0]+(a[1]==="주소"?"":" (이름 추정)")).join(", "))}</small>
        ${m.files?`<small>📎 ${esc(m.files)}</small>`:""}</button>`).join("")+
        (rows.length>limit?'<button id="aMore">30통 더 보기</button>':"");
      if($("#aMore")) $("#aMore").onclick=()=>draw(limit+30);
      $("#acct").querySelectorAll("[data-mid]").forEach(el=>el.onclick=()=>openMail(null,+el.dataset.mid));
    }
    $("#aQuery").oninput=$("#aProject").onchange=$("#aType").onchange=()=>draw();
    draw();
  }
  return {list,cancel};
})();

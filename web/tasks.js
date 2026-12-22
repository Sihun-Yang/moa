window.MoaTasks = (() => {
  const node = (root, sel) => root.querySelector(sel);
  function modal(title, html) {
    const d = document.createElement("dialog");
    d.className = "moa-tasks";
    d.innerHTML = `<div class="mt-head"><strong>${esc(title)}</strong><button class="chip" aria-label="닫기">닫기</button></div>
      <div class="mt-content">${html}</div><div role="alert"></div>`;
    node(d,"button").onclick = () => d.close();
    d.onclose = () => d.remove();
    document.body.appendChild(d);
    d.showModal();
    return d;
  }
  const error = (d,e) => node(d,"[role=alert]").textContent = e.message || "다시 시도해 주세요.";
  const active = j => ["active","new"].includes(j.state);
  const button = (label, attr, main=false) => `<button type="button" class="chip${main?" primary":""}" ${attr}>${esc(label)}</button>`;
  const link = (id, label) => id ? button(label,`data-mail="${+id}"`) : "원문 없음";
  function card(j) {
    const closed = !active(j);
    return `<article data-job="${j.id}">
      <div class="mt-row"><b>${j.kind==="wait"?"회신 대기":"내 약속"}</b>
      <span class="${j.urgent&&!j.evidence?"mt-urgent":""}">${esc(j.due || "기한 미정")} · ${j.age}일 경과(주말 제외)</span>
      <span>${({new:"추정",active:"확인됨",done:"완료",skip:"제외"})[j.state]}</span></div>
      <p>${esc(j.line)}</p><small>${esc((j.received||"").slice(0,10))} · ${esc(j.subject)} · ${esc(j.recipients)}</small>
      <div class="mt-row">${link(j.mid,"원문")}
      ${j.evidence?link(j.evidence,j.kind!=="wait"?"후속 발송 확인":j.evidence_by==="other"?"다른 담당자 답변 보기":j.evidence_by==="similar"?"제목 비슷한 답변 보기":"답변 후보 보기"):""}
      ${j.evidence&&!closed?button("관련 없음",`data-unrelated="${+j.evidence}"`):""}
      ${closed?button("되돌리기",'data-state="active"'):`<input type="date" aria-label="기한" value="${esc(j.due)}">
      ${button(j.state==="new"?"확인·저장":"기한 저장","data-due")}
      ${button("완료",'data-state="done"',true)}${button("제외",'data-state="skip"')}`}</div></article>`;
  }
  function project(p, items) {
    const related = items.filter(j => active(j) && (p.mails.some(m => m.id===j.mid) || (j.subject||"").toLowerCase().includes(p.keyword.toLowerCase())));
    return `<article><div class="mt-row"><b>${esc(p.name)}</b><small>${esc(p.keyword)} · 미결 ${related.length}건</small>
      ${button("수정",`data-edit="${p.id}"`)}${button("삭제",`data-forget="${p.id}"`)}</div>
      <p>${esc(p.note || "진행 메모 없음")}</p>
      <details><summary>미결 업무와 최근 관련 메일 ${p.mails.length}통</summary>
      ${related.map(card).join("")}
      ${p.mails.map(m=>`<div class="mt-row">${link(m.id,(m.received||"").slice(0,10))} ${m.folder_kind==="sent"?"보냄":"받음"} · ${esc(m.subject)} <small>${esc(m.attach_names)}</small></div>`).join("")}</details></article>`;
  }
  function form(title, fields, save) {
    const d = modal(title, `<form>${fields}<button class="chip primary">저장</button></form>`);
    node(d,"form").onsubmit = async e => {
      e.preventDefault();
      const submit = node(d,"form button");
      submit.disabled = true;
      try { await save(Object.fromEntries(new FormData(e.target))); d.close(); }
      catch(err) { error(d,err); submit.disabled = false; }
    };
  }
  function add(m) {
    form("업무로 추가", `<label>구분<select name="kind"><option value="promise">내 약속</option><option value="wait">회신 대기</option></select></label>
      <label>내용<input name="line" maxlength="500" value="${esc(m.subject)}" required></label>
      <label>기한 (선택)<input type="date" name="due"></label>`, async fields=>{
        await api("/api/tasks",{op:"add",mid:m.id,...fields}); toast("업무판에 추가했어요.");
      });
  }
  function dayView(items, day) {
    const due=items.filter(j=>j.urgent&&!j.evidence);
    const review=items.filter(j=>j.evidence);
    const later=items.filter(j=>!j.urgent&&!j.evidence);
    const events=day?.events||[];
    const schedule=events.map((e,i)=>`<article>
      <b class="day-time">${e.allday?"종일":esc(e.start.slice(11))+" – "+esc(e.end.slice(11))}</b><b>${esc(e.title)}</b>
      ${e.changed?.length?`<span class="mt-urgent">${esc(e.changed.join("·"))} 변경</span>`:""}
      <small>${esc(e.where)}</small>
      <details ${i===0?"open":""}><summary>준비 자료 후보 ${e.related.length}통</summary>
      ${e.related.map(r=>`<div class="mt-row">${link(r.id,r.received.slice(0,10))}<small>${esc(r.subject)}<br>${esc(r.attach_names)} · 일치한 말 ${esc(r.why.join(", "))}</small></div>`).join("")||"공통 키워드가 있는 메일이 없어요."}
      </details></article>`).join("") + ((day?.removed||[]).length?`<article><b class="mt-urgent">취소되었거나 다른 날로 옮겨진 것 같은 일정</b>
      ${day.removed.map(e=>`<div class="mt-row"><span class="day-time">${esc(e.start.slice(11))}</span>${esc(e.title)} <small>${esc(e.where)}</small></div>`).join("")}
      <small>오늘 앞서 업무판에서 본 뒤 아웃룩 달력에서 빠졌어요. 아웃룩 달력에서 확인해 주세요.</small></article>`:"")
      + (events.length?"":`<p>오늘 남은 일정이 없어요. 회의 안내 메일이 오면 모아가 날짜·시각을 읽어 아웃룩 달력에 자동으로 넣고(설정 '회의 자동 등록'), 대화창에 "다음 주 화요일 2시 품질회의 잡아줘"처럼 말해도 넣어요. 넣은 일정은 여기와 15분 전 알림에 나와요.</p>`);
    // 일정 칸은 늘 보인다(모아가 메일·대화에서 일정을 넣어 주는 곳). 읽는 중에는 '…'.
    const showSchedule=true;
    const sections=[["기한·회신 확인",due.length,due.map(card).join(""),0],
      ...(showSchedule?[["남은 일정",!day?"…":day.errorCalendar?"확인 필요":events.length,
        !day?"일정을 읽고 있어요…":day.errorCalendar?"일정을 읽지 못했어요. 아웃룩 연결 후 새로고침해 주세요.":schedule,1]]:[]),
      ["후속 메일 검토",review.length,review.map(card).join(""),2]];
    return `<div class="day-grid" style="grid-template-columns:repeat(${sections.length},1fr)">${sections.map(([label,count,,id])=>`<button type="button" data-section="${id}">${label}<b>${count}</b></button>`).join("")}</div>
      <small>후속 메일이 있으면 기한이 지났어도 후속 메일 검토에만 표시해요.${showSchedule?" 준비 자료는 제목·첨부 이름 기준 후보예요.":""}</small>
      ${sections.map(([label,count,body,id])=>`<section class="day-group" data-group="${id}"><b>${label}</b>${body||"<p>해당 항목이 없어요.</p>"}</section>`).join("")}
      <details><summary>기한이 남았거나 정해지지 않은 일 ${later.length}건</summary>${later.map(card).join("")}</details>`;
  }
  async function open(mode) {
    const d = modal("업무판", "메일을 확인하고 있어요…");
    const box = node(d,".mt-content");
    let tab=mode==="today"||new URLSearchParams(globalThis.location?.search).has("tasks")?5:0, data, day, saving=false, generation=0;
    async function schedule() {
      const token=++generation;
      let result;
      try {result=await api("/api/day");} catch {result={errorCalendar:true};}
      if(token!==generation)return;
      day=result;
      if(tab===5 && d.open && data) {   // 일정 칸이 생기거나 없어질 수 있으니 통째로 다시 그린다
        const top=box.scrollTop;
        render();
        box.scrollTop=top;
      }
    }
    async function load(body={op:"list"}) {
      if (saving) return;
      saving=true;
      try {
        data=await api("/api/tasks",body);
        node(d,"[role=alert]").textContent="";
        render();
        if(tab===5 && body.op==="list")schedule();
      } finally { saving=false; }
    }
    function render() {
      const items=data.items.filter(active);
      const groups=[items,items.filter(j=>j.kind==="promise"),items.filter(j=>j.kind==="wait"),data.projects,data.items.filter(j=>!active(j))];
      box.innerHTML=`<div class="mt-row">${button("오늘",'data-tab="5"',tab===5)}${["미결","내 약속","회신 대기","프로젝트","완료·제외"].map((s,i)=>button(s+" "+groups[i].length,`data-tab="${i}"`,tab===i)).join("")}
        ${button("새로고침","data-reload")}</div>
        <small>${tab===3?"제목 또는 첨부 이름에 검색어가 포함된 최근 50통을 연결해요.":"최근 30일 보낸 메일에서 찾아요. 추정 항목은 원문을 확인하세요. 답변 후보가 있어도 직접 완료해야 해요."}</small>
        ${tab===3?button("＋ 프로젝트 추가","data-new",true):""}
        <section>${tab===5?dayView(items,day):groups[tab].map(j=>tab===3?project(j,data.items):card(j)).join("")||"<p>아직 항목이 없어요.</p>"}</section>`;
    }
    box.onclick = async ev=>{
      const b=ev.target.closest("button");
      if(!b || saving)return;
      const a=b.dataset, job=b.closest("[data-job]"), id=Number(job?.dataset.job);
      try {
        if("mail" in a){ d.close(); await openMail(+a.mail); }
        else if("tab" in a){ tab=+a.tab; render(); if(tab===5)schedule(); }
        else if("section" in a)node(box,`[data-group="${a.section}"]`).scrollIntoView({block:"start"});
        else if("reload" in a)await load();
        else if("state" in a)await load({op:"state",id,state:a.state});
        else if("unrelated" in a)await load({op:"unrelated",id,mid:+a.unrelated});
        else if("due" in a)await load({op:"due",id,due:node(job,"input").value});
        else if("forget" in a){
          const ask=modal("프로젝트 삭제", "메모와 검색 조건만 지워요. 메일과 업무는 유지돼요. "+button("삭제","data-ok"));
          node(ask,"[data-ok]").onclick=async()=>{ask.close();try{await load({op:"forget",id:+a.forget});}catch(e){error(d,e);}};
        } else if("new" in a || "edit" in a){
          const p=data.projects.find(p=>p.id===+a.edit)||{};
          form("프로젝트 기억", `<label>프로젝트 이름<input name="name" maxlength="80" value="${esc(p.name)}" required></label>
            <label>제목·첨부 이름에서 찾을 공통 문구<input name="keyword" maxlength="100" value="${esc(p.keyword)}" required></label>
            <label>진행 상황 · 결정사항 · 다음 할 일<textarea name="note" maxlength="5000" rows="6">${esc(p.note)}</textarea></label>`,
            fields=>load({op:"project",id:p.id,...fields}));
        }
      }catch(e){error(d,e);}
    };
    try { await load(); } catch(e){box.textContent="업무판을 열 수 없어요.";error(d,e);}
  }
  async function review(params) {
    const r=await api("/api/preflight",params);
    const d=modal("아웃룩에 넘기기 전 확인",`<b>${esc(r.subject)}</b><p>원문 발신자 · ${esc(r.target)}</p>
      ${r.warnings.map(w=>`<p class="mt-urgent">${esc(w)}</p>`).join("")||"<p>기본 검사에서 발견된 주의사항이 없어요.</p>"}
      <small>아웃룩에서 실제 받는 사람, 첨부파일과 답변 누락을 확인하세요. 자동 발송되지 않아요.</small>
      <p class="mt-preview">${esc(params.draft)}</p>
      <div class="mt-row">${button("돌아가기","data-back")}${button("확인하고 답장 창 열기","data-ok",true)}</div>`);
    node(d,"[data-back]").onclick=()=>d.close();
    node(d,"[data-ok]").onclick=()=>d.close("ok");
    const ok=await new Promise(resolve=>d.addEventListener("close",()=>resolve(d.returnValue==="ok"),{once:true}));
    if(ok)await api("/api/reply",{...params,reviewed:true});
    return ok;
  }
  return {open,add,review};
})();

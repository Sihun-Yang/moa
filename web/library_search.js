(() => {
  const el = id => document.getElementById("lib"+id);
  const box=el("Box"), area=el("Results"), query=el("Query");
  const labels={docs:"문서",mails:"메일",meetings:"회의록"};
  const call=(op,args={})=>api("/api/library-search",{op,...args});
  let timer, generation=0, stateGeneration=0, hits, terms=[], tab="all", searched="";
  const error=e=>el("Error").textContent=e?.message||"";
  const empty=s=>area.innerHTML='<div class="libEmpty">'+esc(s)+'</div>';
  function intro(){
    hits=null;
    empty("메일 본문·첨부 이름, 저장한 회의록·메모, 지정한 폴더의 파일명·본문을 함께 찾아요.");
  }
  function mark(s){
    const str=String(s||"");
    const low=str.toLowerCase();
    let at=0, rendered="";
    while(at<str.length){
      let start=-1,len=0;
      for(const term of terms){
        const pos=low.indexOf(term,at);
        if(pos>=0&&(start<0||pos<start)){start=pos;len=term.length;}
      }
      if(start<0)break;
      rendered+=esc(str.slice(at,start))+"<mark>"+esc(str.slice(start,start+len))+"</mark>";
      at=start+len;
    }
    return rendered+esc(str.slice(at));
  }
  function render(){
    const groups=Object.keys(labels);
    const options=["all",...groups];
    const count=key=>key==="all"?"전체":labels[key]+" "+(hits[key].length>100?"100+":hits[key].length);
    const rows=groups.filter(k=>tab==="all"||tab===k)
      .flatMap(k=>hits[k].slice(0,100).map(r=>({...r,kind:k})))
      .sort((a,b)=>String(b.date||"").localeCompare(String(a.date||"")));
    area.innerHTML='<div class="libBar">'+options.map(k=>`<button class="chip ${k===tab?"active":""}" data-tab="${k}">${count(k)}</button>`).join("")+
      '<small>최신순 · 종류별 최대 100건</small></div>'+
      (rows.map((r,i)=>`<button class="libHit" data-hit="${i}">
      <small>${labels[r.kind]} · ${esc(String(r.date||"").slice(0,16))} ${esc(r.sender||"")} ${esc(r.notice||"")}</small>
      <strong>${mark(r.title)}</strong>${mark(r.snippet)}
      <small>${r.kind==="docs"?esc(r.path):r.files?"📎 "+mark(r.files):""}</small></button>`).join("")||
      '<div class="libEmpty">일치하는 자료가 없어요. 검색어를 줄이거나 변경 파일을 갱신하세요.</div>');
    area.scrollTop=0;
    area.querySelectorAll("[data-tab]").forEach(b=>b.onclick=()=>{tab=b.dataset.tab;render();});
    area.querySelectorAll("[data-hit]").forEach(b=>b.onclick=async()=>{
      const r=rows[+b.dataset.hit],seq=++generation;
      error();
      try{
        if(r.kind==="mails"){box.close();await openMail(r.id);return;}
        if(r.kind==="docs"){await call("open",{id:r.id,path:r.path});return;}
        const m=await call("meeting",{id:r.id});
        if(seq!==generation)return;
        area.innerHTML='<button class="chip" id="libBack">‹ 결과로</button><h3>'+mark(m.title)+'</h3><pre>'+mark(m.text||"저장한 회의록이나 메모가 없어요.")+'</pre>';
        el("Back").onclick=render;
        area.scrollTop=0;
      }catch(e){if(!box.open)box.showModal();error(e);}
    });
  }
  async function search(){
    const q=query.value.trim(), seq=++generation;
    if(!q){intro();return;}
    error();empty("찾는 중…");
    try{
      const data=await call("search",{q});
      if(seq!==generation)return;
      hits=data;searched=q;tab="all";
      terms=(q.toLowerCase().match(/"[^"]+"|\S+/g)||[]).map(w=>w.replace(/^"|"$/g,"")).filter(Boolean);
      render();
    }catch(e){if(seq===generation){error(e);intro();}}
  }
  function status(s){
    const roots=s.roots, paths=[...roots,...s.excluded];
    const when=s.last?new Date(s.last*1000).toLocaleString("ko-KR"):"갱신 필요";
    el("State").textContent=s.running?`문서 확인 중 · ${s.seen}개 확인 · ${s.changed}개 반영`:
      roots.length?`문서 ${s.count}개 · 일부만 읽음 ${s.limited}개 · 접근 불가 ${s.skipped}곳 · ${when}`:"문서 폴더 미등록 · 메일과 회의록은 바로 검색 가능";
    if(s.error)el("Error").textContent=s.error;
    el("Refresh").disabled=!roots.length;
    el("Refresh").textContent=s.running?"갱신 중지":"변경 파일 갱신";
    el("Refresh").onclick=()=>update(s.running?"stop":"refresh");
    for(const id of ["Add","Exclude","Browse"])el(id).disabled=s.running;
    el("Folders").innerHTML=paths.map((p,i)=>`<div class="libBar"><small style="flex:1">${i<roots.length?"검색":"제외"} · ${esc(p)}</small>
      <button class="chip" data-remove="${i}" ${s.running?"disabled":""}>${i<roots.length?"목록에서 빼기":"제외 해제"}</button></div>`).join("");
    el("Folders").querySelectorAll("[data-remove]").forEach(b=>b.onclick=()=>update("remove",paths[+b.dataset.remove]));
  }
  async function update(op,path,watch=false){
    clearTimeout(timer);
    const seq=++stateGeneration;
    if(!watch)error();
    try{
      const state=await call(op,{path});
      if(seq!==stateGeneration||!box.open)return;
      status(state);
      if(path){el("Path").value="";generation++;intro();}
      if(state.running)timer=setTimeout(()=>update("status",undefined,true),850);
      else if((watch||op==="refresh")&&query.value.trim())search();
    }catch(e){if(seq===stateGeneration)error(e);}
  }
  el("Open").onclick=()=>{
    box.showModal();query.focus();
    update("status");
    if(searched&&query.value.trim())search();else intro();
  };
  el("Close").onclick=()=>box.close();
  box.onclose=()=>{generation++;stateGeneration++;clearTimeout(timer);};
  el("Form").onsubmit=e=>{e.preventDefault();search();};
  el("Browse").onclick=async()=>{
    try{
      const picker=window.pywebview?.api;
      if(!picker?.choose_search_folder)throw Error("브라우저에서는 폴더 경로를 직접 붙여넣어 주세요.");
      const path=await picker.choose_search_folder();
      if(path)el("Path").value=path;
    }catch(e){error(e);}
  };
  for(const [id,op] of [["Add","add"],["Exclude","exclude"]]){
    el(id).onclick=()=>{
      const path=el("Path").value.trim();
      if(!path){error(Error("폴더를 먼저 선택해 주세요."));return;}
      update(op,path);
    };
  }
  el("Refresh").onclick=()=>update("refresh");
})();

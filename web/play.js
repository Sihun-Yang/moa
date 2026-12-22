// 모아 귀여움 + 놀기 (widget.html 다음에 읽힘: $, say, home, jump, LS, esc, api, py, info, sayLock 를 같이 씀)
(() => {
const headMoa = $("#moa");
const moas = () => document.querySelectorAll("#moa,#moaMini");
const pick = a => a[Math.floor(Math.random() * a.length)];
// 표정 20가지: happy squint love star shiny cat wink bleh kiss smug shy wow sweat hmm pout cry dizzy yawn sleep
const FACE_NAMES = ["happy", "squint", "love", "star", "shiny", "cat", "wink", "bleh", "kiss", "smug", "shy", "wow", "sweat", "hmm", "pout", "cry", "dizzy", "yawn", "sleep"];

// ───────── 표정·몸짓·효과 ─────────
let faceTimer;
function face(f, ms = 1800) {
  moas().forEach(m => { if (f) m.dataset.face = f; else delete m.dataset.face; });
  clearTimeout(faceTimer);
  if (f && ms) faceTimer = setTimeout(() => face(document.body.classList.contains("sleepy") ? "sleep" : null, 0), ms);
}
function anim(c) { moas().forEach(m => { m.classList.remove(c); void m.offsetWidth; m.classList.add(c); setTimeout(() => m.classList.remove(c), 1000); }); }
function burst(chars, n = 6, el = headMoa) {
  const r = el.getBoundingClientRect(), layer = $("#fxl");
  for (let i = 0; i < n; i++) setTimeout(() => {
    const s = document.createElement("span");
    s.textContent = Array.isArray(chars) ? pick(chars) : chars;
    s.style.left = (r.left + r.width * (.15 + .7 * Math.random())) + "px";
    s.style.top = (r.top + r.height * (.1 + .3 * Math.random())) + "px";
    s.style.setProperty("--dx", (Math.random() * 60 - 30) + "px");
    s.style.fontSize = (13 + Math.random() * 8) + "px";
    layer.appendChild(s); setTimeout(() => s.remove(), 1400);
  }, i * 90);
}
// 알림 말풍선(중요)이 떠 있을 땐 덮어쓰지 않음
let talkTimer;
function talk(html, ms = 3500, actions = []) {
  if (Date.now() < sayLock) return false;
  say(html, "", actions);
  clearTimeout(talkTimer);
  talkTimer = setTimeout(() => { if (Date.now() > sayLock && !document.querySelector("#open.playMode")) home(); }, ms);
  return true;
}

// AI 가 생각하는 동안 갸웃
const _think = window.think;
window.think = function (on) { _think(on); if (on) face("hmm", 0); else if (headMoa.dataset.face === "hmm") face(pick(["happy", "wink", "smug"]), 1500); };
// 새 메일·일정 알림 때 깜짝 놀라는 얼굴
const _jump = window.jump;
window.jump = function () { _jump(); wake(true); face("wow", 1200); };

// ───────── 별사탕·레벨 (서버 mailbot/game.py) ─────────
let G = null, earnQ = Promise.resolve();
function earn(reason, amount) {
  earnQ = earnQ.then(async () => {
    try {
      const r = await api("/api/game/earn", {reason, amount: amount || 0});
      const got = r.earned || 0; G = r; Game.paint();
      if (got > 0) coinPop(`+${got}🍬 · +${r.xp_gain}XP`);
      if (r.level_up) levelUp(r);
    } catch (e) {}
  });
  return earnQ;
}
function coinPop(t) {
  const el = document.querySelector("#coinChip") && document.querySelector("#open.playMode") ? $("#coinChip") : headMoa;
  const r = el.getBoundingClientRect(), s = document.createElement("span");
  s.textContent = t; s.style.cssText = `left:${r.left + r.width / 2 - 14}px;top:${r.top}px;font-size:12px;font-weight:800;color:var(--accent);--dx:0px`;
  $("#fxl").appendChild(s); setTimeout(() => s.remove(), 1400);
}
function levelUp(r) {
  setTimeout(() => {
    face("star", 3200); anim("spin"); burst(["🎉", "✨", "💗", "⭐"], 16);
    const unlocked = (Game.shop?.items || []).filter(i => i.lv === r.lv && !r.owned.includes(i.id)).map(i => i.name);
    if (unlocked.length>4) unlocked.splice(3,unlocked.length-3,"외 "+(unlocked.length-3)+"종");
    say(`🎉 <b>Lv.${r.lv} ${esc(r.title)}</b>이(가) 됐어요!${unlocked.length ? `<br>상점에 새 물건: ${unlocked.map(esc).join(", ")}` : ""}`, "mail",
      [{label: "🛍 상점 보기", primary: true, run: () => { open(); tab("shop"); }}], 12000);
  }, 500);
}
const Game = {
  shop: null,
  async boot() {
    try { [G, this.shop] = await Promise.all([api("/api/game"), fetch("/shop.json").then(r => r.json())]); } catch (e) { return; }
    if (!G.migrated) {   // 예전 위젯 안 친해진 정도 → 별사탕으로 옮기기 (한 번)
      const old = Math.round(LS.get("love", 0) * 3); await earn("migrate", old);
    }
    if (G.earned) setTimeout(() => { coinPop(`+${G.earned} 🍬`); talk(`☀️ 출석 도장 쾅! 별사탕 <b>${G.earned}개</b>${G.streak > 1 ? ` (${G.streak}일 연속)` : ""}`, 5000); }, 2500);
    this.wear(G.equip);
    this.paint();
    setInterval(() => earn("time"), 5 * 60 * 1000);   // 5분마다 (자리에 있을 때만 서버가 줌)
  },
  async reload() { try { G = await api("/api/game"); this.paint(); } catch (e) {} },
  wear(equip, preview) {
    window.MOA_EQUIP = equip;
    const keep = headMoa.dataset.face;
    $("#moa").innerHTML = moaSvg("g1"); if (keep) headMoa.dataset.face = keep;
    if (!preview && $("#moaMini")) $("#moaMini").innerHTML=moaSvg("g2");
    if (!preview) renderFaces();
  },
  paint() {
    if (!G || !$("#lvName")) return;
    $("#lvName").textContent = `Lv.${G.lv} ${G.title}`;
    $("#lvBar").style.width = (G.lv_have / G.lv_need * 100) + "%";
    $("#lvBar").parentElement.title = `다음 레벨까지 ${G.lv_need - G.lv_have}`;
    $("#coinChip").textContent = `🍬 ${G.coins}`;
    $("#lvName").textContent += ` · ${G.lv_have}/${G.lv_need} XP`;
    if (curTab === "draw") paintDraw();
    if (curTab === "shop") paintShop(); else if (curTab === "closet") paintCloset(); else if (curTab === "stats") paintStats();
  },
};
window.Game = Game;

// 접은 캐릭터용 표정 그림 만들기 (꾸민 모습 그대로)
const gestures = {
  cookie:"shiny", bite:"squint", puff:"cat", munch:"happy",
  hide:"squint", peekOne:"wink", taDa:"star", grin:"happy", snuggle:"squint",
  post:"shiny", postWink:"wink", left1:"wow", left2:"squint", left3:"bleh",
  right1:"wow", right2:"squint", right3:"bleh",
  left1b:"wow", right1b:"wow", left2b:"squint", right2b:"squint"
};
for (let x=0;x<3;x++) for (let y=0;y<3;y++) gestures["look"+x+y]="shiny";
const jobs = {study:["hmm","shiny"], typing:["shiny","happy"], minutes:["hmm","shiny"],
  alarm:["wow","sweat"], parcel:["squint","sweat"], clock:["wow","wink"],
  coffee:["sleep","happy"], bag:["shy","wink"]};
for (const [name, faces] of Object.entries(jobs)) faces.forEach((f,i)=>gestures[name+i]=f);
function workArt(name, i, paw) {
  const hands = paw(29,95-i*4,-18,.74)+paw(91,91+i*4,18,.74);
  const pair = (art,fill="#fffaf1") => `<g stroke="#483566" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round" fill="${fill}">${art}</g>`;
  switch(name) {
    case "study":
      return pair('<circle cx="46" cy="62" r="12"/><circle cx="74" cy="62" r="12"/><path d="M58 61h4M34 60l-12-5M86 60l12-5"/>',"none")+
        pair(`<path d="M27 82Q43 77 60 85Q77 77 93 82V108Q78 104 60 112Q42 104 27 108Z" fill="#6dd6c0"/>
        <path d="M30 79Q46 75 60 83Q74 75 90 79V104Q75 101 60 108Q45 101 30 104Z"/>
        <path d="M60 83v25M36 87l16 2m-16 5 16 2m16-7 16-2m-16 9 16-2" stroke="#ab93ca"/>
        <path d="M60 84L${i?44:76} 72v24L60 107Z" fill="#fff1c4"/>`)+hands;
    case "typing":
      return hands+pair(`<path d="M25 108H95L91 113H29Z" fill="#e1dbff"/>
        <path d="M35 108L30 83Q30 79 34 79H86Q90 79 90 83L85 108Z" fill="#9585e8"/>
        <path d="M60 101C43 91 57 83 60 91C63 83 77 91 60 101" stroke="none" fill="#fff4ef"/>
        <path d="${i?'M20 74l-6-3m10-2-2-6':'M100 74l6-3m-10-2 2-6'}" stroke="#ffad37"/>`);
    case "minutes":
      return pair(`<rect x="35" y="80" width="49" height="33" rx="4"/><path d="M43 89h28m-28 7h22m-22 7h${i?24:13}" stroke="#89a5d3"/>
        <g transform="translate(${i?68:56} 104) rotate(34)"><path d="M0 0L-4-8V-34h8v26Z" fill="#ffd26e"/><path d="M-4-26h8v-8h-8Z" fill="#ff92aa"/></g>`)+paw(34,98,-6,.8)+paw(i?80:69,89,12,.77);
    case "alarm":
      return pair(`<g transform="translate(0 ${i?2:0})"><path d="M46 26V15a14 14 0 0 1 28 0v11Z" fill="${i?'#ff384f':'#ff9194'}"/>
        <path d="M52 14q1-6 6-7" stroke="#fff"/><rect x="41" y="23" width="38" height="7" rx="3" fill="#534079"/>
        <path d="M36 12l-7-5m6 13-10 1m59-9 7-5m-6 13 10 1" stroke="#ff724f" stroke-width="${i?4:2}"/></g>`)+paw(22,83,-35,.9)+paw(98,83,35,.9);
    case "parcel":
      return pair('<path d="M24 84L37 74H83L96 84V112H24Z" fill="#df9459"/><path d="M24 84H96L83 74H37Z" fill="#ffce8d"/><path d="M53 84L56 74H64L67 84V98L60 95L53 98Z" fill="#fff1c6"/><rect x="73" y="94" width="15" height="10" rx="2"/>')+hands;
    case "clock":
      return pair(`<g transform="rotate(${i?12:-12} 85 80)"><circle cx="72" cy="61" r="8" fill="#ffac61"/><circle cx="98" cy="61" r="8" fill="#ffac61"/><circle cx="85" cy="81" r="21" fill="#ffb578"/><circle cx="85" cy="81" r="16"/><path d="M85 70V81L94 85" fill="none" stroke-width="3"/></g>`)+paw(70,98,-15,.8);
    case "coffee":
      return pair(`<path d="M77 88c19-4 17 17-1 14"/><path d="M39 84h41l-4 23q-16 8-33 0Z" fill="#9ce5d8"/><ellipse cx="59" cy="84" rx="20" ry="4" fill="#914e42"/><path d="M54 95q5 ${i?10:6} 12 0" fill="none"/><path d="M84 76q${i?10:-10}-6 0-14" stroke="#fff" fill="none"/>`)+paw(40,99,0,.77)+paw(79,100,0,.77);
    case "bag":
      return pair('<rect x="77" y="70" width="19" height="16" rx="6" fill="none"/><rect x="61" y="79" width="50" height="31" rx="6" fill="#bd7354"/><path d="M62 86Q85 101 110 86" fill="#efae76"/><rect x="82" y="89" width="9" height="9" rx="2" fill="#ffdc76"/>')+paw(83,73,0,.7)+paw(16,i?48:58,-33,.85);
  }
}
// 몸통·볼·손을 따로 그린다. 헤드셋, 모자, 피부색은 현재 옷장 그대로.
function decorate(svg, pose) {
  const body = svg.querySelector(".moa-body");
  if (!body || !gestures[pose]) return;
  if (pose.startsWith("look")) {
    body.querySelector('.fxs [data-f="shiny"]').setAttribute("transform",
      `translate(${(+pose[4]-1)*4} ${(+pose[5]-1)*3})`);
    return;
  }
  const cheek = /^(left|right)([123])(b?)$/.exec(pose);
  if (cheek) {
    const left = cheek[1] === "left", step=+cheek[2]+(cheek[3]?.length ? .5 : 0);
    const wide=svg.getAttribute("viewBox").startsWith("-");
    const mochi=window.MOA_EQUIP?.form==="form_mochi";
    const x=mochi?109+step*7:wide?101+step*10:99+step*6;
    const side=left?0:1, skin=MoaLook.look(window.MOA_EQUIP).skin;
    body.querySelectorAll(".moa-cheek")[side].style.display="none";
    const blush=body.querySelectorAll(".mochi-blush")[side];
    if(blush)blush.style.display="none";
    const cx=x-20;
    if(mochi){
      const shape=body.querySelector(':scope > path[fill^="url("]');
      const half=(dir,pull)=> {
        const at=n=>60+(n-60)*dir;
        return pull ? `C${at(108)} 67 ${at(x)} 62 ${at(x)} 76 C${at(x)} 94 ${at(95)} 103 60 103`
          : `C${at(132)} 99 ${at(90)} 103 60 103`;
      };
      shape.setAttribute("d",`M60 24C90 24 96 43 103 57${half(1,!left)} L60 24 C30 24 24 43 17 57${half(-1,left)}Z`);
    }
    body.insertAdjacentHTML("beforeend",`<g class="moa-prop" transform="${left?"translate(120 0) scale(-1 1)":"translate(0 0)"}">
      ${mochi?"":`<path d="M82 65C97 63 ${x} 68 ${x} 77S95 99 77 92Q88 83 82 65" fill="${skin[1]}"/>`}
      <ellipse cx="${cx}" cy="77" rx="${8+step*2.5}" ry="8" fill="#ff9dbc"/>
      <ellipse cx="${cx+3}" cy="75" rx="3" ry="1.5" fill="#fff5fa"/>
    </g>`);
    body.querySelector(".fxs").setAttribute("transform", `translate(${(left?-1:1)*step*1.5} 1)`);
    return;
  }
  const paw = (x,y,a,r=1) => `<g transform="translate(${x} ${y}) rotate(${a}) scale(${r})">
    <path d="M-10 2 Q-13-5-8-7 Q-6-12-1-9 Q4-13 7-8 Q13-7 10 2 Q9 10 0 10 Q-8 10-10 2Z" fill="#fff7f6" stroke="#584477" stroke-width="1.8"/>
    <ellipse cy="2" rx="4.6" ry="3.5" fill="#ff9db8"/>
    <g fill="#ffaec0"><circle cx="-5" cy="-3" r="1.5"/><circle cy="-5" r="1.7"/><circle cx="5" cy="-3" r="1.5"/></g></g>`;
  const sparkle = '<path d="M16 22l2 6 6 2-6 2-2 6-2-6-6-2 6-2zM102 17l1.5 5 5 1.5-5 1.5-1.5 5-1.5-5-5-1.5 5-1.5z" fill="#ffe37b" stroke="#ffaf42"/>';
  let art;
  if (jobs[pose.slice(0,-1)]) {
    art = workArt(pose.slice(0,-1),Number(pose.slice(-1)),paw);
  } else if (pose === "cookie" || pose === "bite") {
    const biting = pose === "bite";
    const rim = biting ? "M-16 0 A16 16 0 0 1 -9-13 Q-9-7-3-10 Q0-4 5-9 Q11-6 12-11 A16 16 0 1 1 -16 0Z"
                       : "M-16 0 A16 16 0 1 1 16 0 A16 16 0 1 1 -16 0Z";
    art = `<g transform="translate(60 ${biting?88:96}) rotate(${biting?10:-8})">
      <path d="${rim}" fill="#e2964d" stroke="#63364d" stroke-width="2.5"/>
      <path d="${rim}" transform="translate(0 -1.5) scale(.91)" fill="#ffce7e"/>
      <g fill="#86402a"><circle cx="-9" cy="-2" r="2.6"/><circle cx="6" cy="5" r="3"/>
      <circle cx="9" cy="-4" r="2"/><circle cx="-4" cy="8" r="2"/><circle cy="-3" r="2.2"/></g>
      ${paw(-16,3,-22,.78)}${paw(16,3,22,.78)}</g>`;
  } else if (pose === "puff" || pose === "munch") {
    const shape = body.querySelector(':scope > path[fill^="url("]');
    const d = pose==="puff"?10:5;
    if (shape) shape.setAttribute("d", `M60 18 C88 18 104 40 104 64
      C${104+d} 70 ${104+d} 92 87 96 Q60 112 33 96 C${16-d} 92 ${16-d} 70 16 64 C16 40 32 18 60 18Z`);
    body.querySelectorAll(".moa-cheek").forEach((el,i)=>{
      el.setAttribute("cx",i?91:29);el.setAttribute("rx",10);el.setAttribute("ry",6);
    });
    art = '<g fill="#ffcb68" stroke="#9e562f"><circle cx="74" cy="81" r="2.5"/><circle cx="78" cy="85" r="1.5"/></g>' +
          paw(30,91,25,.74)+paw(90,91,-25,.74);
  } else if (pose === "hide" || pose === "peekOne") {
    art = paw(46,pose==="hide"?62:81,-18,1.15) + paw(74,62,18,1.15);
  } else if (pose === "post" || pose === "postWink") {
    art = `<g transform="rotate(${pose==="post"?-6:5} 60 93)">
      <rect x="36" y="79" width="48" height="30" rx="5" fill="#fff3df" stroke="#543b78" stroke-width="2.5"/>
      <path d="M38 105L60 89 82 105" fill="#ffdebd" stroke="#ecab8f" stroke-width="1.5"/>
      <path d="M37 82L57 95Q60 97 63 95L83 82" fill="#fffdf6" stroke="#a9687d" stroke-width="2"/>
      <path d="M60 99C46 90 57 86 60 91C63 86 74 90 60 99" fill="#ff507e"/>
      ${paw(35,94,-27,.77)}${paw(85,94,27,.77)}</g>`;
  } else if (pose === "taDa") art = sparkle + paw(15,48,-25) + paw(105,48,25);
  else if (pose === "snuggle") art = paw(36,84,24,.92) + paw(84,84,-24,.92);
  else art = paw(48,92,32,.86) + paw(72,92,-32,.86);
  body.insertAdjacentHTML("beforeend", '<g class="moa-prop">'+art+'</g>');
}

let reactionTimer, reactionAnim, workTimer, workPulse, workName="", busy="", meeting="", effect="", effectTimer;
function work(type, value="") {
  if(type==="busy") busy=value;
  else if(type==="meeting") meeting=value;
  else if(type==="event") {
    effect=value;
    clearTimeout(effectTimer);
    effectTimer=setTimeout(()=>{effect="";work("resume")},2450);
  }
  const name=effect||busy||meeting;
  if(name===workName)return;
  clearInterval(workTimer);clearInterval(workPulse);
  clearTimeout(reactionTimer);reactionAnim?.cancel();
  const sync=()=>py()?.work_pose?.(name)?.catch?.(()=>{});
  sync();
  workName=name;
  headMoa.querySelector(".moa-prop")?.remove();
  if(!name){face(null);return}
  const reduced=matchMedia("(prefers-reduced-motion: reduce)").matches;
  let i=0;
  const draw=()=>{
    const svg=headMoa.querySelector("svg");
    if(!svg)return;
    svg.querySelector(".moa-prop")?.remove();
    const pose=jobs[name]?name+i:name==="monday"?(i?"coffee1":"yawn"):name==="dance"?(i?"grin":"taDa"):(i?"grin":"taDa");
    face(gestures[pose]||pose,0);
    decorate(svg,pose);
    i=1-i;
  };
  draw();
  if(!reduced){
    workTimer=setInterval(draw,name==="typing"?260:name==="monday"?1150:470);
    const fast=["dance","done","alarm","clock"].includes(name);
    reactionAnim=headMoa.animate([{transform:"rotate(-4deg)"},{transform:fast?"translateY(-5px) rotate(6deg)":"rotate(3deg)"}],
        {direction:"alternate",duration:fast?280:760,iterations:Infinity,easing:"ease-in-out"});
  }
  if(!effect)workPulse=setInterval(sync,5500);
}
function react(mail=false) {
  if(workName)return;
  clearTimeout(reactionTimer);
  reactionAnim?.cancel();
  const show = pose => {
    const svg = headMoa.querySelector("svg");
    if (!svg) return;
    svg.querySelector(".moa-prop")?.remove();
    face(gestures[pose], 1050);
    decorate(svg, pose);
  };
  show(mail ? "post" : "hide");
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
    reactionAnim = headMoa.animate([
      {transform:"scale(1)"}, {transform:"translateY(3px) scale(1.07,.87)",offset:.23},
      {transform:"translateY(-6px) rotate(-9deg)",offset:.42},
      {transform:"translateY(1px) rotate(7deg)",offset:.66}, {transform:"scale(1)"}
    ],{duration:880,easing:"ease-in-out"});
  }
  reactionTimer = setTimeout(() => {
    show(mail ? "postWink" : "taDa");
    reactionTimer = setTimeout(() => headMoa.querySelector(".moa-prop")?.remove(), 920);
  }, mail ? 680 : 315);
}
let facesJob = 0;
async function renderFaces() {
  const job = ++facesJob;
  await new Promise(r => setTimeout(r, 300));
  if (job !== facesJob || !py()) return;
  const eq = window.MOA_EQUIP || {}, vb = MoaLook.look(eq).tall ? "-14 -28 148 150" : "0 0 120 120";
  const out = {};
  for (const f of ["default", "blink", ...FACE_NAMES, ...Object.keys(gestures)]) {
    out[f] = await faceToPng(f, vb, 192);
    if (job !== facesJob) return;
  }
  py().mini_faces(out);
}
function faceToPng(f, vb, size) {
  const box = document.createElement("div"); box.className = "moa";
  box.style.cssText = "position:fixed;left:-600px;top:0;width:120px;height:120px";
  box.innerHTML = moaSvg("pf" + f, {vb}); if (f !== "default") box.dataset.face = gestures[f] || f;
  decorate(box.querySelector("svg"), f);
  document.body.appendChild(box);
  box.querySelectorAll("*").forEach(e => { e.style.animation = "none"; e.style.transition = "none"; });
  const svg = box.querySelector("svg"), clone = svg.cloneNode(true);
  const src = [...svg.querySelectorAll("*")], dst = [...clone.querySelectorAll("*")];
  src.forEach((e, i) => {
    const cs = getComputedStyle(e);
    if (cs.display === "none" || e.classList.contains("moa-shadow")) { dst[i].setAttribute("data-del", "1"); return; }
    if (e.classList.contains("moa-cheek")) { dst[i].setAttribute("fill", cs.fill); dst[i].setAttribute("opacity", cs.opacity); }
  });
  clone.querySelectorAll("[data-del]").forEach(e => e.remove());
  clone.setAttribute("width", size); clone.setAttribute("height", size);
  const url = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(new XMLSerializer().serializeToString(clone));
  box.remove();
  return new Promise(res => {
    const img = new Image();
    img.onload = () => { const c = document.createElement("canvas"); c.width = c.height = size; c.getContext("2d").drawImage(img, 0, 0, size, size); res(c.toDataURL("image/png")); };
    img.onerror = () => res("");
    img.src = url;
  });
}

// ───────── 상점·옷장·기록 ─────────
let curTab = "play", previewTimer, picN = 0;
function tab(t) {
  confirmCount=0;
  curTab = t;
  document.querySelectorAll("#ptabs button").forEach(b => b.classList.toggle("on", b.dataset.t === t));
  document.querySelectorAll(".ppane").forEach(p => p.style.display = p.dataset.t === t ? "" : "none");
  if (t !== "play") { stage.classList.remove("on"); game = null; }
  Game.paint();
}
function itemCard(it, mode) {
  const own = G.owned.includes(it.id), on = G.equip[it.slot] === it.id, lock = !own && G.lv < it.lv;
  const eq = {...G.equip, [it.slot]: it.id};
  const save = window.MOA_EQUIP; window.MOA_EQUIP = eq;
  const pic = moaSvg("it" + it.id + "_" + (++picN));
  window.MOA_EQUIP = save;
  const tag = on ? '<span class="itag on">착용 중</span>' : own ? '<span class="itag">보유</span>' : it.gacha ? '<span class="itag gacha">✦ 캡슐 한정</span>' : lock ? `<span class="itag lock">🔒 Lv.${it.lv}</span>` : `<span class="itag price">🍬 ${it.price}</span>`;
  return `<button class="item-c ${on ? "on" : ""} ${lock ? "lock" : ""}" data-tier="${tier(it)}" data-it="${it.id}" title="${esc(it.desc)}"><div class="moa ipic">${pic}</div><b>${esc(it.name)}</b><small>${tier(it)}</small>${tag}</button>`;
}
function bindItems(root) {
  root.querySelectorAll("[data-it]").forEach(b => b.onclick = () => clickItem(Game.shop.items.find(i => i.id === b.dataset.it)));
}
let shopSlot = "form";
function paintShop() {
  const slots = Game.shop.slots;
  $("#shopSlots").innerHTML = Object.entries(slots).map(([k, v]) => `<button class="pill ${k === shopSlot ? "primary" : ""}" data-s="${k}">${v}</button>`).join("");
  $("#shopSlots").querySelectorAll("[data-s]").forEach(b => b.onclick = () => { shopSlot = b.dataset.s; paintShop(); });
  const items = Game.shop.items.filter(i => i.slot === shopSlot).sort((a, b) => a.lv - b.lv || a.price - b.price);
  $("#shopList").innerHTML = items.map(i => itemCard(i)).join("");
  bindItems($("#shopList"));
}
function paintCloset() {
  const owned = Game.shop.items.filter(i => G.owned.includes(i.id));
  const bySlot = Object.entries(Game.shop.slots).map(([k, v]) => {
    const its = owned.filter(i => i.slot === k);
    return its.length ? `<div class="cl-slot">${v}</div><div class="items">${its.map(i => itemCard(i)).join("")}</div>` : "";
  }).join("");
  $("#closetList").innerHTML = `<button class="pill" id="bareMoa">${G.equip.set==="off"?"기본 헤드셋 쓰기":"헤드셋 벗기"}</button> · 수집 ${owned.length}/${Game.shop.items.length}`+bySlot;
  $("#bareMoa").onclick=async()=>{
    const r=await api("/api/game/equip",{slot:"set",id:G.equip.set==="off"?null:"off"});
    if(r.ok){G=r;Game.wear(G.equip);Game.paint();}
  };
  bindItems($("#closetList"));
}
function clickItem(it) {
  if (!it || spinning) return;
  const own = G.owned.includes(it.id);
  if (own) {   // 입기 / 벗기
    const on = G.equip[it.slot] === it.id;
    api("/api/game/equip", {slot: it.slot, id: on ? null : it.id}).then(r => { G = r; Game.wear(G.equip); Game.paint();
      face(on ? "wink" : pick(["star", "shy", "smug", "love"]), 1800); anim("squish"); talk(on ? `${esc(it.name)} 벗었어요` : `${esc(it.name)} 어때요? ✨`, 3000); });
    return;
  }
  // 안 산 물건: 잠깐 입어 보기
  Game.wear({...G.equip, [it.slot]: it.id}, true); face("shiny", 0); anim("squish");
  clearTimeout(previewTimer); previewTimer = setTimeout(endPreview, 9000);
  if (it.gacha) {
    say(`👀 <b>${esc(it.name)}</b> 입어 봤어요! <span style="color:var(--sub)">${esc(it.desc)}</span><br>✦ 상점에서는 안 팔고 <b>별빛 캡슐</b>에서만 나와요`, "",
        [{label: "✦ 캡슐 보러 가기", primary: true, run: () => { endPreview(); tab("draw"); }}, {label: "벗기", run: endPreview}], 9000);
    return;
  }
  const lock = G.lv < it.lv, short = it.price - G.coins;
  say(`👀 <b>${esc(it.name)}</b> 입어 봤어요! <span style="color:var(--sub)">${esc(it.desc)}</span><br>` +
      (lock ? `🔒 <b>Lv.${it.lv}</b>부터 살 수 있어요 (지금 Lv.${G.lv})` : short > 0 ? `🍬 ${it.price}개 · <b>${short}개</b> 모자라요` : `🍬 <b>${it.price}개</b>면 살 수 있어요`), "",
      lock || short > 0 ? [{label: "벗기", run: endPreview}] :
      [{label: `🍬 ${it.price} 사기`, primary: true, run: () => buy(it)}, {label: "그만 보기", run: endPreview}], 9000);
}
function endPreview() { clearTimeout(previewTimer); Game.wear(G.equip, true); face(null); sayLock = 0; if (document.querySelector("#open.playMode")) say("🛍 다른 것도 구경해 볼까요?"); }
async function buy(it) {
  clearTimeout(previewTimer); sayLock = 0;
  const r = await api("/api/game/buy", {id: it.id}); G = r;
  if (!r.ok) { say(esc(r.msg || "못 샀어요")); face("sweat", 1500); Game.wear(G.equip, true); return; }
  Game.wear(G.equip); Game.paint();
  face("love", 2800); anim("spin"); burst(["🎁", "✨", "💗"], 12);
  say(`🎁 <b>${esc(it.name)}</b> 샀어요! 바로 입었어요. 고마워요 💕`);
}
function paintStats() {
  const st = G.stats || {}, h = Math.floor((st.minutes || 0) / 60), m = (st.minutes || 0) % 60;
  const days = Math.max(1, Math.round((Date.now() - new Date(G.first_day)) / 864e5) + 1);
  const row = (ic, k, v) => `<div class="srow"><span>${ic} ${k}</span><b>${v}</b></div>`;
  const today = Object.entries(G.rewards).map(([k, r]) => {
    const c = G.today[k] || 0;
    return `<div class="srow ${c >= r.cap ? "done" : ""}"><span>${esc(r.what)} <small>🍬${r.n} · ${r.xp} XP</small></span><b>${c}/${r.cap}</b></div>`;
  }).join("");
  $("#statsList").innerHTML =
    `<div class="cl-slot">함께한 기록</div>` +
    row("📅", "함께한 지", `${days}일째`) + row("🔥", "연속 출석", `${G.streak}일 (최고 ${G.best_streak}일)`) +
    row("⏰", "같이 일한 시간", `${h}시간 ${m}분`) + row("🙋", "부탁한 일", `${st.asks || 0}번`) + row("📮", "같이 본 메일", `${st.mails || 0}통`) +
    row("✅", "처리한 답장 대기", `${st.followups || 0}통`) + row("☀️", "읽은 아침 브리핑", `${st.briefs || 0}번`) +
    row("💕", "쓰다듬기", `${st.pets || 0}번`) + row("🎮", "같이 논 횟수", `${st.games || 0}번 (이김 ${st.wins || 0})`) +
    row("🎁", "수집 · 뽑기", `${G.owned.length}/${Game.shop.items.length} · ${G.draws}회`) + row("⭐", "누적 경험치", G.xp) +
    `<div class="cl-slot">오늘 받을 수 있는 별사탕</div>` + today +
    `<div class="cl-slot">최근</div>` + (G.log || []).slice(0, 8).map(l => `<div class="srow"><span><small>${esc(l.at)}</small> ${esc(l.why)}</span><b style="color:${l.n < 0 ? "var(--red)" : "var(--green)"}">${l.n > 0 ? "+" : ""}${l.n}</b></div>`).join("");
}
document.querySelectorAll("#ptabs button").forEach(b => b.onclick = () => tab(b.dataset.t));

// ───────── 눈이 마우스 따라가기 + 쓰다듬기 ─────────
let lastDx = 0, flips = [], petCool = 0, hoverTimer;
document.addEventListener("mousemove", e => {
  activity();
  const r = headMoa.getBoundingClientRect(), cx = r.left + r.width / 2, cy = r.top + r.height * .52;
  const dx = e.clientX - cx, dy = e.clientY - cy, d = Math.hypot(dx, dy) || 1, k = Math.min(1, d / 120);
  const tf = `translate(${(dx / d * 3.6 * k).toFixed(2)}px,${(dy / d * 3 * k).toFixed(2)}px)`;
  headMoa.querySelectorAll(".moa-look").forEach(l => l.style.transform = tf);
  // 마우스를 캐릭터 위에 가만히 올려 두면 초롱초롱
  clearTimeout(hoverTimer);
  // 캐릭터 위에서 좌우로 문지르면 쓰다듬기
  const inside = e.clientX > r.left && e.clientX < r.right && e.clientY > r.top && e.clientY < r.bottom;
  if (inside && !headMoa.dataset.face) hoverTimer = setTimeout(() => { if (!headMoa.dataset.face) { face("shiny", 2500); if (Math.random() < .4) talk(pick(["…? 저 보고 있어요? 👀", "초롱초롱 ✨", "뭐 시킬 거 있어요? ☺️"])); } }, 1200);
  if (!inside || e.buttons) return;
  const mv = e.movementX;
  if (Math.abs(mv) < 2) return;
  if (lastDx && Math.sign(mv) !== Math.sign(lastDx)) flips.push(Date.now());
  lastDx = mv; flips = flips.filter(t => Date.now() - t < 1500);
  if (flips.length >= 4 && Date.now() > petCool) {
    flips = []; petCool = Date.now() + 2500;
    react();
    earn("pet");
  }
});
document.addEventListener("mouseleave", () => headMoa.querySelectorAll(".moa-look").forEach(l => l.style.transform = ""));

// ───────── 졸기 (오래 안 건드리면) ─────────
let lastAct = Date.now();
function activity() { lastAct = Date.now(); if (document.body.classList.contains("sleepy")) wake(); }
document.addEventListener("keydown", activity);
function wake(silent) {
  if (!document.body.classList.contains("sleepy")) return;
  document.body.classList.remove("sleepy"); face("wow", 700); setTimeout(() => face("sweat", 1400), 700);
  if (!silent && Math.random() < .5) talk(pick(["앗! 안 잤어요 😳", "히익, 깜짝이야!", "졸지 않았어요… 진짜로요 😅"]));
}
setInterval(() => {
  if (document.body.classList.contains("sleepy") || document.body.classList.contains("mini")) return;
  if (Date.now() - lastAct > 6 * 60 * 1000 && !document.querySelector(".moa.think")) {
    face("yawn", 0); setTimeout(() => { if (Date.now() - lastAct > 6 * 60 * 1000) { document.body.classList.add("sleepy"); face("sleep", 0); } }, 1800);
  }
}, 20000);
// 가만히 있을 때 가끔 혼자 표정 짓기 (멍때리기)
setInterval(() => {
  if (document.hidden || headMoa.dataset.face || document.body.classList.contains("sleepy") || document.querySelector(".moa.think")) return;
  if (Date.now() - lastAct < 15000 || Math.random() < .45) return;
  const h = new Date().getHours();
  const idle = [["cat", 2200], ["smug", 1800], ["hmm", 2200], ["shiny", 1800], ["wink", 1200], ["squint", 1400]];
  if (h >= 13 && h < 16) idle.push(["yawn", 1800], ["yawn", 1800]);
  const [f, ms] = pick(idle); face(f, ms);
  if (f === "cat" && Math.random() < .5) burst(["🎵", "🎶"], 3);
}, 25000);

// ───────── 누르면 반응 ─────────
function timeLines() {
  const d = new Date(), h = d.getHours() + d.getMinutes() / 60, w = d.getDay(), out = [];
  if (h >= 11.3 && h < 12.5) out.push({face: "shiny", line: "배고파요… 점심 뭐 먹어요? 🍱", act: {label: "🍱 메뉴 룰렛", run: () => { open(); start("lunch"); }}});
  if (h >= 14 && h < 16) out.push({face: "yawn", line: "식곤증 오는 시간… 스트레칭 할래요? 🙆", act: {label: "🙆 같이 하기", run: () => { open(); start("stretch"); }}});
  if (h >= 18.5) out.push({face: "wink", line: "퇴근 안 하세요? 오늘도 고생 많았어요 🌙"});
  if (w === 5 && h >= 13) out.push({face: "star", line: "불금이에요! 조금만 더 힘내요 🎉", fx: ["🎉", "✨"]});
  if (w === 1 && h < 12) out.push({face: "cry", line: "월요일이다… 우리 같이 버텨요 🥲"});
  return out;
}
const REACT = [
  {face: "happy", anim: "squish", fx: ["💜"], line: "헤헤, 불렀어요?"},
  {face: "wink", fx: ["✨"], line: "오늘도 화이팅! 😉"},
  {face: "squint", anim: "spin", line: "빙글빙글~ 🌀"},
  {face: "wow", anim: "squish", line: "깜짝이야! 😮"},
  {face: "squint", anim: "wiggle", line: "간지러워요 ㅎㅎ"},
  {face: "smug", line: "메일은 제가 지켜보고 있을게요 😎"},
  {face: "cat", anim: "wiggle", fx: ["🎵", "🎶"], line: "랄라~ 🎵"},
  {face: "star", fx: ["⭐", "✨"], line: "저 오늘 귀엽죠? ✨"},
  {face: "shiny", line: "뭐 도와드릴까요? 초롱초롱 ✨"},
  {face: "bleh", anim: "wiggle", line: "메롱~ 😝"},
  {face: "kiss", fx: ["💋", "💗"], line: "쪽! 오늘도 고마워요 💋"},
  {face: "shy", line: "자꾸 누르면 부끄러워요… ☺️"},
  {face: "love", fx: ["💗"], line: "주인님 최고! 💕"},
  {face: "hmm", line: "음… 무슨 일이죠? 🤔"},
];
let clicks = [], pokeStreak = 0, streakTimer;
function poke() {
  activity();
  clicks = clicks.filter(t => Date.now() - t < 1500); clicks.push(Date.now());
  if (clicks.length >= 5) {   // 너무 많이 누르면 어지러움 → 그래도 계속 누르면 삐짐 → 울음
    clicks = []; pokeStreak++;
    if (pokeStreak === 1) { face("dizzy", 2600); burst(["💫", "⭐"], 6); talk("어, 어지러워요~ @_@ 그만 눌러요!"); }
    else if (pokeStreak === 2) { face("pout", 3000); burst(["💢"], 3); talk("흥! 그만하라니까요 💢"); }
    else { face("cry", 3500); burst(["💧"], 4); talk("으앙… 너무해요 😭", 4000, [{label: "🤗 달래 주기", run: () => { pokeStreak = 0; face("love", 2500); burst(["💗", "💕"], 8); talk("헤헤, 용서해 줄게요 💕"); earn("talk"); }}]); }
    clearTimeout(streakTimer); streakTimer = setTimeout(() => pokeStreak = 0, 20000);
    return;
  }
  const r = Math.random() < .35 && timeLines().length ? pick(timeLines()) : pick(REACT);
  if (r.face) face(r.face, 1800);
  if (r.anim) anim(r.anim); else anim("squish");
  if (r.fx) burst(r.fx, 4);
  talk(r.line, 4000, r.act ? [r.act] : []);
  earn("talk");
}
let down = null;
headMoa.addEventListener("mousedown", e => down = {x: e.screenX, y: e.screenY});
headMoa.addEventListener("mouseup", e => { if (down && Math.abs(e.screenX - down.x) + Math.abs(e.screenY - down.y) < 5) poke(); down = null; });

// ───────── 놀기 ─────────
const stage = $("#stage");
let game = null, st = {};
function open() {
  document.body.classList.remove("chatting"); $("#open").classList.remove("contactsMode"); $("#open").classList.add("playMode");
  stage.classList.remove("on"); game = null; tab("play");
  $("#input").placeholder = "놀이를 골라 주세요 🎮";
  say(pick(["🎮 뭐 하고 놀까요? 신나요!", "🎮 같이 놀아 주는 거예요? 좋아요!", "🎮 잠깐 쉬어 가요~"]), "", [], 2000);
  face("star", 1500); anim("squish");
}
function close() {
  $("#open").classList.remove("playMode"); stage.classList.remove("on"); game = null;
  $("#input").placeholder = `${(info && info.name) || "모아"}에게 부탁하기…`; home();
}
$("#playClose").onclick = close;
$("#games").querySelectorAll("[data-g]").forEach(b => b.onclick = () => start(b.dataset.g));
function show(html) { stage.innerHTML = html; stage.classList.add("on"); }

function start(g) {
  game = g; st = {}; clearInterval(window._playTimer);
  $("#input").placeholder = "모아에게 부탁하기…";
  ({rps, lunch, fortune, coffee, updown, word, stretch, cheer, pair, echo, picnic, mission})[g]();
  stage.scrollIntoView({block:"nearest"});
}

let spinning=false, confirmCount=0, reveal=false;
function tier(it){return it.tier || (it.lv>=8?"전설":it.lv>=4?"희귀":"일반");}
function paintDraw(){
  const root=$("#capsules"), sum=Object.values(G.weights).reduce((a,b)=>a+b,0);
  const remaining=Object.values(G.remaining).reduce((a,b)=>a+b,0);
  const odds=Object.entries(G.remaining).map(([name,count])=>`<div class="srow"><span>${name} · 남은 ${count}종</span><b>${sum?+(100*(G.weights[name]||0)/sum).toFixed(2):0}%</b></div>`).join("");
  const recent=G.recent.map(id=>Game.shop.items.find(i=>i.id===id)).filter(Boolean);
  const stars=Game.shop.items.filter(i=>i.gacha);
  const actions=[1,5].map(n=>`<button class="pill primary" data-roll="${n}" ${spinning||G.coins<n*G.cost||remaining<n?"disabled":""}>${n}회 · 🍬 ${n*G.cost}</button>`).join("");
  root.innerHTML=`<div class="capsule-sky"><div class="capsule-ball ${spinning?"rolling":""}">✦</div>
    <b>${remaining?"별빛 캡슐":"모든 물건을 모았어요!"}</b><small>수집 ${Game.shop.items.length-remaining} / ${Game.shop.items.length} · 중복 없음</small>
    <div class="capsule-actions">${confirmCount?`<button class="pill primary" data-go>🍬 ${confirmCount*G.cost}개 사용하기</button><button class="pill" data-cancel>취소</button>`:actions}</div>
    <small>${G.remaining["전설"]?"전설 확정까지 최대 "+(10-G.pity)+"회":"전설 수집 완료"}${remaining&&G.coins<G.cost?" · 🍬 "+(G.cost-G.coins)+"개 부족":""}</small></div>
    ${recent.length?`<div class="cl-slot">최근 뽑기 · 눌러서 입기</div><div class="items ${reveal?"revealed":""}">${recent.map(i=>itemCard(i)).join("")}</div>`:""}
    <div class="cl-slot">다음 한 번의 확률</div>${odds}
    <details class="gacha-book"><summary>✦ 별빛 한정 도감 · ${stars.filter(i=>G.owned.includes(i.id)).length}/${stars.length} <small>상점에 없는 물건</small></summary><div class="items">${stars.map(i=>itemCard(i)).join("")}</div></details>
    <div class="score">보유품 제외 · 같은 등급 안에서는 균등해요. 5회도 매번 확률을 다시 계산해요. 레벨 제한 없이 옷장에 들어가요.</div>`;
  reveal=false;
  root.querySelectorAll("[data-roll]").forEach(b=>b.onclick=()=>{confirmCount=+b.dataset.roll;paintDraw();});
  const go=root.querySelector("[data-go]");
  if(go){
    root.querySelector("[data-cancel]").onclick=()=>{confirmCount=0;paintDraw();};
    go.onclick=roll;
  }
  bindItems(root);
}
async function roll(){
  if(spinning||!confirmCount)return;
  const count=confirmCount, previous=G.draws;
  confirmCount=0; spinning=true; paintDraw(); face("shiny",900);
  try {
    await (earnQ=earnQ.then(async()=>{
      const result=await api("/api/game/draw",{count,previous});
      if(!result.weights)throw Error();
      G=result;
      if(!result.ok){say(esc(result.msg));return;}
      await new Promise(r=>setTimeout(r,matchMedia("(prefers-reduced-motion: reduce)").matches?0:780));
      if(curTab!=="draw"||!$("#open").classList.contains("playMode"))return;
      const tiers=result.won.map(id=>tier(Game.shop.items.find(i=>i.id===id)));
      const rare=tiers.includes("전설"), star=tiers.includes("별빛");
      reveal=true;face(rare||star?"star":"love",2200);anim(star?"spin":"squish");
      burst(rare?["🌟","💎","✨"]:star?["✦","🌈","💖","🍭"]:["✨","🎀","💜"],rare||star?15:7);
      const names=result.won.map(id=>Game.shop.items.find(i=>i.id===id)).filter(i=>i&&i.gacha).map(i=>esc(i.name));
      say(rare?"🌟 전설이 나왔어요!":star?`✦ 별빛 한정 <b>${names.join(", ")}</b>! 상점엔 없는 거예요 꺄아 💖`:"새 옷이다! 입어 볼까요?");
    }).catch(async()=>{await Game.reload();say("옷장에서 결과를 확인해 주세요.");}));
  } finally {spinning=false;Game.paint();}
}
function mission(){
  show(`<b>오늘의 미션</b><div class="score">각각 🍬 2개와 4 XP 자동 지급</div>${G.missions.map(m=>`<div class="mission"><b>${m.done?"✅ ":""}${esc(m.name)}</b><br>${Object.entries(m.needs).map(([k,n])=>esc(G.rewards[k].what)+" "+Math.min(G.today[k]||0,n)+"/"+n).join(" · ")}</div>`).join("")}`);
}
function shuffle(a){
  for(let i=a.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[a[i],a[j]]=[a[j],a[i]];}
  return a;
}
function finishRound(g,ok){
  if(game!==g)return;
  game="done";face(ok?"love":"pout",2600);anim("squish");
  if(ok){earn(g);burst(["💜","🌸","✨"],7);}
  show(`<div class="big">${ok?"🥰":"🥺"}</div><b>${ok?"우리 제법 잘 맞는데요!":"아깝다! 한 번 더?"}</b><div class="row"><button class="pill primary">다시 놀기</button></div>`);
  stage.querySelector("button").onclick=()=>start(g);
}
function pair(){
  const deck=shuffle(["🍓","🍮","🍙","🍓","🍮","🍙"]);
  show(`<b>간식 세 쌍을 찾아 주세요</b><div class="arc-grid">${deck.map(()=>'<button>？</button>').join("")}</div>`);
  const round=st;let prev=null,found=0,locked=false;
  stage.querySelectorAll("button").forEach((b,i)=>b.onclick=()=>{
    if(locked||b.disabled||round!==st||game!=="pair")return;
    b.textContent=deck[i];b.disabled=true;
    if(!prev){prev=b;return;}
    const first=prev;prev=null;
    if(first.textContent===deck[i]){face("happy",700);if(++found===3)finishRound("pair",true);}
    else{locked=true;face("hmm",650);setTimeout(()=>{for(const x of [first,b]){x.disabled=false;x.textContent="？";}locked=false;},650);}
  });
}
async function echo(){
  const round=st, seq=Array.from({length:4},()=>Math.floor(Math.random()*3));
  show('<b>반짝이는 순서를 기억해요</b><div class="arc-grid"><button disabled>🌸</button><button disabled>🌕</button><button disabled>🍀</button></div><div class="score"></div>');
  const keys=[...stage.querySelectorAll("button")], delay=ms=>new Promise(r=>setTimeout(r,ms));
  for(const i of seq){
    await delay(280);if(round!==st||game!=="echo")return;
    keys[i].classList.add("lit");face(["wink","wow","cat"][i],450);
    await delay(540);keys[i].classList.remove("lit");
  }
  if(round!==st||game!=="echo")return;
  stage.querySelector("b").textContent="이제 같은 순서로 톡톡!";
  let n=0;
  keys.forEach((b,i)=>{b.disabled=false;b.onclick=()=>{
    if(st!==round||game!=="echo")return;
    if(seq[n++]!==i)return finishRound("echo",false);
    if(n===seq.length)return finishRound("echo",true);
    stage.querySelector(".score").textContent="🐾".repeat(n);face("happy",350);
  };});
}
function picnic(){
  const snacks=shuffle(["🍰","🍇","🥐","🍪","🍉","🍒"]),wanted=snacks.slice(0,3),round=st;
  show(`<b>이 세 가지를 담아 줘요!</b><div class="big">${wanted.join(" ")}</div><button class="pill primary">외웠어요</button>`);
  stage.querySelector("button").onclick=()=>{
    show(`<b>바구니에 쏙!</b><div class="arc-grid">${shuffle(snacks).map(x=>"<button>"+x+"</button>").join("")}</div>`);
    let n=0;
    stage.querySelectorAll("button").forEach(b=>b.onclick=()=>{
      if(st!==round||game!=="picnic"||b.disabled)return;
      if(!wanted.includes(b.textContent))return finishRound("picnic",false);
      b.disabled=true;b.textContent="🧺";face("kiss",650);
      if(++n===3)finishRound("picnic",true);
    });
  };
}
// 가위바위보
function rps() {
  const sc = LS.get("rps", {w: 0, l: 0, d: 0});
  show(`<div>무엇을 낼까요?</div><div class="big" id="rpsBig">✊ ✌️ 🖐</div>
    <div class="row">${["✊", "✌️", "🖐"].map(h => `<button class="pill" data-h="${h}">${h} ${({"✊": "바위", "✌️": "가위", "🖐": "보"})[h]}</button>`).join("")}</div>
    <div class="score">나 ${sc.w}승 · 모아 ${sc.l}승 · 비김 ${sc.d}</div>`);
  stage.querySelectorAll("[data-h]").forEach(b => b.onclick = () => {
    const me = b.dataset.h, mo = pick(["✊", "✌️", "🖐"]);
    const beat = {"✊": "✌️", "✌️": "🖐", "🖐": "✊"};
    const res = me === mo ? "d" : beat[me] === mo ? "w" : "l";
    sc[res]++; LS.set("rps", sc);
    $("#rpsBig").textContent = `${me}  vs  ${mo}`;
    if (res === "w") { const f = pick(["cry", "pout"]); face(f, 2200); say(f === "cry" ? "으앙, 졌다… 😭 한 판 더 해요!" : "흥, 다음엔 안 져요! 😤"); }
    else if (res === "l") { const f = pick(["star", "bleh", "smug"]); face(f, 2200); burst(["✌️", "✨"], 4); say(f === "bleh" ? "메롱~ 제가 이겼지롱! 😝" : "야호, 제가 이겼어요! 😆"); }
    else { face("sweat", 1500); say("앗, 비겼다! 다시 다시!"); }
    stage.querySelector(".score").textContent = `나 ${sc.w}승 · 모아 ${sc.l}승 · 비김 ${sc.d}`;
    earn("game"); if (res === "w") earn("win");
  });
}

// 점심 룰렛
const MENU = ["김치찌개", "된장찌개", "제육볶음", "순대국", "돈까스", "짜장면", "짬뽕", "칼국수", "비빔밥", "부대찌개", "쌀국수", "초밥",
  "햄버거", "샐러드", "국밥", "마라탕", "김밥 + 라면", "닭갈비", "생선구이", "카레", "우동", "순두부찌개", "갈비탕", "백반", "냉면", "쭈꾸미볶음",
  "덮밥", "수제비", "감자탕", "보쌈", "파스타", "편의점 도시락 🙃"];
function lunch() {
  show(`<div>오늘 점심은…</div><div class="roul" id="roul">🍱</div><div class="row"><button class="pill primary" id="spin">돌리기!</button></div>`);
  $("#spin").onclick = () => {
    const el = $("#roul"); let t = 40, n = 0; el.classList.add("spin"); $("#spin").disabled = true; anim("wiggle"); face("shiny", 0);
    const go = () => { el.textContent = pick(MENU); n++;
      if (n < 22) { t *= 1.11; setTimeout(go, t); }
      else { el.classList.remove("spin"); $("#spin").disabled = false; $("#spin").textContent = "다시 돌리기";
        face("love", 2200); burst(["😋", "🍚", "✨"], 5); say(`오늘은 <b>${esc(el.textContent)}</b> 어때요? 😋`); earn("game"); } };
    go();
  };
}

// 오늘의 운세 (날짜로 정해져서 하루 동안 같음)
function fortune() {
  const d = new Date(), seed0 = d.getFullYear() * 1000 + (d.getMonth() + 1) * 50 + d.getDate();
  let seed = seed0; const rnd = a => { seed = (seed * 9301 + 49297) % 233280; return a[Math.floor(seed / 233280 * a.length)]; };
  const stars = rnd([3, 4, 4, 5, 5]);
  const work = rnd(["미뤄 둔 일을 하나 끝내면 술술 풀려요", "오전에 집중하면 오후가 편해요", "회의에서 좋은 아이디어가 나와요", "꼼꼼히 확인한 만큼 칭찬받아요",
    "급한 일보다 중요한 일 먼저!", "도움을 청하면 생각보다 쉽게 해결돼요", "작은 실수도 금방 수습되는 날"]);
  const mail = rnd(["반가운 답장이 와요 📮", "오래 기다린 회신이 올지도?", "메일함 정리하기 좋은 날", "짧고 굵은 메일이 잘 통해요", "첨부파일 한 번 더 확인!"]);
  const color = rnd(["보라 💜", "하늘 💙", "초록 💚", "노랑 💛", "분홍 🩷", "주황 🧡"]);
  const num = 1 + Math.floor(seed / 233280 * 9);
  const word = rnd(["오늘 수고한 나에게 맛있는 간식을 🍪", "물 자주 마시기 💧", "퇴근길 노래 한 곡 🎧", "잘하고 있어요, 정말로 💜", "한숨 대신 기지개 🙆"]);
  show(`<div class="big">🔮</div><div style="font-size:16px;letter-spacing:2px">${"★".repeat(stars)}${"☆".repeat(5 - stars)}</div>
    <div style="text-align:left;margin-top:8px;font-size:12.5px;line-height:1.8">💼 <b>일</b> · ${work}<br>📮 <b>메일</b> · ${mail}<br>🎨 <b>행운의 색</b> · ${color} &nbsp; 🍀 <b>숫자</b> · ${num}<br>💬 ${word}</div>`);
  face(stars === 5 ? "star" : "shiny", 2200); burst(["✨", "⭐"], 5); say("오늘의 운세예요! 좋은 것만 믿기 😉");
  earn("fortune");
}

// 커피 내기
function coffee() {
  const last = LS.get("coffeeNames", "");
  show(`<div>참가자 이름 (쉼표나 띄어쓰기로)</div>
    <input id="cfNames" value="${esc(last)}" placeholder="예: 김하나 이두리 박세찌" style="width:100%;margin-top:6px;padding:6px 10px;border-radius:10px;border:1px solid var(--line);background:var(--card);color:var(--text);font:inherit">
    <div class="roul" id="cfOut" style="margin-top:8px">☕</div><div class="row"><button class="pill primary" id="cfGo">뽑기!</button></div>`);
  $("#cfNames").addEventListener("keydown", e => { if (e.key === "Enter" && !e.isComposing) $("#cfGo").click(); });
  $("#cfGo").onclick = () => {
    const names = $("#cfNames").value.split(/[,\s]+/).map(s => s.trim()).filter(Boolean);
    if (names.length < 2) { say("두 명 이상 넣어 주세요!"); return; }
    LS.set("coffeeNames", names.join(" "));
    const el = $("#cfOut"); let t = 50, n = 0; el.classList.add("spin"); $("#cfGo").disabled = true; anim("wiggle"); face("sweat", 0);
    const go = () => { el.textContent = pick(names); n++;
      if (n < 20) { t *= 1.12; setTimeout(go, t); }
      else { el.classList.remove("spin"); el.textContent = `${pick(names)} 님! ☕`; $("#cfGo").disabled = false; $("#cfGo").textContent = "다시 뽑기";
        face("squint", 2200); burst(["☕", "🎉"], 8); say(`오늘 커피는 <b>${esc(el.textContent.replace(" 님! ☕", ""))}</b> 님이 쏩니다! 잘 마실게요 ☕`); } };
    go();
  };
}

// 업다운
function updown() {
  st.n = 1 + Math.floor(Math.random() * 100); st.tries = 0;
  show(`<div class="big">🔢</div><div id="udMsg">1부터 100 사이 숫자 하나 생각했어요!<br>아래 입력창에 숫자를 쳐 주세요.</div>
    <div class="score">최고 기록: ${LS.get("udBest", "-")}번</div>`);
  $("#input").placeholder = "숫자 입력 (1~100)"; $("#input").focus();
  say("숫자를 맞혀 보세요! 🤫");
}
function updownGuess(t) {
  const g = parseInt(t, 10); if (!(g >= 1 && g <= 100)) { $("#udMsg").innerHTML = "1~100 사이 숫자로 쳐 주세요!"; return; }
  st.tries++;
  if (g === st.n) {
    const best = LS.get("udBest", null); if (best === null || st.tries < best) LS.set("udBest", st.tries);
    $("#udMsg").innerHTML = `🎉 정답! <b>${g}</b><br>${st.tries}번 만에 맞혔어요!`;
    face("star", 2500); burst(["🎉", "✨", "💜"], 10); say(st.tries <= 6 ? "우와, 천재예요?! 🤩" : "맞혔다! 대단해요 👏",
      "", [{label: "한 판 더", run: () => start("updown")}]);
    earn("game"); earn("win"); game = "done";
  } else {
    $("#udMsg").innerHTML = `<b>${g}</b> 보다 <b style="color:var(--accent)">${g < st.n ? "UP ⬆️" : "DOWN ⬇️"}</b><br>${st.tries}번째`;
    anim("squish"); face(Math.abs(g - st.n) <= 5 ? "sweat" : pick(["smug", "bleh", "hmm"]), 900);
  }
}

// 끝말잇기 (AI)
function word() {
  st.used = []; st.last = "";
  show(`<div class="big">🔤</div><div id="wcLog" style="display:flex;flex-wrap:wrap;gap:4px;justify-content:center"></div>
    <div id="wcMsg" style="margin-top:6px">먼저 낱말을 말해 주세요! (아래 입력창)</div>
    <div class="row"><button class="pill" id="wcGive">항복 🏳️</button></div>`);
  $("#wcGive").onclick = () => { face("bleh", 2200); say("헤헤, 제가 이겼다! 다음엔 봐줄게요 😆", "", [{label: "다시 하기", run: () => start("word")}]); game = "done"; };
  $("#input").placeholder = "낱말 입력"; $("#input").focus();
}
function chip(w, me) { const c = document.createElement("span"); c.className = "pill" + (me ? "" : " primary"); c.textContent = w; $("#wcLog").appendChild(c); }
async function wordTurn(t) {
  if (st.busy) return; st.busy = true; chip(t, true); $("#wcMsg").innerHTML = '<span class="dots"><i></i><i></i><i></i></span>';
  moas().forEach(m => m.classList.add("think")); face("hmm", 0);
  try {
    const r = await api("/api/play/word", {word: t, used: st.used});
    if (!r.ok) { $("#wcLog").lastChild.remove(); $("#wcMsg").textContent = r.reason || "다시 해 볼까요?"; face("pout", 1600); return; }
    st.used.push(t);
    if (r.give_up || !r.word) { $("#wcMsg").innerHTML = "으앙… 이을 말이 없어요. 제가 졌어요! 🏳️";
      face("cry", 2800); burst(["🎉", "👑"], 8); say("졌다! 끝말잇기 고수시네요 👑", "", [{label: "다시 하기", run: () => start("word")}]); earn("game"); earn("win"); game = "done"; return; }
    st.used.push(r.word); chip(r.word, false);
    $("#wcMsg").innerHTML = `<b>${esc(r.word)}</b>${r.meaning ? ` <span style="color:var(--sub)">(${esc(r.meaning)})</span>` : ""}<br>${esc(r.talk || "")} 이제 <b>'${esc(r.word.slice(-1))}'</b>(으)로!`;
    face(pick(["smug", "wink", "cat"]), 1400);
  } finally { st.busy = false; moas().forEach(m => m.classList.remove("think")); if (headMoa.dataset.face === "hmm") face(null); }
}

// 1분 스트레칭
function stretch() {
  const steps = ["목을 천천히 오른쪽으로 기울여요 🙆", "이번엔 왼쪽으로~", "어깨를 으쓱! 5번 올렸다 내려요", "손깍지 끼고 위로 쭈욱~ 🙌", "눈을 감고 3초 쉬어요 😌", "물 한 잔 마시고 오기 💧"];
  let i = 0, left = 60;
  show(`<div class="big" id="stBig">🙆</div><div id="stTxt" style="font-weight:700"></div>
    <div class="usage" style="margin:10px 0 0;cursor:default"><div class="bar"><i id="stBar" style="width:0;background:var(--accent)"></i></div><span id="stLeft">60초</span></div>`);
  const stF = ["squint", "smug", "happy", "star", "sleep", "cat"];
  const step = () => { $("#stTxt").textContent = steps[i]; anim("wiggle"); face(stF[i], 8000); };
  step(); say("같이 해요! 하나, 둘~");
  window._playTimer = setInterval(() => {
    if (!$("#stBar")) { clearInterval(window._playTimer); return; }
    left--; $("#stBar").style.width = ((60 - left) / 60 * 100) + "%"; $("#stLeft").textContent = left + "초";
    if (left % 10 === 0 && left > 0) { i = Math.min(steps.length - 1, i + 1); step(); }
    if (left <= 0) { clearInterval(window._playTimer); $("#stTxt").textContent = "끝! 개운하죠? 💜"; $("#stBig").textContent = "✨";
      face("happy", 2500); burst(["💜", "✨"], 8); say("수고했어요! 몸이 가벼워졌죠? 😊"); earn("game"); }
  }, 1000);
}

// 힘내라 한마디
const CHEER = ["오늘도 충분히 잘하고 있어요 💜", "힘든 메일은 제가 먼저 읽어 둘게요 📮", "잠깐 숨 고르고, 다시 가 볼까요? 🌱", "당신 덕분에 일이 굴러가요. 진짜로요! ✨",
  "완벽하지 않아도 괜찮아요. 끝내는 게 이기는 거예요 🏁", "퇴근까지 조금만 더! 제가 응원할게요 📣", "커피 한 잔 어때요? ☕ 쉬는 것도 일이에요", "어제보다 오늘 한 걸음 더 왔어요 👣"];
function cheer() {
  const line = pick(CHEER);
  show(`<div class="big">💪</div><div style="font-size:14px;font-weight:700">${line}</div><div class="row"><button class="pill" id="chMore">하나 더 💜</button></div>`);
  $("#chMore").onclick = cheer;
  face(pick(["love", "kiss", "star", "squint"]), 2500); anim("squish"); burst(["💪", "💜", "✨", "📣"], 8); say("힘내요! 💜"); earn("game");
}

// ───────── 입력창 가로채기 ─────────
function input(t) {
  if (!t) return false;
  if (game === "updown") { updownGuess(t); return true; }
  if (game === "word") { wordTurn(t); return true; }
  close(); return false;   // 놀이 중이 아니면 보통 부탁으로
}
function route(t) {
  const s = t.replace(/\s+/g, " ");
  const go = g => { open(); if (g) start(g); return true; };
  if (/^(놀자|놀아 ?줘|심심(해|하다)?|게임)[!~.?]*$/.test(s)) return go(null);
  if (/가위 ?바위 ?보/.test(s)) return go("rps");
  if (/점심.*(뭐|추천|메뉴|먹지)|뭐 ?먹(지|을까)/.test(s)) return go("lunch");
  if (/운세/.test(s)) return go("fortune");
  if (/커피 ?내기|제비 ?뽑기/.test(s)) return go("coffee");
  if (/업 ?다운|숫자 ?맞(히|추)기/.test(s)) return go("updown");
  if (/끝말 ?잇기/.test(s)) return go("word");
  if (/스트레칭/.test(s)) return go("stretch");
  if (/^(힘들(어|다)|지쳐|피곤해|응원해 ?줘|힘내라고 ?해 ?줘)/.test(s)) return go("cheer");
  const talkFace = [
    [/^(사랑해|좋아해)/, "love", ["💗", "💕"], ["헤헤, 저도요! 💕", "꺄~ 저도 사랑해요 💗"]],
    [/^(귀여워|귀엽다|예뻐)/, "shy", ["💗", "✨"], ["부, 부끄러워요… ☺️", "에헤헤… 정말요? ☺️"]],
    [/^(고마워|땡큐|감사)/, "squint", ["💜", "✨"], ["천만에요! 언제든지요 😊", "헤헤, 도움이 됐다니 기뻐요 💜"]],
    [/^(최고야|최고|잘했어|천재)/, "smug", ["✨", "👑"], ["후훗, 이 정도쯤이야 😎", "칭찬받으니 힘이 나요! ✨"]],
    [/^(바보|멍청|미워)/, "pout", ["💢"], ["흥! 저 삐졌어요 💢", "너무해요… 😤"]],
    [/^(잘 ?자|굿나잇|퇴근)/, "sleep", ["🌙", "⭐"], ["오늘도 수고했어요, 푹 쉬어요 🌙", "내일 또 만나요~ 💤"]],
    [/^(안녕|하이|모아야)/, "wink", ["✨"], ["안녕하세요! 😉", "불렀어요? ✨"]],
    [/^(뽀뽀|쪽)/, "kiss", ["💋", "💗"], ["쪽! 💋", "에헤헤… 쪽 💗"]],
    [/^(메롱|약오르지)/, "bleh", ["😝"], ["메롱 메롱~ 😝"]],
  ];
  // 짧은 말일 때만 ("모아야 메일 찾아줘" 같은 부탁은 그대로 비서 일로)
  if (s.length <= 10) for (const [re, f, fx, lines] of talkFace) if (re.test(s)) {
    face(f, 2800); if (["love", "shy", "kiss"].includes(f)) { moas().forEach(m => m.classList.add("blush")); setTimeout(() => moas().forEach(m => m.classList.remove("blush")), 2800); }
    burst(fx, 8); anim("squish"); say(pick(lines), "", [], 4000);
    if (f !== "pout") earn("talk"); return true;
  }
  return false;
}

window.Play = {open, close, input, route, face, burst, FACE_NAMES, earn, tab, start, react, work};
Game.boot();
})();

// 모아 꾸미기 그림 (shop.json 의 id 와 짝). moaSvg() 가 window.MOA_LOOK 을 보고 입혀 그린다.
(() => {
const SKINS = {
  skin_purple: ["#b9c3ff", "#8b7dff", "#6a52f2"],
  skin_mint: ["#d4fff3", "#6fe0c4", "#26a888"],
  skin_pink: ["#ffe0ee", "#ff9cc4", "#ec5f98"],
  skin_lemon: ["#fff8cc", "#ffe066", "#eaad12"],
  skin_sky: ["#dcf3ff", "#80c9ff", "#3a86e0"],
  skin_choco: ["#efcfb4", "#b47d57", "#774626"],
  skin_night: ["#a3a7ff", "#6461d6", "#34318f"],
  skin_rainbow: ["#ffc2dc", "#c3a6ff", "#6fd0ff"],
};
const SETS = {set_navy: "#2c2950", set_white: "#f4f2ff", set_pink: "#ff7aa8", set_gold: "#e8b21a"};

// back: 몸 뒤 (귀처럼 머리에 가려져야 하는 것), front: 맨 위
function parts(id, skin) {
  const [a, b, c] = skin;
  switch (id) {
    case "sprout": return {front: `<path d="M60 11 Q59 3 60 -3" stroke="#3aa655" stroke-width="2.8" fill="none" stroke-linecap="round"/><path d="M60 -1 Q49 -10 42 -3 Q50 4 60 -1Z" fill="#5cc96e"/><path d="M60 -3 Q71 -14 79 -6 Q70 2 60 -3Z" fill="#82df87"/>`};
    case "ribbon": return {front: `<g transform="rotate(22 85 21)"><path d="M85 21 L72 12 Q68 21 72 30Z" fill="#ff7aa8"/><path d="M85 21 L98 12 Q102 21 98 30Z" fill="#ff7aa8"/><path d="M85 21 L75 16 Q74 21 75 26Z" fill="#ff5c93"/><path d="M85 21 L95 16 Q96 21 95 26Z" fill="#ff5c93"/><circle cx="85" cy="21" r="4" fill="#ff4f8b"/></g>`};
    case "flower": return {front: `<g transform="translate(33 24)">${[0, 72, 144, 216, 288].map(r => `<ellipse cx="0" cy="-6" rx="4.6" ry="6" fill="#ffb3d1" transform="rotate(${r})"/>`).join("")}<circle r="4" fill="#ffd54a"/></g>`};
    case "cap": return {front: `<path d="M33 21 Q35 -3 60 -4 Q85 -3 87 21Z" fill="#4f7cff"/><path d="M60 21 Q86 15 106 22 Q88 29 60 23Z" fill="#3a63d8"/><circle cx="60" cy="-3" r="2.6" fill="#3a63d8"/><text x="60" y="15" text-anchor="middle" font-size="12" font-weight="900" fill="#fff" font-family="Arial">M</text>`};
    case "cat": return {back: `<path d="M24 36 L20 4 L48 20Z" fill="${b}"/><path d="M96 36 L100 4 L72 20Z" fill="${b}"/><path d="M28 29 L25 11 L41 21Z" fill="#ff9cc4"/><path d="M92 29 L95 11 L79 21Z" fill="#ff9cc4"/>`};
    case "bunny": return {back: `<g transform="rotate(-14 44 2)"><ellipse cx="44" cy="2" rx="9" ry="22" fill="${b}"/><ellipse cx="44" cy="4" rx="4.5" ry="15" fill="#ffb3d1"/></g><g transform="rotate(14 76 2)"><ellipse cx="76" cy="2" rx="9" ry="22" fill="${b}"/><ellipse cx="76" cy="4" rx="4.5" ry="15" fill="#ffb3d1"/></g>`};
    case "santa": return {front: `<path d="M35 18 Q52 -16 94 0 L86 18Z" fill="#e5484d"/><circle cx="95" cy="1" r="6" fill="#fff"/><rect x="30" y="12" width="60" height="10" rx="5" fill="#fff"/>`};
    case "wizard": return {front: `<path d="M35 18 L66 -28 L86 18Z" fill="#5b3fd1"/><path d="M26 18 Q60 27 94 18 Q60 11 26 18Z" fill="#4a30b8"/><path d="M60 -2 L61.5 2 L65.5 2.3 L62.4 4.8 L63.4 8.8 L60 6.6 L56.6 8.8 L57.6 4.8 L54.5 2.3 L58.5 2Z" fill="#ffd54a"/><circle cx="70" cy="-12" r="2" fill="#ffd54a"/><circle cx="53" cy="10" r="1.6" fill="#ffd54a"/>`};
    case "crown": return {front: `<path d="M42 13 L40 -7 L50.5 3 L60 -11 L69.5 3 L80 -7 L78 13Z" fill="#ffd54a" stroke="#d99a00" stroke-width="1.6" stroke-linejoin="round"/><circle cx="60" cy="5" r="3" fill="#ff4d6d"/><circle cx="49" cy="8.5" r="2.2" fill="#4f9dff"/><circle cx="71" cy="8.5" r="2.2" fill="#4f9dff"/><circle cx="40" cy="-7" r="2" fill="#ffd54a"/><circle cx="60" cy="-11" r="2" fill="#ffd54a"/><circle cx="80" cy="-7" r="2" fill="#ffd54a"/>`};
    case "halo": return {front: `<ellipse cx="60" cy="-7" rx="21" ry="5.5" fill="none" stroke="#fff3a8" stroke-width="6" opacity=".45"/><ellipse cx="60" cy="-7" rx="21" ry="5.5" fill="none" stroke="#ffd84a" stroke-width="3"/>`};
    case "round": return {front: `<g fill="#fff" opacity=".22"><circle cx="46" cy="62" r="9.5"/><circle cx="74" cy="62" r="9.5"/></g><g fill="none" stroke="#3b2f2f" stroke-width="2.4"><circle cx="46" cy="62" r="10.5"/><circle cx="74" cy="62" r="10.5"/><path d="M56.5 60.5 Q60 57.5 63.5 60.5"/><path d="M35.5 60 L22 57"/><path d="M84.5 60 L98 57"/></g>`};
    case "sun": return {front: `<g fill="#1a1830"><rect x="33" y="54" width="25" height="16" rx="7.5"/><rect x="62" y="54" width="25" height="16" rx="7.5"/></g><path d="M58 59 L62 59" stroke="#1a1830" stroke-width="3"/><path d="M33 58 L21 56 M87 58 L99 56" stroke="#1a1830" stroke-width="2.4"/><path d="M37 58 L42 56" stroke="#fff" stroke-width="2.2" opacity=".55" stroke-linecap="round"/><path d="M66 58 L71 56" stroke="#fff" stroke-width="2.2" opacity=".55" stroke-linecap="round"/>`};
    case "heart": { const h = `<path d="M46 74 C33 66 31 58 36.5 54 C41 51 46 54 46 57.5 C46 54 51 51 55.5 54 C61 58 59 66 46 74Z" fill="#ff5c93" fill-opacity=".5" stroke="#ff2f7a" stroke-width="2.2"/>`;
      return {front: h + `<g transform="translate(28 0)">${h}</g><path d="M56 59 L64 59" stroke="#ff2f7a" stroke-width="2.2"/>`}; }
    case "bandage": return {front: `<g transform="rotate(-28 86 71)"><rect x="76" y="67" width="20" height="8.5" rx="3.5" fill="#ffd6a5" stroke="#e3ab73" stroke-width="1"/><rect x="83" y="67" width="6" height="8.5" fill="#f3bd86"/><circle cx="79.5" cy="71" r=".8" fill="#e3ab73"/><circle cx="92.5" cy="71" r=".8" fill="#e3ab73"/></g>`};
    case "mustache": return {front: `<path d="M60 73.5 Q53 67.5 46.5 71 Q42.5 74 39.5 71 Q41.5 80 50 78 Q56 76.8 60 75 Q64 76.8 70 78 Q78.5 80 80.5 71 Q77.5 74 73.5 71 Q67 67.5 60 73.5Z" fill="#3b2a20"/>`};
    case "bowtie": return {front: `<path d="M60 102 L47 94.5 L47 109.5Z" fill="#e5484d"/><path d="M60 102 L73 94.5 L73 109.5Z" fill="#e5484d"/><circle cx="60" cy="102" r="4" fill="#c4363c"/>`};
    case "scarf": return {front: `<path d="M24 90 Q60 112 96 90 L98 99 Q60 121 22 99Z" fill="#ff8a3d"/><path d="M28 95 Q60 113 92 95" stroke="#ffb27a" stroke-width="2" fill="none" stroke-dasharray="4 4"/><path d="M70 104 L75 121 L84 119 L79 102Z" fill="#ff7a29"/>`};
    case "medal": return {front: `<path d="M51 91 L56.5 105 L63.5 105 L69 91Z" fill="#4f7cff"/><path d="M57 91 L60 99 L63 91Z" fill="#ff4d6d"/><circle cx="60" cy="109" r="7.5" fill="#ffd54a" stroke="#d99a00" stroke-width="1.6"/><path d="M60 104.6 L61.4 107.7 L64.7 108 L62.2 110.2 L63 113.4 L60 111.7 L57 113.4 L57.8 110.2 L55.3 108 L58.6 107.7Z" fill="#fff"/>`};
  }
  return {front:accessory(id)};
}

Object.assign(SKINS,{
 skin_cream:["#fffef7","#fff2d9","#ffceae"],skin_peach:["#fff8f5","#ffc5b8","#f78899"],
 skin_matcha:["#fcffd6","#c1df96","#6dbf8d"],skin_apricot:["#fff4cc","#ffbc72","#f08462"],
 skin_mauve:["#fff4ff","#ddbcff","#a780eb"],skin_rose:["#ffd9e6","#ff7a9f","#d43772"],
 skin_ice:["#f1ffff","#b2edff","#7eafff"],skin_sesame:["#d6c8ed","#998eae","#534867"],
 skin_tea:["#fff6dd","#e7bd96","#ae7458"],skin_melon:["#fcffcf","#a8f9bd","#52c7a2"],
 skin_dusk:["#fff193","#ff9fa2","#9976df"],skin_aurora:["#fff3ff","#80f9dc","#bd80ff"],
 // 별빛 캡슐 한정
 skin_cotton:["#fff4fb","#ffc4e6","#9fc8ff"],skin_sherbet:["#fffbe0","#ffc9a8","#8fe3c4"],skin_opal:["#f6fcff","#c7b8ff","#ffa3d4"],
 // 택티컬
 skin_khaki:["#f6f5d8","#bcc48a","#788550"],skin_desert:["#fff6e0","#e8cba0","#b89362"]
});
Object.assign(SETS,{set_sage:"#469884",set_grape:"#984ed4",set_latte:"#975c4e",set_coral:"#ed7476",set_ocean:"#3260bc",set_silver:"#929db6",set_jade:"#156965",set_berry:"#454394",set_od:"#6b7a45",set_coyote:"#b08d5b"});
const dot=(x,y,r,c)=>`<circle cx="${x}" cy="${y}" r="${r}" fill="${c}"/>`;
const path=(d,c)=>`<path d="${d}" fill="${c}"/>`;
const line=(d,c,w=2)=>`<path d="${d}" stroke="${c}" stroke-width="${w}" fill="none" stroke-linecap="round"/>`;
const mirror=s=>s+`<g transform="translate(120 0) scale(-1 1)">${s}</g>`;
const at=(x,y,s,k=1)=>`<g transform="translate(${x} ${y}) scale(${k})">${s}</g>`;
const star=path("M0 -10L3 -3L10 0L3 3L0 10L-3 3L-10 0L-3 -3Z","#ffcf49");
const pink="#ff99b0", ink="#362446", white="#fffefa";
// 솜사탕양 몸: 타원 둘레를 따라 동글동글한 털 뭉치
const fluff=(()=>{const n=14,p=[];for(let i=0;i<=n;i++){const t=-Math.PI/2+2*Math.PI*i/n;p.push([60+45*Math.cos(t),63+41*Math.sin(t)].map(v=>v.toFixed(1)));}
 return "M"+p[0].join(" ")+p.slice(1).map(q=>` A10 10 0 0 1 ${q.join(" ")}`).join("")+"Z";})();
const heart=c=>path("M0 6Q-11 -1 -6 -5Q-3 -7 0 -3Q3 -7 6 -5Q11 -1 0 6",c);
function shape(type,[a,b,c]) {
  if(!type)return {};
  const cheek="M60 19C84 19 99 30 102 53C119 64 116 91 93 99Q60 112 27 99C4 91 1 64 18 53C21 30 36 19 60 19Z";
  const cat="M19 52Q13 -4 25 5L46 20Q60 16 74 20L95 5Q107 -4 101 52C122 97 84 105 60 105C36 105 -2 97 19 52Z";
  let body=cheek,extra="",back="",mouth="M52 75 Q56 82 60 75 Q64 82 68 75";
  const nose=path("M55 70Q60 68 65 70Q60 78 55 70",ink);
  switch(type){
    case "form_mochi":
      body="M60 24C90 24 96 43 103 57C132 99 90 103 60 103S-12 99 17 57C24 43 30 24 60 24Z";
      extra=mirror('<g class="mochi-blush">'+dot(30,76,10,"#ffadc3")+dot(26,73,2,white)+'</g>');break;
    case "form_kitty":body=cat;extra=mirror(path("M22 14L37 24L23 34Z",pink)+line("M26 71L13 69M27 77L16 82",c))+dot(60,72,3,pink);break;
    case "form_bun":back=mirror(`<ellipse cx="39" cy="10" rx="13" ry="30" fill="${b}"/><ellipse cx="39" cy="8" rx="6" ry="21" fill="${pink}"/>`);extra=path("M56 76H64V83Q60 87 56 83Z",white)+dot(60,71,3,pink);break;
    case "form_bear":back=mirror(dot(27,24,19,c)+dot(27,24,11,a));extra=dot(60,76,13,white)+nose;break;
    case "form_pup":back=mirror(path("M36 21Q16 2 3 34T9 85Q26 94 33 49Z",c));extra=mirror(path("M26 86Q27 70 47 72Q60 65 60 71V94Q39 97 26 86Z",a))+nose+path("M55 77H65Q65 93 56 85Z",pink);break;
    case "form_cloud":body="M22 48C8 28 34 12 43 23C52 1 84 8 82 28C101 15 117 40 101 53C130 60 114 99 94 94C93 113 67 113 60 101C49 117 27 108 26 96C-3 99 -6 55 22 48Z";mouth="M54 76Q60 86 66 76";break;
    case "form_ham":back=mirror(dot(28,27,14,b)+dot(28,27,8,pink));extra=mirror(dot(32,81,17,a)+dot(46,92,7,white))+dot(60,71,3,pink);break;
    case "form_pudding":body="M25 31Q28 17 60 17T95 31L109 88Q106 105 60 105T11 88Z";extra=path("M25 31Q28 17 60 17T95 31Q92 40 83 36Q78 54 74 37Q52 42 47 36Q24 42 25 31","#b76138")+dot(60,13,9,"#fa5663")+line("M60 8Q61 0 68 -2","#51884e",3);break;
    case "form_seal":body="M60 18Q98 18 104 60Q111 84 117 92Q120 104 96 99Q60 115 24 99Q0 104 3 92Q9 84 16 60Q22 18 60 18Z";extra=mirror(dot(53,76,10,white)+dot(49,73,1,c)+line("M44 76L24 80M44 79L29 87",c))+nose;break;
    case "form_fox":body=cat;extra=mirror(path("M19 38L21 9L41 22Z",c)+path("M19 62Q44 84 60 69V102Q22 100 19 62",white))+nose;break;
    case "form_star":body="M50 8Q60 -8 70 8L84 32L110 37Q125 41 113 55L95 76L101 102Q104 116 86 109L60 96L34 109Q16 116 19 102L25 76L7 55Q-5 41 10 37L36 32Z";extra=mirror(at(30,79,star,.65));break;
    case "form_penguin":
      back=mirror(path("M21 60Q1 68 5 88Q17 86 25 76Z",c));
      extra=mirror(dot(45,64,16,white))+`<ellipse cx="60" cy="84" rx="27" ry="19" fill="${white}"/>`+path("M53 71Q60 67 67 71Q60 80 53 71","#ffa63d");
      mouth="M56 83 Q60 86 64 83";break;
    case "form_axolotl":
      back=mirror([[38,-32],[54,-8],[70,16]].map(([y,r])=>`<g transform="rotate(${r} 16 ${y})"><ellipse cx="2" cy="${y}" rx="16" ry="5.5" fill="#ff8fb8"/><ellipse cx="0" cy="${y}" rx="10" ry="2" fill="#ffc4da"/></g>`).join(""));
      extra=mirror(dot(30,79,6,"#ffb3cf"));mouth="M47 75 Q60 85 73 75";break;
    case "form_lamb":
      body=fluff;back=mirror(`<ellipse cx="14" cy="50" rx="13" ry="6.5" fill="${c}" transform="rotate(28 14 50)"/>`);
      extra=mirror(dot(33,80,6,"#ffc3d6"))+dot(60,22,8,a)+dot(52,25,6,a)+dot(68,25,6,a);mouth="M55 77 Q60 81 65 77";break;
    case "form_duck":
      back=mirror(path("M18 58Q0 68 6 88Q18 84 24 72Z",c));
      extra=line("M60 21Q57 8 67 5",b,5)+line("M61 21Q66 11 75 13",b,4)
        +`<ellipse cx="60" cy="78" rx="15" ry="8.5" fill="#ffb347"/>`+path("M46 76Q60 68 74 76Q60 73 46 76","#ffd08a")+dot(56,75,1,"#c9741a")+dot(64,75,1,"#c9741a");
      mouth="M52 80 Q60 84 68 80";break;
    case "form_baepsae":
      body="M60 17C93 17 111 40 111 66C111 92 89 106 60 106C31 106 9 92 9 66C9 40 27 17 60 17Z";
      back=mirror(path("M14 56Q-4 70 6 92Q20 86 24 70Z",c))+path("M98 80L121 60Q126 57 127 63L108 90Z",c);
      extra=`<ellipse cx="60" cy="83" rx="37" ry="21" fill="${white}" opacity=".92"/>`+dot(60,19,7,a)+dot(53,22,5,a)+dot(67,22,5,a)
        +path("M55.5 70Q60 67.5 64.5 70L60 77Z","#4a3a30");
      mouth="M60 72L60 72.1";break;
    case "form_capy":
      body="M60 21C86 21 101 29 105 52C113 72 110 96 92 101Q60 110 28 101C10 96 7 72 15 52C19 29 34 21 60 21Z";
      back=mirror(dot(29,24,9,c)+dot(29,24,4.5,"#5b4038"));
      extra=`<rect x="37" y="65" width="46" height="30" rx="14" fill="${a}"/>`+dot(54,73,2.1,"#4a3328")+dot(66,73,2.1,"#4a3328")
        +dot(60,-3,10,"#ff9a3d")+dot(56.5,-6.5,2.6,"#ffc98a")+path("M60 -12Q62 -19 70 -17Q67 -10 60 -12Z","#53b982");
      mouth="M55 82 Q60 86 65 82";break;
    case "form_dragon":back=mirror(path("M39 37Q12 17 24 -8Q32 16 48 16Z","#ffd891")+path("M24 45L-4 33L5 53L-3 68L25 73",c));extra=mirror(path("M48 78L52 86L55 78Z",white)+dot(32,44,4,c)+dot(39,39,2.5,c))+at(60,32,star);break;
  }
  const eyes=type==="form_capy"?mirror(line("M40 59Q46 62 52 59",ink,3)):["form_mochi","form_cloud","form_pudding","form_seal","form_duck","form_baepsae","form_capy"].includes(type)?
    mirror(dot(46,63,4.4,ink)+dot(45,61,1.5,white)):
    mirror(dot(46,62,7.1,ink)+dot(46,65,3.6,"#82517d")+dot(44,59,2.7,white)+dot(49,64,1.4,white)+
      (type==="form_kitty"||type==="form_fox"?path("M37 55L44 57L40 63Z",ink):""));
  return {body,extra,back,mouth,eyes};
}
// 작전 헬멧 틀: 겉, 테, 레일·마운트 색
const helm=(m,d,k)=>path("M23 21Q23 -13 60 -13T97 21Z",m)+`<ellipse cx="45" cy="-3" rx="12" ry="5.5" fill="#fff" opacity=".18" transform="rotate(-26 45 -3)"/>`
  +line("M25 20H95",d,5)+mirror(`<rect x="25" y="5" width="13" height="7" rx="2" fill="${k}"/>`+dot(29,8.5,1.2,m)+dot(34,8.5,1.2,m))+`<rect x="52" y="8" width="16" height="11" rx="2.5" fill="${k}"/>`;
function accessory(id){
  const cake=dot(60,6,15,"#ff9140")+path("M59 -6Q58 -17 73 -12Q69 -5 59 -6","#53b982");
  switch(id){
    case "hat_berry":return path("M41 0Q60 -9 79 0Q78 17 60 24Q42 17 41 0","#ff547b")+path("M37 0L54 -6L58 -14L64 -6L82 1L64 4L60 12L55 4Z","#57ba75")+mirror(dot(50,8,1.8,white));
    case "hat_chef":return dot(42,2,14,white)+dot(60,-3,17,white)+dot(78,2,14,white)+path("M35 8H85V22H35Z",white)+line("M38 18H82","#e8ddec",3);
    case "hat_beret":return line("M59 -2L65 -11","#884759",5)+path("M25 20Q8 6 44 -1T96 9Q99 15 85 19Z","#e34b68")+line("M34 20H84","#ad3451",6);
    case "hat_helmet":return path("M25 20Q26 -9 60 -9T95 20Z","#ffbe21")+line("M60 -7V14","#ffe886",9)+line("M19 22H101","#efa022",7)+line("M60 1V15M53 8H67","#198661",4);
    case "hat_fried":return path("M33 19Q15 2 43 0Q57 -16 75 0Q105 7 86 20Q72 27 33 19",white)+dot(62,9,12,"#ffbd29")+dot(58,5,3,white);
    case "hat_tangerine":return cake+dot(55,0,3,white);
    case "hat_frog":return path("M24 22Q30 -6 60 -6T96 22Z","#75d69b")+mirror(dot(41,0,12,"#75d69b")+dot(41,0,8,white)+dot(41,0,4,ink))+line("M54 11Q60 16 66 11",ink);
    case "hat_shroom":return path("M18 22Q18 -16 60 -16T102 22Q60 29 18 22","#ef4961")+dot(60,-2,9,white)+mirror(dot(35,10,7,white));
    case "hat_sleep":return path("M24 22Q44 -39 101 6Q75 1 83 19","#7260da")+line("M26 20H86",white,8)+dot(100,7,9,white)+at(56,4,star,.8);
    case "hat_planet":return dot(60,-2,17,"#fa978d")+'<ellipse cx="60" cy="-2" rx="34" ry="7" fill="none" stroke="#ffc65f" stroke-width="4" transform="rotate(-18 60 -2)"/>';
    case "hat_cake":return path("M38 18V-1Q60 -7 82 -1V18Q60 23 38 18","#ffc2d4")+line("M39 8Q60 12 81 8",white,4)+line("M39 14Q60 18 81 14","#ff8fab",2.5)
      +path("M37 0Q60 -10 83 0Q81 6 77 3Q73 9 69 3Q64 9 60 3Q56 9 51 3Q47 9 43 3Q39 6 37 0",white)
      +dot(60,-11,8,"#ff4f6d")+dot(57,-12,1.1,white)+dot(62,-9,1.1,white)+dot(59,-7,1.1,white)+path("M60 -18L54 -21L60 -19L66 -22Z","#53b982");
    case "hat_flowers":{const cs=["#ffb3d1","#fff3a8","#c9b8ff","#a8e6ff"];
      return Array.from({length:7},(_,i)=>{const x=28+10.7*i,y=21-15*Math.sin(Math.PI*i/6);
        return (i<6?`<ellipse cx="${(x+5.3).toFixed(1)}" cy="${(y-3).toFixed(1)}" rx="4" ry="2" fill="#6cc47a" transform="rotate(${-40+14*i} ${(x+5.3).toFixed(1)} ${(y-3).toFixed(1)})"/>`:"")+
          at(x.toFixed(1),y.toFixed(1),Array.from({length:5},(_,k)=>`<g transform="rotate(${k*72})">${dot(0,-3.6,3.3,cs[i%4])}</g>`).join("")+dot(0,0,2.4,"#ffcf49"));}).join("");}
    case "hat_nest":return path("M37 13Q60 26 83 13Q81 23 60 25Q39 23 37 13","#c98a4b")+line("M40 15L49 19M58 21L67 18M73 16L80 14","#a86b33",1.6)
      +dot(60,3,12,"#ffdc55")+path("M58 -9Q60 -15 63 -9","#ffc12f")+dot(55.5,1,1.9,ink)+dot(64.5,1,1.9,ink)+path("M57 5H63L60 9Z","#ff8446")+dot(51.5,5,2,pink)+dot(68.5,5,2,pink);
    case "hat_rainbow":return line("M32 12A28 28 0 0 1 88 12","#ff8fa3",5)+line("M37 12A23 23 0 0 1 83 12","#ffd36b",5)+line("M42 12A18 18 0 0 1 78 12","#86e3c3",5)
      +mirror(dot(31,14,7,white)+dot(39,16,6,white)+dot(24,17,5,white));
    case "face_heartcheek":return mirror(at(33,76,heart("#ff7aa5"),.95));
    case "face_kissmark":return `<g transform="translate(87 72) rotate(-18)" opacity=".85">${path("M-7 0Q-4 -5 0 -2Q4 -5 7 0Q0 2 -7 0Z","#ff4f7b")+path("M-7 1Q0 8 7 1Q0 3 -7 1Z","#ff4f7b")}</g>`+at(97,62,heart("#ff7aa5"),.45);
    case "neck_bib":return path("M34 94Q60 104 86 94Q88 116 60 121Q32 116 34 94Z",white)+line("M35 97Q60 107 85 97","#ffb3cf",2.5)+at(60,109,heart("#ff7aa5"),.8);
    case "neck_clover":return line("M30 95Q60 113 90 95","#7fcf8f",2.5)+line("M60 109L63 118","#4fa85d",2)
      +[[-4,-4],[4,-4],[-4,4],[4,4]].map(([x,y])=>dot(60+x,108+y,4.6,"#5fc46f")).join("")+dot(60,108,2,"#9be3a6");
    case "hat_tac":return helm("#7c8a52","#5d6a3c","#3f4a2c")+dot(38,-2,4,"#6b7847")+dot(80,2,3.5,"#6b7847")+dot(72,-7,2.6,"#8d9a62")
      +`<rect x="50" y="-9" width="20" height="11" rx="2" fill="#aab87e"/>`+at(60,-3.6,heart("#ff7aa5"),.55);
    case "hat_nvg":{const lens=(x,r)=>dot(x,-10,r,"#16261d")+dot(x,-10,r-1.7,"#5dff9d")+dot(x-1.5,-11.6,1.3,white);
      return helm("#626a7c","#474d5c","#2c303b")+line("M60 9V-2","#2c303b",5)+`<rect x="33" y="-18" width="54" height="16" rx="8" fill="#2c303b"/>`
        +lens(40.5,5.6)+lens(53,6.4)+lens(67,6.4)+lens(79.5,5.6);}
    case "hat_boonie":return `<ellipse cx="60" cy="17" rx="45" ry="8.5" fill="#a9b07a"/>`+path("M36 16Q35 -10 60 -10T84 16Z","#b9c08a")
      +dot(47,0,4.5,"#7c8a52")+dot(68,-3,3.5,"#8a6f4a")+dot(75,6,3,"#7c8a52")+dot(27,17,3.4,"#7c8a52")+dot(92,16,3.6,"#8a6f4a")+dot(55,5,2.4,"#8a6f4a")+dot(42,18,2.6,"#8a6f4a")+dot(78,19,2.6,"#7c8a52")
      +line("M36.5 11Q60 17 83.5 11","#6f7d4a",4);
    case "hat_ghillie":{const g=["#6f9a4a","#8fbf5e","#5d7d3c","#a58a52"];
      const leaf=(n,x0,w,h,y0)=>Array.from({length:n},(_,i)=>{const t=i/(n-1),x=(x0+w*t).toFixed(1),y=(y0-h*Math.sin(Math.PI*t)+(i%2?3:-2)).toFixed(1);
        return `<ellipse cx="${x}" cy="${y}" rx="9" ry="4.3" fill="${g[(i+n)%4]}" transform="rotate(${(-70+140*t+(i%3-1)*24).toFixed(0)} ${x} ${y})"/>`;}).join("");
      return path("M25 21Q30 -9 60 -9T95 21Z","#648a44")+leaf(15,22,76,27,20)+leaf(9,36,48,14,17)
        +at(80,-3,Array.from({length:5},(_,k)=>`<g transform="rotate(${k*72})">${dot(0,-3.8,3.3,white)}</g>`).join("")+dot(0,0,2.5,"#ffcf49"));}
    case "hat_bigbow":return mirror(path("M56 9L45 27L55 23L59 14Z","#ff84ae")+path("M60 6Q46 -26 21 -13Q11 4 26 19Q46 18 60 6Z","#ffa6c6")
      +path("M60 6Q44 -9 28 -5Q26 6 32 13Q46 12 60 6Z","#ff84ae")+dot(33,-10,2.1,white)+dot(23,2,1.7,white)+dot(41,-10,1.7,white)+dot(27,13,1.5,white))
      +`<rect x="52.5" y="-2" width="15" height="15" rx="5.5" fill="#ff6f9f"/>`+dot(57,2,1.6,white);
    case "hat_hood":return mirror(dot(27,-1,13,"#cf9d6e")+dot(27,0,7,"#f8dcbc"))
      +path("M8 62Q6 -12 60 -12T112 62Q112 70 105 70Q98 70 98 62Q98 16 60 16T22 62Q22 70 15 70Q8 70 8 62Z","#dcab7a")
      +line("M22 62Q22 16 60 16T98 62","#f8dcbc",4)+mirror(line("M15 69Q11 79 16 87","#f8dcbc",2.2)+dot(16,91,5.2,white));
    case "face_nvg":return line("M22 56L35 60M98 56L85 60","#3f4a2c",4.5)+line("M60 52V40","#2c303b",5)+`<rect x="53.5" y="33" width="13" height="9" rx="2.5" fill="#2c303b"/>`
      +`<rect x="53" y="57" width="14" height="9" rx="3" fill="#2c303b"/>`
      +mirror(`<circle cx="46" cy="62" r="16" fill="#5dff9d" opacity=".16"/>`+dot(46,62,12.5,"#2c303b")+dot(46,62,9.2,"#16261d")+dot(46,62,7.6,"#5dff9d")+dot(46,63.5,4.4,"#9dffc6")+dot(43,59,2.2,white));
    case "face_camo":return mirror(line("M26 69L38 72","#5d6a3c",3.4)+line("M27 76L39 79","#7a5a3a",3.4));
    case "face_teary":return mirror(line("M37 54L51 49",ink,2.8)+path("M38 67Q46 72 54 67Q54 75 46 76Q38 75 38 67Z","#8fdcff")+dot(42.5,71,1.5,white)
      +path("M33 70Q29 78 33 80Q37 78 33 70Z","#8fdcff"));
    case "face_flustered":return [[90,30,20],[101,43,48],[80,22,-4]].map(([x,y,r])=>`<g transform="translate(${x} ${y}) rotate(${r})">${path("M0 -7Q6 2 0 5Q-6 2 0 -7Z","#8fdcff")+dot(-1.2,1.5,1.2,white)}</g>`).join("")
      +mirror(line("M29 79L32 73M34 80L37 74M39 81L42 75","#ff6f9f",1.8));
    case "face_twinkle":return mirror(dot(46,62,8.6,ink)+dot(46,65.5,4.6,"#7a5bd6")+dot(43,58.5,3.3,white)+dot(49.8,66,1.7,white)+at(37.5,52.5,star,.5));
    case "face_pacifier":return `<circle cx="60" cy="90" r="5.5" fill="none" stroke="#ff9fc0" stroke-width="2.8"/>`
      +`<ellipse cx="60" cy="79" rx="12.5" ry="8" fill="#bfe6ff" stroke="${white}" stroke-width="1.6"/>`+dot(60,79,4.6,"#ffe27a")+dot(58.5,77.5,1.4,white);
    case "neck_vest":return path("M33 90Q60 101 87 90L89 110Q60 122 31 110Z","#7c8a52")+line("M34 96.5Q60 107.5 86 96.5","#5d6a3c",1.6)
      +[[41.5,101.5],[54.5,104],[67.5,101.5]].map(([x,y])=>`<rect x="${x}" y="${y}" width="11" height="11.5" rx="2.2" fill="#5d6a3c"/>`+line(`M${x+.8} ${y+4}H${x+10.2}`,"#3f4a2c",1.4)+dot(x+5.5,y+6.6,1,"#c9d49a")).join("")
      +`<rect x="51.5" y="93.5" width="17" height="7.5" rx="2" fill="#e0cfa2"/>`+at(60,97.2,heart("#ff6f9f"),.42);
    case "neck_shemagh":return path("M46 102L60 121L74 102Q60 110 46 102Z","#d2ba86")+`<path d="M52 107L60 117L68 107" stroke="#7a6744" stroke-width="1.5" fill="none" stroke-dasharray="3 3"/>`
      +path("M24 90Q60 111 96 90L98 99Q60 120 22 99Z","#dcc594")+`<path d="M27 95Q60 114 93 95" stroke="#7a6744" stroke-width="1.8" fill="none" stroke-dasharray="3 3"/>`;
    case "neck_dogtag":return line("M31 93Q60 110 89 93","#b9c2d4",1.8)+`<g transform="rotate(14 65 110)"><rect x="60" y="103" width="11" height="15" rx="3.5" fill="#9aa5ba"/></g>`
      +`<g transform="rotate(-8 57 110)"><rect x="51" y="102" width="12" height="16" rx="4" fill="#e3e8f2" stroke="#9aa5ba" stroke-width="1"/>`+dot(57,105,1.1,"#9aa5ba")+line("M54.5 110H59.5M54.5 113H58.5","#9aa5ba",1.2)+"</g>";
    case "face_freckle":return mirror(dot(32,71,1.6,"#ac675d")+dot(37,74,1.6,"#ac675d")+dot(40,70,1.6,"#ac675d"));
    case "face_blush":return mirror(dot(33,76,9,"#ff91a9")+line("M29 76L31 72M34 76L36 72",white));
    case "face_whisker":return mirror(line("M26 72L39 75M26 81L39 78",ink));
    case "face_sticker":return at(87,75,star)+at(78,82,star,.45);
    case "face_sakura":return mirror(at(34,75,Array.from({length:5},(_,i)=>`<g transform="rotate(${i*72})">${dot(0,5,4,"#fff1f6")}</g>`).join("")+dot(0,0,3,"#ffac5f")));
    case "face_patch":return line("M19 50L46 62L98 35",ink,4)+dot(46,62,12,ink)+at(46,62,star,.6);
    case "face_tear":return path("M81 68Q69 86 81 86T81 68","#75d5ff")+dot(79,80,2,white);
    case "neck_bell":return line("M32 98Q60 113 88 98","#ed5856",6)+dot(60,108,10,"#ffc52b")+dot(60,110,3,ink);
    case "neck_lace":return mirror(dot(37,98,8,white)+dot(47,103,9,white)+dot(55,105,7,white))+dot(60,103,5,pink);
    case "neck_tie":return path("M51 96H69L64 104L68 113L60 120L52 113L56 104Z","#3d57a6")+line("M55 112L64 107",white);
    case "neck_pearls":return Array.from({length:11},(_,i)=>dot(30+6*i,95+12*Math.sin(i*Math.PI/10),4,white)).join("")+dot(60,110,5,"#f69acc");
    case "neck_moon":return line("M29 94Q60 117 91 94","#ffd667",3)+path("M64 98A11 11 0 1 0 70 113Q56 116 64 98","#ffd65b");
  }
  return "";
}
function buddy(id){
 const body={
 pal_chick:dot(0,0,15,"#ffdc55")+path("M-4 2H4L0 7Z","#ff8446")+line("M0 -13L-3 -18M0 -13L4 -17","#ffa02d",3),
 pal_toast:`<rect x="-14" y="-12" width="28" height="27" rx="5" fill="#ffefcc" stroke="#c87b44" stroke-width="4"/>`+dot(0,-8,6,"#ffd364"),
 pal_jelly:path("M-15 0Q-15 -16 0 -16T15 0V15L7 10L0 16L-7 10L-15 15Z","#ffb6de"),
 pal_whale:path("M-16 2Q-14 -16 0 -14T17 1L25 -5L22 6Q-13 26 -16 2","#73d8fb")+line("M0 -15Q-6 -24 -9 -17M0 -15Q6 -24 9 -17","#73d8fb",3),
 pal_boba:path("M-15 -10H15L12 16H-12Z","#e3a979")+line("M-15 -11H15",white,5)+line("M5 -15L7 -24",ink,4)+dot(-6,10,3,ink)+dot(3,8,3,ink),
 pal_ghost:path("M-15 15V-1Q-15 -16 0 -16T15 -1Q16 11 22 13L10 11L4 16L-4 12Z",white),
 pal_panda:dot(-11,-10,7,ink)+dot(11,-10,7,ink)+dot(0,0,15,white)+dot(0,4,3,ink),
 pal_hamster:dot(-10,-11,5,"#f2b07a")+dot(10,-11,5,"#f2b07a")+dot(-10,-11,2.5,pink)+dot(10,-11,2.5,pink)+dot(0,0,15,"#f7c08a")+`<ellipse cx="0" cy="7" rx="10" ry="7.5" fill="${white}"/>`+`<ellipse cx="0" cy="9" rx="3" ry="4.5" fill="#6b4a32"/>`+line("M0 6V12","#c9a37f",1),
 pal_dino:path("M12 5Q25 5 28 -4Q22 11 9 12Z","#8edc8a")+[-8,0,8].map(x=>path(`M${x-3} -13L${x} -21L${x+3} -13Z`,"#5cbf6a")).join("")+dot(0,0,15,"#8edc8a")+`<ellipse cx="0" cy="8" rx="9" ry="5" fill="#c9f2b8"/>`,
 pal_kitty:path("M-13 -6L-11 -20L-2 -13Z","#ffb877")+path("M13 -6L11 -20L2 -13Z","#ffb877")+line("M14 8Q26 6 22 -6","#ffb877",4)+dot(0,0,15,"#fff2e2")+line("M-3 -14V-9M0 -15V-9M3 -14V-9","#ffb877",1.6)+path("M-2 4H2L0 6Z",pink),
 pal_star:line("M-14 -12L-27 -20","#ffcf49",3)+line("M-15 -5L-30 -8",pink,2.5)+line("M-12 -17L-20 -28","#9fd8ff",2.5)+`<path d="M0 -16L4.7 -6.5L15.2 -4.9L7.6 2.5L9.4 12.9L0 8L-9.4 12.9L-7.6 2.5L-15.2 -4.9L-4.7 -6.5Z" fill="#ffe066" stroke="#ffe066" stroke-width="5" stroke-linejoin="round"/>`,
 pal_drone:[-1,1].map(s=>line(`M${s*8} -6L${s*17} -14`,"#8e99b3",3)+`<ellipse cx="${s*17}" cy="-16" rx="10" ry="2.6" fill="#cfe3ff" opacity=".85"/>`+dot(s*17,-15,1.6,"#8e99b3")).join("")
   +line("M-9 11L-12 17M9 11L12 17","#8e99b3",2.4)+line("M-15 17H-8M8 17H15","#8e99b3",2.4)+`<ellipse cx="0" cy="1" rx="15" ry="12" fill="#eef2fb"/>`+dot(0,8.5,2.4,"#5b6785"),
 pal_tank:`<rect x="-18" y="5" width="36" height="11" rx="5.5" fill="#4b5536"/>`+[-11,-4,4,11].map(x=>dot(x,10.5,2.6,"#8c9968")).join("")
   +line("M6 -12L21 -17","#5d6a3c",3.6)+`<rect x="-14" y="-7" width="28" height="15" rx="5" fill="#7c8a52"/>`+path("M-8 -7Q-8 -16 0 -16T8 -7Z","#8f9e62")
   +at(22,-18,Array.from({length:5},(_,k)=>`<g transform="rotate(${k*72})">${dot(0,-2.6,2.3,"#ff9fc0")}</g>`).join("")+dot(0,0,1.7,"#ffcf49")),
 pal_k9:[-1,1].map(s=>path(`M${s*9} -9Q${s*21} -12 ${s*20} 5Q${s*13} 5 ${s*10} -2Z`,"#8a5a3a")).join("")+dot(0,0,15,"#edc48f")
   +`<ellipse cx="0" cy="6.5" rx="8" ry="6" fill="${white}"/>`+path("M-2.6 3.5H2.6L0 6.5Z",ink)+path("M-2 9Q0 13 2 9Z",pink)
   +path("M-14 -8Q-14 -21 0 -21T14 -8Z","#7c8a52")+line("M-14 -8H14","#5d6a3c",3)+`<rect x="-5" y="-18" width="10" height="6.5" rx="1.5" fill="#aab87e"/>`+at(0,-14.8,heart("#ff6f9f"),.3),
 pal_onigiri:path("M0 -17Q5 -17 9 -10L16 5Q19 15 9 15H-9Q-19 15 -16 5L-9 -10Q-5 -17 0 -17Z",white)+path("M-8 7H8V15H-8Z","#2f3a33"),
 pal_bunny:[-1,1].map(s=>`<g transform="rotate(${s*12} ${s*6} -12)"><ellipse cx="${s*6}" cy="-20" rx="4.6" ry="11" fill="${white}"/><ellipse cx="${s*6}" cy="-19" rx="2.2" ry="7" fill="#ffc3d6"/></g>`).join("")+dot(0,0,15,white)+path("M-1.8 2.5H1.8L0 4.5Z",pink),
 pal_ufo:dot(0,0,15,"#a7f6ad")+`<ellipse cx="0" cy="8" rx="22" ry="7" fill="#7964db"/>`+dot(0,8,3,white)+dot(-11,7,3,pink)+dot(11,7,3,pink)
 }[id];
 return body?'<g class="moa-pal">'+at(103,95,body+dot(-6,-2,id==="pal_panda"?4:2,ink)+dot(6,-2,id==="pal_panda"?4:2,ink)+dot(-9,3,2,pink)+dot(9,3,2,pink),.93)+"</g>":"";
}
function aura(id){
 const shape={
 aura_petal:path("M0 9Q-15 -5 -3 -9L0 -5L3 -9Q15 -5 0 9",pink),
 aura_soap:'<circle r="8" stroke="#7ad6fd" stroke-width="2" fill="#aaeeff" fill-opacity=".42"/>'+dot(-3,-3,2,white),
 aura_heart:path("M0 9Q-16 -2 -8 -8Q-4 -11 0 -5Q4 -11 8 -8Q16 -2 0 9","#ff6489"),
 aura_snow:line("M0 -10V10M-9 -5L9 5M-9 5L9 -5","#79ceff",3),
 aura_spark:star,aura_note:dot(-3,6,5,"#9b74ee")+line("M1 5V-9L8 -6","#9b74ee",3),
 aura_crystal:path("M0 -11L7 0L0 11L-7 0Z","#61d8ee")+path("M0 -11L7 0H0Z",white),
 aura_nova:star+dot(8,-6,3,"#cc8bff")+dot(-8,6,3,pink),
 aura_paw:dot(0,3,5,"#ff9fc0")+dot(-5.5,-4,2.6,"#ff9fc0")+dot(0,-6.5,2.6,"#ff9fc0")+dot(5.5,-4,2.6,"#ff9fc0"),
 aura_candy:path("M-5 0L-12 -5L-12 5Z","#ffd0e2")+path("M5 0L12 -5L12 5Z","#ffd0e2")+dot(0,0,6,"#ff7aa8")+line("M-3 -2Q0 -5 3 -1Q1 3 -2 1",white,1.6),
 aura_rainbow:line("M-9 4A9 9 0 0 1 9 4","#ff8fa3",2.8)+line("M-5.5 4A5.5 5.5 0 0 1 5.5 4","#ffd36b",2.8)+line("M-2.2 4A2.2 2.2 0 0 1 2.2 4","#7fd6ff",2.4),
 aura_chevron:line("M-8 1L0 -6L8 1","#ffcf49",3.2)+line("M-8 8L0 1L8 8","#ffcf49",3.2),
 aura_leaf:path("M0 -10Q9 -2 0 10Q-9 -2 0 -10Z","#86b85c")+line("M0 -6V7","#5d7d3c",1.4),
 aura_glow:`<g transform="rotate(28)"><rect x="-5.5" y="-12.5" width="11" height="25" rx="5.5" fill="#7dffb0" opacity=".3"/><rect x="-3" y="-10" width="6" height="20" rx="3" fill="#7dffb0"/><rect x="-1.2" y="-7" width="1.8" height="9" rx=".9" fill="#fff" opacity=".8"/></g>`,
 aura_ribbon:path("M0 0L-9 -6Q-11 0 -9 6Z","#ff9fc0")+path("M0 0L9 -6Q11 0 9 6Z","#ff9fc0")+dot(0,0,2.8,"#ff6f9f")
 }[id];
 return shape?[[4,28,.8],[16,0,.6],[101,-6,.9],[119,33,.75],[5,91,.62],[86,109,.48]].map(([x,y,k],i)=>`<g class="moa-tw" style="animation-delay:${(i*.45).toFixed(2)}s">${at(x,y,shape,k)}</g>`).join(""):"";
}
function look(equip) {
  equip = equip || {};
  const skin = SKINS[equip.skin] || SKINS.skin_purple;
  const form=shape(equip.form,skin);
  let back = form.back || "", front = "";
  for (const slot of ["hat", "face", "neck"]) {
    const p = parts(equip[slot], skin);
    back += p.back || ""; front += p.front || "";
  }
  const tall = !!(equip.hat || equip.neck || equip.form || equip.pal || equip.aura);
  return {...form,skin, set: SETS[equip.set] || SETS.set_navy, back, front:front+aura(equip.aura)+buddy(equip.pal), tall};
}
// 표정 없이 지금 입은 모습만 그린 작은 그림 (메일 창 머리·대화 아이콘용)
function icon(id, equip) {
  equip = equip || {};
  const L = look(equip), vb = L.tall ? "-14 -28 148 150" : "0 0 120 120";
  const set = equip.set === "off" ? "" : `<path d="M14 62 C14 30 34 10 60 10 C86 10 106 30 106 62" stroke="${L.set}" stroke-width="5.5" fill="none" stroke-linecap="round"/>
<rect x="7" y="54" width="13" height="22" rx="6.5" fill="${L.set}"/><rect x="100" y="54" width="13" height="22" rx="6.5" fill="${L.set}"/>
<path d="M13 74 C14 92 26 97 40 95" stroke="${L.set}" stroke-width="3.6" fill="none" stroke-linecap="round"/><circle cx="42" cy="95" r="4.5" fill="${L.set}"/>`;
  return `<svg viewBox="${vb}" class="moa-icon"><defs><radialGradient id="${id}" cx="38%" cy="32%" r="75%"><stop offset="0" stop-color="${L.skin[0]}"/><stop offset=".55" stop-color="${L.skin[1]}"/><stop offset="1" stop-color="${L.skin[2]}"/></radialGradient></defs>
<g>${L.back}<path d="${L.body || 'M60 18 C88 18 104 40 104 64 C104 88 86 104 60 104 C34 104 16 88 16 64 C16 40 32 18 60 18Z'}" fill="url(#${id})"/>${L.extra || ""}
<ellipse cx="43" cy="37" rx="12" ry="6.5" fill="#fff" opacity=".45" transform="rotate(-28 43 37)"/>
${L.eyes || '<ellipse cx="46" cy="62" rx="5.2" ry="7" fill="#221e45"/><ellipse cx="74" cy="62" rx="5.2" ry="7" fill="#221e45"/><circle cx="47.8" cy="59" r="2" fill="#fff"/><circle cx="75.8" cy="59" r="2" fill="#fff"/>'}
<ellipse cx="35" cy="75" rx="6.5" ry="3.8" fill="#ff8db4" opacity=".75"/><ellipse cx="85" cy="75" rx="6.5" ry="3.8" fill="#ff8db4" opacity=".75"/>
<path d="${L.mouth || 'M53 76 Q60 83 67 76'}" stroke="#221e45" stroke-width="3.2" fill="none" stroke-linecap="round"/>
${set}${L.front}</g></svg>`;
}
window.MoaLook = {look, parts, icon, SKINS, SETS};
})();

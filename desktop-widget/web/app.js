const invoke=window.__TAURI__.core.invoke;
const win=window.__TAURI__.window.getCurrentWindow();
const $=id=>document.getElementById(id);
let pinned=false;
const safeUrl=value=>{try{const url=new URL(value,"https://ecpc-2027-system.vercel.app");return ["https:","http:"].includes(url.protocol)?url.href:null}catch{return null}};
function showStatus(message){$("status").textContent=message;$("status").classList.remove("hidden")}
function clearStatus(){$("status").classList.add("hidden")}
function node(tag,className,text){const el=document.createElement(tag);if(className)el.className=className;if(text!==undefined)el.textContent=text;return el}
function render(data){
  const content=$("content");content.replaceChildren();
  const profile=node("section","profile"),identity=node("div");
  identity.append(node("div","name",data.user.name||"متدرب ECPC"),node("div","team",data.user.team_name||"فريق ECPC"));
  profile.append(identity,node("span","profile-badge","متابعة مباشرة"));content.append(profile);
  const heading=node("div","section-heading");heading.append(node("h2","","نظرة سريعة"),node("span","","ملخص مهامك"));content.append(heading);
  const stats=node("div","stats");
  [["مهام مفتوحة",data.summary.open],["مكتملة",data.summary.completed],["متأخرة",data.summary.overdue],["موعدها اليوم",data.summary.due_today]].forEach(([label,value])=>{const card=node("div","stat");card.append(node("div","stat-label",label),node("div","stat-value",String(value??0)));stats.append(card)});
  content.append(stats);
  const signals=node("div","signals"),streak=node("div","signal");streak.append(node("span","","🔥 Streak"),node("b","",String(data.user.streak||0)));signals.append(streak);
  const solved=node("div","signal");solved.append(node("span","","Accepted اليوم"),node("b","",data.user.solved_today?"✓":"✕"));signals.append(solved);content.append(signals);
  const taskHeading=node("div","section-heading");taskHeading.append(node("h2","","أقرب المهام"),node("span","",String(data.tasks.length)+" من المهام المفتوحة"));content.append(taskHeading);
  const tasks=node("div","tasks");
  if(!data.tasks.length)tasks.append(node("div","empty","مفيش مهام مفتوحة حاليًا. حافظ على تقدمك 👏"));
  data.tasks.forEach(task=>{
    const url=(task.urls||[]).map(safeUrl).find(Boolean),card=node("div","task"+(task.is_overdue?" overdue":""));
    card.append(node("span","task-mark",task.is_overdue?"!":"↗"));
    const main=node("div","task-main");main.append(node("div","task-name",task.name||"مهمة بدون اسم"));
    const category=Array.isArray(task.category)?task.category.join("، "):(task.category||"مهمة");
    const due=task.is_overdue?"متأخرة"+(task.deadline?" · "+task.deadline:""):task.deadline?"الموعد "+task.deadline:"بدون موعد";
    main.append(node("div","task-meta",category+" · "+(task.scope==="team"?"مهمة فريق":"مهمة شخصية")+" · "+due));
    card.append(main,node("span","task-state",task.is_overdue?"متأخرة":"مفتوحة"));
    if(url)card.addEventListener("click",()=>invoke("open_external",{url}));else card.title="لا يوجد رابط لهذه المهمة";
    tasks.append(card);
  });
  content.append(tasks);$("updated").textContent="آخر تحديث: "+new Date().toLocaleTimeString("ar-EG",{hour:"2-digit",minute:"2-digit"});
}
async function refresh(){
  $("refresh").disabled=true;$("refresh").textContent="جارٍ التحديث...";
  try{const data=await invoke("refresh_data");render(data);clearStatus()}
  catch(error){showStatus(String(error));if(String(error).includes("سجّل الدخول")||String(error).includes("انتهت جلسة"))showLogin()}
  finally{$("refresh").disabled=false;$("refresh").textContent="تحديث ↻"}
}
function showLogin(){
  const content=$("content");content.replaceChildren();
  const panel=node("section","login-panel");panel.append(node("h2","","اربط حساب ECPC"),node("p","","سجّل الدخول من المتصفح الافتراضي بحسابك المسجل في المنصة. هنحفظ رمز الجهاز في مخزن Windows الآمن."));
  const button=node("button","primary-btn","تسجيل الدخول");button.addEventListener("click",login);panel.append(button);content.append(panel);
}
async function login(){
  clearStatus();$("content").replaceChildren(node("div","loading","جارٍ فتح المتصفح لإكمال تسجيل الدخول..."));
  try{await invoke("login");await refresh()}catch(error){showStatus(String(error));showLogin()}
}
$("refresh").addEventListener("click",refresh);
$("logout").addEventListener("click",async()=>{try{await invoke("logout");clearStatus();showLogin()}catch(error){showStatus(String(error))}});
$("theme").addEventListener("click",()=>{const next=document.documentElement.dataset.theme==="dark"?"light":"dark";document.documentElement.dataset.theme=next;localStorage.setItem("ecpc-desktop-theme",next);$("theme").textContent=next==="dark"?"الوضع الفاتح":"الوضع الداكن"});
$("accent").addEventListener("input",event=>{document.documentElement.style.setProperty("--accent",event.target.value);localStorage.setItem("ecpc-desktop-accent",event.target.value)});
$("pin").addEventListener("click",async()=>{pinned=!pinned;await win.setAlwaysOnTop(pinned);$("pin").classList.toggle("active",pinned);$("pin").title=pinned?"إلغاء تثبيت النافذة":"تثبيت النافذة فوق النوافذ"});
$("minimize").addEventListener("click",()=>win.minimize());$("close").addEventListener("click",()=>win.close());
$("open-dashboard").addEventListener("click",()=>invoke("open_external",{url:"https://ecpc-2027-system.vercel.app/trainee-dashboard.html"}));
document.querySelector(".topbar").addEventListener("mousedown",event=>{if(event.button===0&&!event.target.closest("button"))win.startDragging()});
const savedTheme=localStorage.getItem("ecpc-desktop-theme");if(savedTheme==="light"||savedTheme==="dark")document.documentElement.dataset.theme=savedTheme;
if(savedTheme==="dark")$("theme").textContent="الوضع الفاتح";
const savedAccent=localStorage.getItem("ecpc-desktop-accent");if(savedAccent&&/^#[0-9a-f]{6}$/i.test(savedAccent)){$("accent").value=savedAccent;document.documentElement.style.setProperty("--accent",savedAccent)}
refresh().catch(()=>showLogin());

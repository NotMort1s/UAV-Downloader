"""Dependency-free responsive UI. User content is always rendered as text."""

HTML = '''<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>UAV Downloader Web</title><link rel="stylesheet" href="/app.css"><script src="/app.js" defer></script></head>
<body><main><header><div><h1>UAV Downloader Web</h1>
<p>安全的單工下載佇列 / Your private download queue</p></div><button id="language">English</button></header>
<section id="auth"><h2 data-zh="連線至下載佇列" data-en="Connect to your queue">連線至下載佇列</h2>
<p data-zh="輸入存取權杖。僅保留在此分頁記憶體，重新整理後需重填。" data-en="Enter your access token. It stays in this tab’s memory only; reload to forget it.">輸入存取權杖。僅保留在此分頁記憶體，重新整理後需重填。</p>
<label for="token">Access token</label><div class="row"><input id="token" type="password" autocomplete="off" spellcheck="false"><button id="connect" class="primary" data-zh="連線" data-en="Connect">連線</button></div></section>
<div id="workspace" hidden><section><div class="section-head"><h2 data-zh="新增下載" data-en="Add downloads">新增下載</h2><button id="disconnect" data-zh="登出" data-en="Disconnect">登出</button></div>
<label for="urls" data-zh="影片網址（每行一個，最多 100 個）" data-en="Video URLs (one per line, up to 100)">影片網址（每行一個，最多 100 個）</label>
<textarea id="urls" rows="4" placeholder="https://jable.tv/videos/…"></textarea>
<div class="settings"><label><span data-zh="畫質" data-en="Quality">畫質</span><select id="resolution"><option value="highest">Highest</option><option>1080</option><option>720</option><option>480</option><option>360</option><option value="lowest">Lowest</option></select></label>
<label><span data-zh="片段執行緒" data-en="Segment workers">片段執行緒</span><input id="workers" type="number" min="1" max="16" value="4"></label>
<label><span data-zh="限速 MiB/s（0 不限）" data-en="Limit MiB/s (0 unlimited)">限速 MiB/s（0 不限）</span><input id="limit" type="number" min="0" max="1024" step="0.1" value="0"></label></div>
<button id="add" class="primary">加入佇列</button>
<p id="submission-status" role="status"></p>
<details id="receipt" hidden><summary data-zh="查看逐項結果" data-en="View results by URL">查看逐項結果</summary><ol id="receipt-items"></ol></details>
<p class="hint" data-zh="下載至管理者掛載的 downloads 資料夾。同時只下載一部影片；不含 Watcher、搜尋或 AI 字幕。" data-en="Files go to the administrator’s mounted downloads folder. One active video; no Watcher, search or AI subtitles.">下載至管理者掛載的 downloads 資料夾。同時只下載一部影片；不含 Watcher、搜尋或 AI 字幕。</p></section>
<section><h2 data-zh="下載佇列" data-en="Download queue">下載佇列</h2>
<div class="actions queue-controls">
<button id="history" aria-pressed="false" aria-controls="jobs">已完成紀錄（0）</button>
<button id="manage" data-zh="管理歷史紀錄" data-en="Manage history">管理歷史紀錄</button>
</div>
<p id="history-status" role="status"></p>
<dialog id="history-dialog" aria-labelledby="history-title">
<h2 id="history-title" data-zh="清理歷史紀錄" data-en="Remove history records">清理歷史紀錄</h2>
<p data-zh="選擇要移除的狀態。移除後將失去這些紀錄的日誌及重試入口，已下載的檔案會保留。" data-en="Choose which statuses to remove. Removal deletes the logs and retry actions for these records. Downloaded files are kept.">選擇要移除的狀態。移除後將失去這些紀錄的日誌及重試入口，已下載的檔案會保留。</p>
<fieldset id="history-options"><legend data-zh="移除範圍" data-en="Records to remove">移除範圍</legend></fieldset>
<p id="history-preview" role="status"></p>
<div class="actions">
<button id="close-history" autofocus data-zh="返回" data-en="Back">返回</button>
<button id="clear" class="remove" disabled data-zh="確認移除" data-en="Confirm removal">確認移除</button>
</div></dialog>
<div id="halted" hidden><p data-zh="儲存裝置錯誤：佇列已停止。確認磁碟健康與空間後再繼續。" data-en="Storage error: queue halted. Check disk health and free space before continuing.">儲存裝置錯誤：佇列已停止。確認磁碟健康與空間後再繼續。</p><button id="resume" data-zh="已檢查磁碟，繼續佇列" data-en="Disk checked — resume queue">已檢查磁碟，繼續佇列</button></div>
<div id="jobs"></div></section></div><p id="notice" role="status" aria-live="polite"></p>
<footer>Private LAN / VPN only · Token required · UAV Downloader by ALOS</footer></main></body></html>'''

CSS = '''*{box-sizing:border-box}body{margin:0;background:#f1f3f5;color:#18222d;font:15px system-ui,-apple-system,sans-serif}main{max-width:1060px;margin:auto;padding:32px 22px}header,.section-head,.row{display:flex;align-items:center;justify-content:space-between;gap:16px}header{margin-bottom:30px;align-items:flex-start}h1{font-size:30px;letter-spacing:-1px;margin:0 0 8px}h2{font-size:19px;margin:0 0 18px}p{line-height:1.6}.eyebrow{color:#226563;font-size:11px;letter-spacing:2px;font-weight:800;margin:0 0 9px}header p{margin-bottom:0;color:#526373}section{background:white;border:1px solid #dce2e8;border-radius:14px;padding:24px;margin-bottom:20px;box-shadow:0 3px 16px #152c4110}input,select,textarea{font:inherit;padding:11px;border:1px solid #c1cbd5;border-radius:7px;background:white;color:inherit;width:100%;margin-top:7px}textarea{resize:vertical;min-height:104px}input:focus,select:focus,textarea:focus{outline:2px solid #27807a;outline-offset:2px}button{font:inherit;font-weight:650;border:1px solid #c1cbd5;border-radius:7px;background:white;color:#253d50;padding:10px 15px;cursor:pointer;white-space:nowrap}button:hover{background:#eff5f5}button:disabled{opacity:.55;cursor:wait}.primary{background:#226563;color:white;border-color:#226563}.primary:hover{background:#174e4b}.row input{margin:0;min-width:0}.settings{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px;margin:18px 0}.hint,footer{font-size:12px;color:#667683}.job{border-top:1px solid #e2e7ec;padding:20px 0 4px}.job:first-child{border:0}.job-url{overflow-wrap:anywhere;font-size:14px;margin:0 0 10px}.job-head{display:flex;justify-content:space-between;gap:12px;align-items:center}.status{font-size:12px;padding:5px 9px;border-radius:5px;background:#edf1f5}.status.completed{background:#e2f3e9;color:#18623d}.status.failed,.status.interrupted{background:#fff0df;color:#815019}progress{width:100%;height:9px;accent-color:#226563;display:block;margin:16px 0 8px}.meta{font-size:12px;color:#667683}.actions{display:flex;gap:8px;flex-wrap:wrap}.actions button{padding:7px 11px;font-size:12px}details{margin:12px 0;color:#667683;font-size:12px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:12px system-ui}#halted{background:#fff1df;border-radius:9px;padding:16px;margin-bottom:16px}#notice{color:#a33c25;min-height:24px}footer{text-align:center;margin:28px 0}[hidden]{display:none!important}@media(max-width:600px){main{padding:22px 14px}h1{font-size:25px}header{gap:8px}header button{padding:8px}section{padding:18px}.settings{grid-template-columns:1fr;gap:14px}.section-head{align-items:flex-start}.section-head button{font-size:12px;padding:8px}.row{gap:8px}.job-head{align-items:flex-start;flex-direction:column}}'''

CSS += '''
.queue-controls{margin:0 0 14px}
.queue-controls [aria-pressed="true"]{background:#e2f2ee;border-color:#226563;color:#174e4b}
#submission-status:empty,#history-status:empty{display:none}
#receipt-items{padding-inline-start:24px;overflow-wrap:anywhere;line-height:1.6}
dialog{max-width:min(440px,calc(100% - 24px));max-height:calc(100% - 24px);border:1px solid #c1cbd5;border-radius:12px;padding:22px;color:inherit}
dialog::backdrop{background:#18222d88}
#history-options{border:1px solid #c1cbd5;border-radius:7px;margin:0;padding:12px}
#history-options label{display:flex;align-items:center;gap:8px;padding:5px 0}
#history-options input{width:auto;margin:0;accent-color:#226563}
.remove{color:#8b2e1d}
'''

JS = r'''"use strict";
let token = "", timer = null, language = "zh", busy = false, submitting = false;
let session = 0, refreshVersion = 0, snapshot = null, showHistory = false, removalPreview = [], receipt = null;
const $ = id => document.getElementById(id);
const say = (zh,en) => language === "zh" ? zh : en;
const labels = {pending:["等待中","Pending"],running:["下載中","Running"],cancelling:["正在取消","Cancelling"],completed:["完成","Completed"],failed:["失敗","Failed"],cancelled:["已取消","Cancelled"],interrupted:["中斷，請重試","Interrupted — retry"]};
const terminal = ["completed","failed","cancelled","interrupted"];
const localized = pair => pair[language==="zh"?0:1];
function notice(message) { $("notice").textContent = message; }
function disconnect() {
  session++;token="";snapshot=null;showHistory=false;receipt=null;
  $("token").value="";clearTimeout(timer);
  if($("history-dialog").open)$("history-dialog").close();
  $("workspace").hidden=true;$("auth").hidden=false;
  $("jobs").replaceChildren();$("receipt-items").replaceChildren();
  $("history-status").textContent="";
  renderSubmission();
}
async function api(path, body) {
  const connected=session;
  const response = await fetch(path, {method:body === undefined ? "GET" : "POST", cache:"no-store", credentials:"omit", headers:{"Authorization":"Bearer "+token,"Content-Type":"application/json"}, body:body === undefined ? undefined : JSON.stringify(body)});
  if (response.status === 401) {
    if(connected===session) {disconnect();notice(say("權杖不正確或已失效","Token is invalid or expired"));}
    throw new Error("Authentication required");
  }
  const data = await response.json();
  if (!response.ok) throw Object.assign(new Error(data.error || "Request failed"),{status:response.status});
  return data;
}
function node(tag, text, className) {const element=document.createElement(tag); if(text !== undefined)element.textContent=text;if(className)element.className=className;return element;}
function render(data) {
  snapshot=data;
  $("halted").hidden=!data.halted;
  const completed=data.jobs.filter(job=>job.status==="completed").length;
  $("history").textContent=showHistory
    ? say("返回下載佇列","Back to queue")
    : say("已完成紀錄（"+completed+"）","Completed history ("+completed+")");
  $("history").setAttribute("aria-pressed",String(showHistory));
  $("manage").disabled=busy || !data.jobs.some(job=>terminal.includes(job.status));
  const container=$("jobs"), fragment=document.createDocumentFragment();
  const openLogs=new Set(), active=document.activeElement;
  let focusedJob=null, focusedControl=null;
  for(const card of container.querySelectorAll(".job")) {
    if(card.querySelector("details").open)openLogs.add(card.dataset.jobId);
    if(card.contains(active)) {focusedJob=card.dataset.jobId;focusedControl=active.dataset.control;}
  }
  const visible=data.jobs.filter(job=>(job.status==="completed")===showHistory);
  if(!visible.length) {
    const empty=showHistory ? say("目前沒有已完成的下載。","No completed downloads yet.")
      : say("目前沒有進行中或待處理的下載。","No active downloads or items needing attention.");
    fragment.append(node("p",empty,"hint"));
  }
  for(const job of visible) {
    const card=node("article",undefined,"job"), head=node("div",undefined,"job-head");
    card.dataset.jobId=job.id;
    const title=node("p",job.url,"job-url"), label=labels[job.status]||[job.status,job.status];
    head.append(title,node("span",label[language==="zh"?0:1],"status "+job.status));card.append(head);
    const progress=node("progress");progress.max=job.total||1;if(job.total)progress.value=Math.min(job.done,job.total);else if(job.status!=="running")progress.value=job.status==="completed"?1:0;card.append(progress);
    const count=job.total ? Math.floor(job.done)+" / "+Math.floor(job.total)+" "+job.unit : say("等待來源或進度","Waiting for source/progress");
    card.append(node("p",count+" · "+(job.speed_bps/1048576).toFixed(2)+" MiB/s · "+job.resolution,"meta"));
    const actions=node("div",undefined,"actions");
    if(["pending","running"].includes(job.status)) {const button=node("button",say("取消","Cancel"));button.dataset.control="cancel";button.onclick=()=>action("/api/cancel",{id:job.id});actions.append(button);}
    if(terminal.includes(job.status)) {
      const label=job.status==="completed"?say("再次下載","Download again"):say("重試","Retry");
      const button=node("button",label);button.dataset.control="retry";
      button.onclick=()=>action("/api/retry",{id:job.id});actions.append(button);
    }
    card.append(actions);
    const details=node("details"), summary=node("summary",say("事件紀錄","Event log"));
    details.open=openLogs.has(job.id);summary.dataset.control="log";
    details.append(summary,node("pre",job.logs.join("\n")));card.append(details);fragment.append(card);
  }
  container.replaceChildren(fragment);
  if(focusedJob) {
    const card=Array.from(container.querySelectorAll(".job")).find(item=>item.dataset.jobId===focusedJob);
    if(card) {
      const target=Array.from(card.querySelectorAll("[data-control]")).find(item=>item.dataset.control===focusedControl);
      (target||card.querySelector("summary")).focus({preventScroll:true});
    } else $("history").focus({preventScroll:true});
  }
}
async function refresh() {
  clearTimeout(timer);if(!token)return;
  const connected=session, version=++refreshVersion;
  const current=()=>connected===session && version===refreshVersion;
  try {const data=await api("/api/queue");if(current())render(data);}
  catch(error) {if(current())notice(error.message);}
  finally {if(current() && token)timer=setTimeout(refresh,2000);}
}
async function action(path,body,complete=()=>notice(""),failure=error=>notice(error.message)) {
  if(busy || !token)return;
  busy=true;
  const connected=session;
  try {
    const result=await api(path,body);
    if(connected===session) {complete(result);void refresh();}
  } catch(error) {
    if(connected===session)failure(error);
  } finally {
    busy=false;
    $("manage").disabled=!snapshot?.jobs.some(job=>terminal.includes(job.status));
  }
}
$("connect").onclick=async()=>{
  const connected=++session;
  token=$("token").value.trim();$("token").value="";
  try {
    const data=await api("/api/queue");if(connected!==session)return;
    $("auth").hidden=true;$("workspace").hidden=false;notice("");
    render(data);timer=setTimeout(refresh,2000);
  } catch(error) {if(connected===session) {token="";notice(error.message);}}
};
$("token").onkeydown=event=>{if(event.key==="Enter")$("connect").click();};
$("disconnect").onclick=()=>{disconnect();notice("");};

function removeAcceptedLines(editor, before, accepted) {
  const current=editor.value.split("\n");
  const unchanged=editor.value===before.join("\n");
  const once=lines=>{
    const counts=new Map();
    for(const line of lines)counts.set(line,(counts.get(line)||0)+1);
    return counts;
  };
  const originalCounts=once(before), currentCounts=once(current);
  const acceptedText=new Set(accepted.filter(i=>originalCounts.get(before[i])===1).map(i=>before[i]));
  // When duplicate lines cannot be attributed to the submitted snapshot, keep them.
  const remove=unchanged ? new Set(accepted) : new Set(current.flatMap((line,i)=>
    currentCounts.get(line)===1 && acceptedText.has(line)?[i]:[]));
  if(remove.size) {
    const remap=position=>{
      let source=0, target=0;
      for(const [i,line] of current.entries()) {
        const span=line.length+1;
        if(position<source+span)return target+(remove.has(i)?0:position-source);
        source+=span;
        if(!remove.has(i))target+=span;
      }
      return target;
    };
    const start=remap(editor.selectionStart), end=remap(editor.selectionEnd);
    const direction=editor.selectionDirection;
    editor.value=current.filter((_,i)=>!remove.has(i)).join("\n");
    editor.setSelectionRange(start,end,direction);
  }
  return accepted.filter(i=>!unchanged && currentCounts.has(before[i])).length-remove.size;
}
function renderSubmission() {
  const add=$("add");
  add.disabled=submitting;
  add.textContent=submitting?say("提交中…","Submitting…"):say("加入佇列","Add to queue");
  const status=$("submission-status"), details=$("receipt");
  details.hidden=!receipt?.results;
  if(submitting) {status.textContent=say("正在提交這批網址。可以繼續編輯。","Submitting this batch. You can keep editing.");return;}
  if(!receipt) {status.textContent="";return;}
  if(receipt.message) {status.textContent=localized(receipt.message);return;}
  const count=receipt.results.filter(result=>result.id).length;
  const failed=receipt.results.length-count;
  status.textContent=say("已加入 "+count+" 項，未加入 "+failed+" 項。","Added "+count+" · Not added "+failed+".");
  if(receipt.ambiguous>0)status.textContent+=" "+say("來源不明的重複行已保留，請核對後再提交。","Check the remaining duplicate lines before submitting again.");
  $("receipt-items").replaceChildren(...receipt.results.map((result,i)=>node("li",
    receipt.urls[i]+" · "+(result.id?say("已加入","Added"):say("未加入。檢查網址與設定。","Not added. Check the URL and settings.")))));
}
$("add").onclick=async()=>{
  if(busy || submitting || !token)return;
  const editor=$("urls"), before=editor.value.split("\n");
  const entries=before.map((line,i)=>({url:line.trim(),i})).filter(entry=>entry.url);
  if(!entries.length || entries.length>100) {
    receipt={message:["請輸入 1 至 100 個網址","Enter 1 to 100 URLs"]};renderSubmission();return;
  }
  const settings={resolution:$("resolution").value,max_workers:Number($("workers").value),speed_limit_mib:Number($("limit").value)};
  const urls=entries.map(entry=>entry.url);
  const connected=session;
  receipt=null;submitting=true;$("receipt").open=false;renderSubmission();notice("");
  try {
    await action("/api/queue",{jobs:urls.map(url=>({url,...settings})),partial:true},({results})=>{
      if(!Array.isArray(results) || results.length!==entries.length ||
         !results.every(result=>typeof result?.id==="string" || typeof result?.error==="string"))throw new Error("Missing batch receipt");
      const accepted=entries.filter((_,i)=>results[i].id).map(entry=>entry.i);
      receipt={results,urls,ambiguous:removeAcceptedLines(editor,before,accepted)};
      submitting=false;renderSubmission();
    },error=>{
      receipt={message:error.status===400 || error.status===413
        ? ["未能提交這批網址。請檢查佇列容量、網址長度或下載設定。","Batch rejected. Check queue capacity, URL lengths or download settings."]
        : ["未收到提交確認。輸入已保留，請先核對佇列。","Submission could not be confirmed. Your input is kept. Check the queue before trying again."]};
    });
  } finally {
    submitting=false;
    if(connected!==session)receipt=null;
    renderSubmission();
  }
};

$("history").onclick=()=>{if(snapshot){showHistory=!showHistory;render(snapshot);}};
function updateRemoval() {
  const states=Array.from($("history-options").querySelectorAll("input:checked")).map(input=>input.value);
  const count=removalPreview.filter(job=>states.includes(job.status)).length;
  $("clear").disabled=!count;
  $("history-preview").textContent=say("已選 "+count+" 筆紀錄","Selected records: "+count);
  return states;
}
$("manage").onclick=()=>{
  if(!snapshot || busy)return;
  removalPreview=snapshot.jobs.filter(job=>terminal.includes(job.status)).map(({id,status})=>({id,status}));
  const legend=$("history-options").querySelector("legend");
  $("history-options").replaceChildren(legend,...terminal.map(status=>{
    const count=removalPreview.filter(job=>job.status===status).length;
    const option=node("input");option.type="checkbox";option.value=status;option.disabled=!count;
    option.onchange=updateRemoval;
    const label=node("label");label.append(option,node("span",localized(labels[status])+" ("+count+")"));return label;
  }));
  updateRemoval();$("history-dialog").showModal();
};
$("close-history").onclick=()=>$("history-dialog").close();
$("clear").onclick=async()=>{
  if(busy)return;
  const states=updateRemoval();
  const targets=removalPreview.filter(job=>states.includes(job.status));
  if(!targets.length)return;
  $("history-dialog").close();
  const status=$("history-status");
  status.textContent=say("正在移除所選紀錄…","Removing selected records…");
  await action("/api/clear",{targets},({removed})=>{
    const skipped=targets.length-removed;
    const result=say("已移除 "+removed+" 筆紀錄。","Removed "+removed+(removed===1?" record.":" records."));
    status.textContent=result+(skipped?say(" 已略過 "+skipped+" 筆已變動的紀錄。"," Skipped "+skipped+" changed."):"");
  },error=>{
    status.textContent=say("未能確認清理結果，請查看最新佇列。","Removal could not be confirmed. Check the latest queue.");
    if(error.status===503)notice(error.message);
  });
};
$("resume").onclick=()=>{if(confirm(say("已確認磁碟健康及剩餘空間？","Have you checked disk health and free space?")))action("/api/resume",{});};
$("language").onclick=()=>{language=language==="zh"?"en":"zh";document.documentElement.lang=language==="zh"?"zh-Hant":"en";$("language").textContent=language==="zh"?"English":"繁體中文";for(const element of document.querySelectorAll("[data-zh]"))element.textContent=element.dataset[language];renderSubmission();if(snapshot)render(snapshot);};
'''

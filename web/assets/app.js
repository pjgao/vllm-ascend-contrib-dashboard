'use strict';
const $=id=>document.getElementById(id), E=Charts.esc;
const views={overview:'团队总览',members:'成员对比',groups:'中心组',areas:'代码区域',delivery:'交付健康度',about:'数据说明'};
const icon={overview:'▦',members:'♧',groups:'▤',areas:'◇',delivery:'◷',about:'ⓘ'};
const colors={quantization:'#585bc7',pooling:'#008779',spec_decode:'#cf742c',qwen_perf:'#9561c5',engineering:'#4b8b3b',public:'#84929e',unassigned:'#84929e',other:'#84929e'};
const names={commits:'主干提交',prs:'合并 PR',merged_pr:'合并 PR',coauthored_pr:'联署 PR',backport_pr:'回合 PR',reviews:'评审 PR',reviewed_pr:'评审 PR',active_members:'活跃人数',active_weeks:'活跃周',net_loc:'净增行',tests:'测试改动'};
const reason={login:'登录名',alias:'别名',noreply:'匿名邮箱',github:'GitHub 账号'}, origin={none:'公共',inferred:'自动推断',override:'人工指定',fallback:'公共（无明确方向）'};
const fmt=v=>v==null?'—':typeof v==='number'?v.toLocaleString('zh-CN',{maximumFractionDigits:2}):String(v);
const pct=v=>(100*v).toFixed(1)+'%';
const sum=a=>a.reduce((n,v)=>n+(v||0),0);
const asNumber=v=>typeof v==='number'?v:(typeof v==='string'&&/^-?[\d,]+(\.\d+)?$/.test(v.trim())?Number(v.replaceAll(',','')):null);
const asDate=v=>typeof v==='string'&&/^\d{4}(-\d{2})?(-\d{2})?$/.test(v.trim())?v.trim():null;
function compareValues(x,y){
  if(x==null&&y==null)return 0;
  if(x==null)return -1; if(y==null)return 1;
  const nx=asNumber(x),ny=asNumber(y);
  if(nx!==null&&ny!==null)return nx-ny;
  const dx=asDate(x),dy=asDate(y);
  if(dx&&dy)return dx<dy?-1:dx>dy?1:0;
  return String(x).localeCompare(String(y),'zh-CN');
}
const total=a=>a.includes(null)?null:sum(a);
const panel=(title,body)=>`<section class="panel"><h2>${E(title)}</h2>${body}</section>`;
const chart=s=>s;
const kpi=(l,v)=>'<div class="kpi"><span>'+E(l)+'</span><strong>'+E(fmt(v))+'</strong></div>';
const legend=()=>'';

// 周数据 -> 月数据：x 轴统一用「年-月」，不再出现第几周
function monthBuckets(){
  const map=new Map();
  [...sel].sort((a,b)=>a-b).forEach(i=>{
    const key=d.week_starts[i].slice(0,7);
    if(!map.has(key))map.set(key,[]);
    map.get(key).push(i);
  });
  return [...map].map(([label,idx])=>({label,idx}));
}
const monthLabels=()=>monthBuckets().map(m=>m.label);
function byMonth(values){
  return monthBuckets().map(m=>{
    const picked=m.idx.map(i=>values[i]);
    if(picked.every(v=>v==null))return null;
    return picked.reduce((a,v)=>a+(v??0),0);
  });
}
const option=(v,l,sel)=>`<option value="${E(v)}" ${v===sel?'selected':''}>${E(l)}</option>`;
const memberLink=m=>`<a href="#/member/${encodeURIComponent(m.github)}">${E(m.name)}</a>`;
// 界面上凡是"人"的地方一律显示姓名，登录名只在数据说明的身份映射表里作为依据出现
const nameOf=login=>{const hit=(data&&data.members||[]).find(m=>m.github===login);return hit?hit.name:(login||'—')};
const prLink=p=>`<a href="https://github.com/${E(data.meta.repo)}/pull/${Number(p.number)}" target="_blank" rel="noopener">#${Number(p.number)} · ${E(p.title)}</a>`;
let data,d,people,route,selectedGroup='',query='',metric='commits',mask=true;
let range={key:'m12',from:'',to:''}, sel=new Set();
let tables={}, settings={},selected=new Set(), drafts={};
const scoreFor=m=>selectedGroup ? m.group_score : m.score;
const groupIds=m=>(m.groups&&m.groups.length?m.groups.map(g=>g.id):['public']);
const groupLabel=m=>(m.groups&&m.groups.length?m.groups.map(g=>g.label).join(' / '):'公共');
// 一个人可以属于多个组：首个为主方向，其余按占比列出
const groupChips=m=>((m.groups&&m.groups.length)?m.groups.map((g,i)=>
  `<span class="chip">${i===0?'<b>'+E(g.label)+'</b>':E(g.label)} <small>${g.source==='override'?'指定':pct(g.confidence)}</small></span>`
).join(' '):'<span class="chip">公共</span>');
const metricSum=k=>people.length?total(people.map(m=>mval(m,k))):k==='reviewed_pr'&&d.team.metrics[k]==null?null:0;
const series=(ms,k)=>d.weeks.map((_,i)=>{
  if(!sel.has(i))return null;
  if(!ms.length)return k==='reviews'?null:0;
  return total(ms.map(m=>(m.weekly[k]||[])[i]??0));
});
const addDays=(iso,n)=>{const x=new Date(iso+'T00:00:00Z');x.setUTCDate(x.getUTCDate()+n);return x.toISOString().slice(0,10)};
const RANGES={m1:'本月',m3:'近 3 个月',m6:'近 6 个月',ytd:'今年',m12:'近 12 个月',all:'全部（52 周）',custom:'自定义…'};
function rangeBounds(){
  const today=data.meta.head_date, d0=new Date(today+'T00:00:00Z');
  const shift=months=>{
    const x=new Date(Date.UTC(d0.getUTCFullYear(),d0.getUTCMonth()-months,d0.getUTCDate()));
    return x.toISOString().slice(0,10);
  };
  switch(range.key){
    case 'm1': return [`${today.slice(0,7)}-01`,today];
    case 'm3': return [shift(3),today];
    case 'm6': return [shift(6),today];
    case 'ytd': return [`${today.slice(0,4)}-01-01`,today];
    case 'm12': return [shift(12),today];
    case 'custom': return [range.from||data.week_starts[0],range.to||today];
    default: return [data.week_starts[0],today];
  }
}
function rangeFromHash(){
  const q=location.hash.split('?')[1];
  if(!q)return false;
  const p=new URLSearchParams(q);
  const from=p.get('from'),to=p.get('to'),key=p.get('r');
  if(from||to){range.key='custom';range.from=from||range.from;range.to=to||range.to;return true}
  if(key&&RANGES[key]){range.key=key;return true}
  return false;
}
const isFullRange=()=>range.key==='all'||range.key==='m12';
// 团队提交占全仓的比例：分子分母都用主干 git 提交，按所选周切片
function shareBlock(){return d.share&&d.share.total_commits?d.share:null}
function shareSum(key){
  const blk=shareBlock(); if(!blk)return null;
  return [...sel].reduce((a,i)=>a+((blk[key]||[])[i]??0),0);
}
function shareRatio(){
  const blk=shareBlock(); if(!blk)return d.quality.team_commit_share;
  const team=[...sel].reduce((a,i)=>a+sum((blk.areas||[]).map(x=>(x.team_weekly||[])[i]??0)),0);
  const total=[...sel].reduce((a,i)=>a+sum((blk.areas||[]).map(x=>(x.total_weekly||[])[i]??0)),0);
  return total?team/total:0;
}
function areaShareRows(){
  const blk=shareBlock(); if(!blk)return [];
  return blk.areas.map(a=>({
    name:a.label,
    team:[...sel].reduce((s,i)=>s+((a.team_weekly||[])[i]??0),0),
    total:[...sel].reduce((s,i)=>s+((a.total_weekly||[])[i]??0),0),
    color:colors[a.id]||colors.other,
  })).map(r=>({...r,ratio:r.total?r.team/r.total:0}));
}
function computeSel(){
  const [from,to]=rangeBounds();
  const idx=[];
  data.week_starts.forEach((ws,i)=>{if(ws>=from&&ws<=to)idx.push(i)});
  sel=new Set(idx.length?idx:[data.week_starts.length-1]);
  return [from,to];
}
// 按所选时间段重算可从周序列聚合的指标；评审/联署/回合/评分按整窗统计
function mval(m,k){
  const w=m.weekly||{}, keys=[...sel];
  const s=arr=>keys.reduce((a,i)=>a+((arr||[])[i]??0),0);
  switch(k){
    case 'commits': return s(w.commits);
    case 'merged_pr': return s(w.prs);
    case 'loc_add': return s(w.loc_add);
    case 'loc_del': return s(w.loc_del);
    case 'net_loc': return s(w.loc_add)-s(w.loc_del);
    case 'tests': return s(w.tests);
    case 'docs': return s(w.docs);
    case 'active_weeks': return keys.filter(i=>(w.active||[])[i]).length;
    default: return m.metrics[k];
  }
}
function heading(title){const [from,to]=rangeBounds();const full=range.key==='all'||range.key==='m12';
  return `<div class="headline"><h1>${E(title)}</h1><small>${E(from)} 至 ${E(to)} · ${monthLabels().length} 个月${full?'（仓库快照 '+E(data.meta.head_date)+'）':''}</small></div>`}
function areaRows(){
  return d.areas.map(a=>({name:a.label,values:byMonth(d.weeks.map((_,i)=>(sel.has(i)?sum(people.map(m=>(m.area_weekly[a.id]||[])[i]??0)):null)))}));
}
function change(values,n){
  const recent=values.slice(-n),prior=values.slice(-2*n,-n);
  if(prior.length!==n||recent.includes(null)||prior.includes(null)||sum(prior)===0)return '—';
  const delta=(sum(recent)/sum(prior)-1)*100;return (delta>0?'+':'')+delta.toFixed(0)+'%';
}
function trends(ms,keys){
  const raw=keys.map(k=>({name:names[k],values:series(ms,k==='active_members'?'active':k)}));
  const ss=raw.map(s=>({name:s.name,values:byMonth(s.values)}));
  return chart(Charts.line(monthLabels(),ss,{smooth:true,movingAverage:true,period:3,height:300}))+
    '<small>按月份聚合；虚线为 3 个月移动平均，可拖动缩放。环比：'+raw.map(s=>`${s.name} ${change(s.values,7)}（近 7 周 / 前 7 周）`).join('　')+'</small>';
}
function overview(){
  const months=monthLabels();
  const keep=Math.max(0,months.length-12);
  const ss=d.groups.filter(g=>g.id!=='unassigned'&&g.id!=='public').map(g=>({name:g.label,color:colors[g.id],values:byMonth(series(people.filter(m=>groupIds(m).includes(g.id)),'prs')).slice(keep)}));
  const [rFrom,rTo]=rangeBounds();
  const latest=d.team.latest_prs
    .filter(p=>p.merged_at>=rFrom&&p.merged_at<=rTo&&people.some(m=>m.github===p.login))
    .sort((a,b)=>((b.add+b.del)-(a.add+a.del))||(b.number-a.number))
    .slice(0,5);
  return heading('团队总览')+'<div class="cards">'+[
    ['名单成员',people.length],['合并 PR',(isFullRange()&&!(selectedGroup||query))?d.team.metrics.merged_pr:metricSum('merged_pr')],['主干提交',metricSum('commits')],
    ['评审 PR',metricSum('reviewed_pr')],['活跃人周',metricSum('active_weeks')],['身份匹配覆盖',pct(d.quality.identity_coverage)],['团队提交占比',pct(shareRatio())]
  ].map(([l,v])=>kpi(l,v)).join('')+'</div>'+
    (isFullRange()
      ? '<p class="muted">合并 PR 含发布分支回合（约 '+fmt(sum(people.map(m=>m.metrics.backport_pr||0)))+' 个），回合不产生主干提交，所以「合并 PR」和「主干提交」本来就不相等。</p>'
      : '<p class="muted">所选时间段内：合并 PR '+fmt(metricSum('merged_pr'))+' 个（成员合计）、主干提交 '+fmt(metricSum('commits'))+' 次。回合、联署、评审与贡献分按整窗 52 周统计，不随时间范围变化。</p>')+
    panel('投入趋势（按月）',trends(people,['prs','commits','reviews','active_members']))+
    '<div class="grid">'+panel('近十二个月各组合并 PR',chart(Charts.stacked(months.slice(keep),ss,{height:300})))+
    panel('代码区域热度（按月份）',chart(Charts.heatmap(months,areaRows(),{height:260})))+'</div>'+
    panel('代表 PR · 所选时间段内按改动量',prTable(latest));
}
function prTable(rows){
  return table('prs',[['title','合并 PR',p=>p.title,prLink],['login','作者',p=>nameOf(p.login)],
    ['area','区域',p=>d.areas.find(a=>a.id===p.area)?.label||'—'],['add','新增行'],['del','删除行'],['merged_at','合并日期']],rows);
}
function table(id,cols,rows,options={}){
  const st=settings[id]??={hidden:new Set(options.hidden||[]),key:options.sort||'',dir:options.sort?-1:0};
  const visible=cols.filter(c=>!st.hidden.has(c[0]));
  const val=(r,c)=>c[2]?c[2](r):r[c[0]];
  const column=cols.find(c=>c[0]===st.key);
  const sorted=[...rows];
  if(column&&st.dir) sorted.sort((a,b)=>st.dir*compareValues(val(a,column),val(b,column)));
  tables[id]={visible,sorted,val};
  return `<div class="actions"><small class="muted">点击表头排序（数字、日期均按大小/时间排）</small><details><summary>显示列</summary>${cols.map(c=>`<label class="inline"><input type="checkbox" data-col="${id}" value="${E(c[0])}" ${st.hidden.has(c[0])?'':'checked'}>${E(c[1])}</label>`).join('')}</details><button data-csv="${id}">导出 CSV</button></div>
    <div class="scroll"><table><thead><tr>${visible.map(c=>`<th aria-sort="${st.key===c[0]&&st.dir?(st.dir>0?'ascending':'descending'):'none'}"><button data-sort="${id}" value="${E(c[0])}">${E(c[1])} ${st.key===c[0]&&st.dir?(st.dir>0?'↑':'↓'):'↕'}</button></th>`).join('')}</tr></thead><tbody>${sorted.map(r=>'<tr>'+visible.map(c=>'<td>'+(c[3]?c[3](r):E(fmt(val(r,c))))+'</td>').join('')+'</tr>').join('')}</tbody></table></div>${rows.length?'':'<p class="empty">暂无数据</p>'}`;
}
const flags={newcomer:'窗口内首次活跃不足 90 天',stall:'近期投入中断',inactive:'暂无活动记录',open_only:'仅有进行中的 PR',left:'已离队',none:'—'};
function badges(m){return m.flags.map(f=>'<span class="chip '+(f==='stall'?'risk':'')+'">'+E(flags[f])+'</span>').join(' ')}
function members(){
  const dims=['merged_pr','pr_loc','tests_docs','reviewed_pr','active_weeks','module_breadth'];
  const ss=people.filter(m=>selected.has(m.github)).map(m=>({name:m.name,values:dims.map(k=>scoreFor(m).components[k].norm)}));
  const cols=[['pick','对比',m=>Number(selected.has(m.github)),m=>`<input type="checkbox" aria-label="对比 ${E(m.name)}" data-pick="${E(m.github)}" ${selected.has(m.github)?'checked':''} ${!selected.has(m.github)&&ss.length>=4?'disabled':''}>`],
    ['name','成员',m=>m.name,memberLink],['groups','组（可多）',m=>groupLabel(m),groupChips],['merged_pr','合并 PR',m=>mval(m,'merged_pr')],['backport_pr','回合＊',m=>m.metrics.backport_pr],['coauthored_pr','联署＊',m=>m.metrics.coauthored_pr],...['commits','net_loc','tests','reviewed_pr','active_weeks'].map(k=>[k,names[k],m=>mval(m,k)]),
    ['score','贡献分',m=>scoreFor(m).total],['flags','活动提示',m=>m.flags.map(f=>flags[f]).join(' '),badges]];
  const bp=sum(people.map(m=>m.metrics.backport_pr||0)), mm=metricSum('merged_pr');
  const teamPr=(isFullRange()&&!(selectedGroup||query))?d.team.metrics.merged_pr:mm;
  const note=isFullRange()
    ? '<p class="muted">合并 PR '+fmt(teamPr)+' 个（其中发布分支回合约 '+fmt(bp)+' 个）；主干提交 '+fmt(metricSum('commits'))
      +' 次。两者不必相等：回合只合进发布分支、不产生主干提交；一个 PR 也可能包含多条提交。'
      +'　＊ 回合/联署/评审与贡献分按整窗（52 周）统计。</p>'
    : '<p class="muted">所选时间段内：合并 PR '+fmt(mm)+' 个（成员合计）、主干提交 '+fmt(metricSum('commits'))+' 次。'
      +'　＊ 回合/联署/评审与贡献分按整窗（52 周）统计，不随时间范围变化。</p>';
  return heading('成员对比')+panel('成员明细',note+table('members',cols,people,{sort:'merged_pr',hidden:['score']}))+
    panel(selectedGroup?'组内六维贡献对比':'团队六维贡献对比',ss.length>=2?chart(Charts.radar(['产出','体量','测试','协作','持续','广度'],ss,{height:340})):'<p class="muted">在表中选择 2 至 4 名成员，查看归一化后的贡献构成。</p>');
}
function detail(login){
  const m=d.members.find(m=>m.github===login);if(!m)return heading('未找到成员')+'<a href="#/members">返回成员对比</a>';
  const areaSel=d.areas.map(a=>({name:a.label,color:colors[a.id],
    value:sum([...sel].map(i=>(m.area_weekly[a.id]||[])[i]??0))}));
  const mix=areaSel.some(x=>x.value>0)?areaSel:null;
  const parts=Object.entries(scoreFor(m).components).map(([k,v])=>({...v,label:d.metric_docs.find(x=>x.key===k)?.label||k}));
  const opening=m.search_counts.opened||0, merged=mval(m,'merged_pr')||0;
  const msg=!mval(m,'commits')&&!merged
    ? '<p class="notice warning">'+(opening?'有 '+opening+' 个进行中的 PR，尚无合入记录。':'暂无代码产出记录。请核对提交别名、跨仓产出和评审记录。')+'</p>'
    : '';
  const left=m.left_at?'<p class="notice">已离队：只统计 '+E(m.left_at)+' 之前的贡献，之后的提交与 PR 不计入。</p>':'';
  const ghLink=m.github?`<a href="https://github.com/${E(m.github)}" target="_blank" rel="noopener">GitHub 主页</a>`:'';
  const meta='工号 '+E(mask?'••••'+m.empno.slice(-4):m.empno)+' <button id="mask">'+(mask?'显示':'隐藏')+'完整工号</button> · 组：'+((m.groups||[]).map(g=>E(g.label)+' '+(g.source==='override'?'指定':pct(g.confidence))).join(' · ')||'公共')+(ghLink?' · '+ghLink:'');
  const areaName=k=>(d.areas.find(a=>a.id===k)||{}).label||(k==='other'?'其他/公共':k);
  const basisList=Object.entries(m.areas||{}).filter(([,v])=>v>0.02).sort((a,b)=>b[1]-a[1]);
  const basis='<p class="muted">方向判定依据：'+basisList.map(([k,v])=>E(areaName(k))+' '+pct(v)).join(' · ')
    +(m.metrics.eng_pr?(' · <b>CI/文档/测试类 PR '+fmt(m.metrics.eng_pr)+' 个（'+
      pct(m.metrics.eng_pr/(m.metrics.merged_pr||1))+'）→ 工程能力</b>'):'')
    +'（综合 PR 标题、描述、提交标题与代码文件加权；测试/文档不计入文件票）'
    +(m.group.source==='inferred'&&m.group.confidence<0.4?'　<span class="chip risk">置信度偏低，建议人工确认</span>':'')+'</p>';
  const pmv=(d.pm&&d.pm.members&&d.pm.members[m.github])||null;
  const pmLine=pmv?'<p class="muted">评审画像：合并 '+fmt(pmv.merged)+' · 团队评审 '+fmt(pmv.team_reviewed)
    +'（覆盖 '+(pmv.review_coverage==null?'—':pct(pmv.review_coverage))+'）· 首评等待 '
    +(pmv.review_wait_days==null?'—':pmv.review_wait_days+' 天')+' · 返工 '+fmt(pmv.revert_pr)
    +' · 在途 '+fmt(pmv.open_prs)+'（最老 '+fmt(pmv.open_oldest_days)+' 天）</p>':'';
  const searchInfo=m.search_counts.opened!=null||m.search_counts.reviewed!=null
    ? '<p>GitHub 搜索计数（按 PR 创建日期） · 发起 '+fmt(m.search_counts.opened)+' · 参与评审 '+fmt(m.search_counts.reviewed)+'</p>' : '';
  return heading(m.name)+panel('成员记录',left+'<p>'+meta+'</p>'+basis+pmLine+'<p>首末活跃　'+E(m.first_activity||'—')+' 至 '+E(m.last_activity||'—')+'　'+badges(m)+'</p>'+searchInfo+msg)+
    '<div class="grid">'+panel('提交日历（按月份）',chart(Charts.calendar(m.daily_commits,[d.week_starts[0],data.meta.head_date])))+
    panel('投入趋势（按月）',trends([m],['commits','prs','reviews']))+panel('代码区域分布',chart(Charts.donut(mix,{height:260})))+
    panel('主要模块 · 按提交数',chart(Charts.bar(m.modules.map(x=>({name:x.module,value:x.commits})),{height:Math.max(160,m.modules.length*26+30)})))+'</div>'+
    panel(selectedGroup?'组内贡献构成':'贡献构成','<details><summary>展开原始值、归一化与权重</summary>'+table('parts',[['label','指标'],['raw','评分输入'],['norm','归一化'],['weight','权重',x=>x.weight,x=>pct(x.weight)],['contrib','加权贡献']],parts)+'<p>贡献分合计　'+fmt(scoreFor(m).total)+'</p></details>')+
    panel('代表 PR · 按增删行数',prTable(m.top_prs
      .filter(p=>p.merged_at>=rangeBounds()[0]&&p.merged_at<=rangeBounds()[1])
      .map(p=>({...p,login:m.github}))))+
    panel('原始提交','<details><summary>查看 '+mval(m,'commits')+' 次提交</summary>'+table('commits',[
      ['date','提交日期'],['subject','标题'],['sha','提交记录',c=>c.sha,c=>`<a href="https://github.com/${E(data.meta.repo)}/commit/${E(c.sha)}" target="_blank" rel="noopener">${E(c.sha.slice(0,10))}</a>`]
    ],m.commit_records)+'</details>');
}
function groups(){
  const gs=d.groups.map(g=>({...g,ms:people.filter(m=>groupIds(m).includes(g.id))})).filter(g=>(!selectedGroup||selectedGroup===g.id)&&(g.id!=='unassigned'||g.ms.length));
  const peak=Math.max(1,...people.map(m=>mval(m,metric)||0));
  const rows=gs.map(g=>({name:g.label,color:colors[g.id],value:g.ms.length?total(g.ms.map(m=>mval(m,metric))):g.metrics[metric]==null?null:0}));
  const all=d.team.weekly.commits;
  const ss=gs.filter(g=>g.id!=='unassigned').map(g=>({name:g.label,color:colors[g.id],values:series(g.ms,'commits').map((v,i)=>Number((100*v/(all[i]||1)).toFixed(1)))}));
  return heading('中心组')+panel('组间对比','<label>比较指标 <select id="metric">'+['commits','merged_pr','reviewed_pr','active_weeks'].map(k=>option(k,names[k],metric)).join('')+'</select></label>'+chart(Charts.bar(rows,{height:Math.max(180,rows.length*38)})))+
    '<div class="grid">'+gs.map((g,i)=>{
      const ranked=[...g.ms].sort((a,b)=>(mval(b,metric)||0)-(mval(a,metric)||0));
      return panel(g.label,'<p>'+g.ms.length+' 名成员（一人可属多组，会重复计） · 合并 PR '+fmt(sum(g.ms.map(m=>mval(m,'merged_pr'))))+' · 提交 '+sum(g.ms.map(m=>mval(m,'commits')))+' · 评审＊ '+fmt(rows[i].value==null&&metric==='reviewed_pr'?null:g.ms.length?total(g.ms.map(m=>mval(m,'reviewed_pr'))):g.metrics.reviewed_pr)+' · 活跃人周 '+sum(g.ms.map(m=>mval(m,'active_weeks')))+'</p><p class="muted">'+names[metric]+'总量 '+fmt(rows[i].value)+' · 人均 '+fmt(rows[i].value==null?null:rows[i].value/(g.ms.length||1))+'</p><p>主要贡献者　'+(ranked.filter(m=>mval(m,metric)>0).slice(0,3).map(memberLink).join('、')||'—')+'</p>'+chart(Charts.bar(ranked.map(m=>({name:m.name,value:mval(m,metric),color:colors[g.id]})),{sharedMax:peak,height:Math.max(140,ranked.length*26+30)})));
    }).join('')+'</div>'+panel('各组提交份额（按月，占全团队 %）',chart(Charts.line(monthLabels(),ss.map(s=>({name:s.name,values:byMonth(s.values)})))));
}
function areas(){
  const gs=d.groups.filter(g=>!selectedGroup||g.id===selectedGroup);
  const rows=d.areas.map(a=>({name:a.label,values:gs.map(g=>sum(people.filter(m=>groupIds(m).includes(g.id)).map(m=>sum(m.area_weekly[a.id]))))}));
  const shares=areaShareRows();
  const sharePanel=shares.length?panel('各领域提交占比（团队 / 全仓）',
    '<p class="muted">分子分母都用主干 git 提交，按所选时间段统计；「提交」= 默认分支上的非机器人提交。</p>'+
    chart(Charts.bar(shares.map(r=>({name:r.name,value:+(r.ratio*100).toFixed(1),color:r.color})),{height:Math.max(150,shares.length*34)}))+
    '<div class="scroll"><table><thead><tr><th>领域</th><th>团队提交</th><th>全仓提交</th><th>占比</th></tr></thead><tbody>'+
    shares.map(r=>`<tr><td>${E(r.name)}</td><td>${fmt(r.team)}</td><td>${fmt(r.total)}</td><td><b>${pct(r.ratio)}</b></td></tr>`).join('')+
    `<tr><td><b>合计</b></td><td><b>${fmt(sum(shares.map(r=>r.team)))}</b></td><td><b>${fmt(sum(shares.map(r=>r.total)))}</b></td><td><b>${pct(shareRatio())}</b></td></tr>`+
    '</tbody></table></div>'):'';
  return heading('代码区域')+sharePanel+panel('区域 × 月份 · 提交数',chart(Charts.heatmap(monthLabels(),areaRows(),{height:260})))+
    panel('区域 × 中心组 · 提交数',chart(Charts.heatmap(gs.map(g=>g.label),rows,{height:240})))+
    '<div class="grid">'+d.areas.map(a=>{
      const owners=people.filter(m=>a.owner_files[m.github]).sort((x,y)=>a.owner_files[y.github]-a.owner_files[x.github]);
      const hits=owners.map(m=>a.owner_files[m.github]),all=sum(hits);let acc=0,bus=0;
      while(acc<all/2)acc+=hits[bus++];
      const ratio=all?hits[0]/all:0;
      return panel(a.label,'<small>近 90 天与所选窗口交集 · 文件改动人次</small>'+
        chart(Charts.bar(owners.slice(0,5).map(m=>({name:m.name,value:a.owner_files[m.github],color:colors[a.id]})),{height:150}))+
        '<p>'+owners.slice(0,5).map(memberLink).join('、')+'</p><p class="'+(ratio>.7?'danger':'muted')+'">首位占比 '+(all?pct(ratio):'—')+' · 半数改动覆盖人数 '+fmt(all?bus:null)+' · HHI '+fmt(all?sum(hits.map(v=>(v/all)**2)):null)+'</p>');
    }).join('')+'</div>';
}
function delivery(){
  const pm=d.pm||{}, rows=(pm.open_list||[]);
  const buckets=[['le100','≤100 行'],['b100_400','101–400'],['b400_1000','401–1000'],['gt1000','>1000 行']];
  const nameByLogin={};
  (d.members||[]).forEach(m=>{nameByLogin[m.github]=m.name});
  const topReviewers=Object.entries((pm.review_load||{}).by_member||{})
    .map(([login,n])=>({login,name:nameByLogin[login]||login,n}))
    .sort((a,b)=>b.n-a.n).slice(0,10);
  const memberRows=Object.entries(pm.members||{}).map(([login,v])=>{
    const m=d.members.find(x=>x.github===login)||{name:login,groups:[]};
    return {name:m.name,login,...v};
  }).filter(r=>r.merged>0||r.open_prs>0);
  const cols=[['name','成员',r=>r.name,r=>memberLink({github:r.login,name:r.name})],
    ['merged','合并 PR',r=>r.merged],['team_reviewed','团队评审',r=>r.team_reviewed],
    ['human_reviewed','人类评审',r=>r.human_reviewed],
    ['review_coverage','团队评审覆盖',r=>r.review_coverage,r=>r.review_coverage==null?'—':pct(r.review_coverage)],
    ['team_review_wait_days','团队首评(天)',r=>r.team_review_wait_days],
    ['review_wait_days','首评等待(天)',r=>r.review_wait_days],['revert_pr','返工(revert)',r=>r.revert_pr],
    ['pr_median_size','PR 中位行',r=>r.pr_median_size],['huge_pr','>1000 行',r=>r.huge_pr],
    ['open_prs','在途',r=>r.open_prs],['open_oldest_days','最老(天)',r=>r.open_oldest_days]];
  const longTail=[['name','负责人',r=>r.name],['number','PR',r=>r.number,r=>`<a href="${E(r.url)}" target="_blank" rel="noopener">#${r.number}</a>`],
    ['title','标题',r=>r.title],['created_at','创建日期',r=>r.created_at],['age_days','挂账(天)',r=>r.age_days]];
  return heading('交付健康度')+
    '<div class="cards">'+[
      ['团队评审覆盖',pm.review_coverage!=null?pct(pm.review_coverage):'—'],
      ['人类评审覆盖',pm.human_review_coverage!=null?pct(pm.human_review_coverage):'—'],
      ['团队首评中位',pm.team_review_wait_days!=null?pm.team_review_wait_days+' 天':'—'],
      ['首评等待(人类)',pm.review_wait_days!=null?pm.review_wait_days+' 天':'—'],
      ['返工率',pm.revert_rate!=null?pct(pm.revert_rate):'—'],
      ['PR 中位行数',pm.pr_size?pm.pr_size.median:'—'],
      ['>1000 行占比',pm.pr_size?pct(pm.pr_size.gt1000_ratio):'—'],
      ['评审 Top1 占比',pm.review_load?pct(pm.review_load.top1_share):'—'],
      ['评审 HHI',pm.review_load?fmt(pm.review_load.hhi):'—'],
      ['在途 PR / 最老',(pm.open_prs??'—')+' / '+(pm.open_oldest_days!=null?pm.open_oldest_days+' 天':'—')]
    ].map(([l,v])=>kpi(l,v)).join('')+'</div>'+
    '<p class="muted">「团队评审」= 该 PR 至少收到一次名单内成员的评审；「人类评审」= 至少一次真人评审（含上游社区，已排除 gemini-code-assist 等机器人）；'
    +'「首评等待」= PR 创建到第一次真人/团队评审的天数（中位）；「返工」= 标题含 revert 的合并 PR；「在途」= 仍处于 open 的 PR 与最老挂账天数。</p>'+
    panel('成员评审与返工画像',table('pm',cols,memberRows,{sort:'merged'}))+
    '<div class="grid">'+
    panel('PR 规模分布（团队）',
      chart(Charts.bar(buckets.map(([k,label])=>({name:label,value:(pm.pr_size.buckets||{})[k]||0})),{height:180}))+
      '<p class="muted">中位 '+fmt(pm.pr_size.median)+' 行 · P90 '+fmt(pm.pr_size.p90)+' 行 · >1000 行占 '+pct(pm.pr_size.gt1000_ratio)+
      '（大 PR 的评审成本高，建议拆到 400 行以内）</p>')+
    panel('评审负载分布',
      chart(Charts.bar(topReviewers.map(r=>({name:r.name,value:r.n,color:'#585bc7'})),{height:Math.max(160,topReviewers.length*26)}))+
      '<p class="muted">全年 '+fmt(pm.review_load.total)+' 次评审 · Top1 占 '+pct(pm.review_load.top1_share)+
      ' · Top5 占 '+pct(pm.review_load.top5_share)+' · HHI '+fmt(pm.review_load.hhi)+
      '（HHI > 0.25 视为过度集中）</p>')+
    '</div>'+
    panel('长尾 PR · 按挂账天数（Top '+(rows.length)+'）',table('pmopen',longTail,rows,{sort:'age_days'}));
}
function about(){
  const q=d.quality,meta=data.meta;
  const dictionaries=[['label','指标'],['formula','计算口径'],['note','说明']];
  const identityCols=[['name','成员',m=>m.name,memberLink],['github','GitHub'],['aliases','配置别名',m=>(drafts[m.github]||m.identity.configured_aliases).join('、'),
    m=>`<input data-alias="${E(m.github)}" aria-label="${E(m.name)}的别名" value="${E((drafts[m.github]||m.identity.configured_aliases).join(', '))}">`],
    ['matched_by','命中依据及置信度',m=>m.identity.records.map(r=>(r.matched_by==='github'?nameOf(r.name):r.name)+(r.email?' / '+r.email:'')+'（'+reason[r.matched_by]+' '+pct(r.confidence)+'，'+r.commits+' 次）').join('；')||'—'],
    ['commits','命中提交',m=>m.identity.commits]];
  const unassigned=[['name','作者'],['email','邮箱'],['commits','提交数'],['suggest','拼音建议'],['merge','添加别名',r=>'',
    r=>`<select data-merge="${E(r.name)}" aria-label="将作者添加至成员"><option value="">合并到…</option>${data.members.map(m=>option(m.github,m.name,'')).join('')}</select>`]];
  return heading('数据说明')+panel('来源与新鲜度','<p>'+E(meta.repo)+' · '+E(meta.head_sha)+' · 仓库提交日期 '+E(meta.head_date)+'</p><p>生成时间 '+E(meta.generated_at)+' · 耗时 '+fmt(meta.elapsed_ms)+' 毫秒</p><p>身份匹配覆盖 '+pct(q.identity_coverage)+'（'+fmt(q.members_with_commits)+' / '+fmt(data.members.length)+' 人有活动记录）· 团队提交占比 '+pct(shareRatio())+'（主干 git 提交口径） · '+(meta.source_mode==='github'?'社区其他作者提交 ':'未归属提交 ')+fmt(meta.counts.unassigned_commits)+'</p><p>'+E(meta.source_mode==='git'?'本地 Git':'Git 与 GitHub')+' · '+E(data.quality.warnings.join('；'))+'</p>')+
    panel('指标字典',table('dict',dictionaries,d.metric_docs))+panel('成员身份映射','<p class="muted">按姓名展示；GitHub 账号是映射依据，默认隐藏，可在「显示列」里打开。</p>'+table('identity',identityCols,people,{hidden:['github']}))+
    panel('全仓未归属作者 · 前 30',q.unassigned_authors.length?table('unknown',unassigned,q.unassigned_authors):'<p class="muted">当前为 GitHub 在线模式，按账号直接归属，没有未归属作者。切到本地 Git 模式（--no-github）时会列出社区外部作者，用于发现漏配的团队成员。</p>')+
    panel('别名修改片段','<p class="muted">编辑别名或选择未归属作者后，可复制相应成员的别名字段回名单。</p><textarea id="yaml" aria-label="名单修改片段" readonly></textarea><button id="copy">复制片段</button>')+
    panel('口径与已知缺口','<p>零提交可能源自身份别名、跨仓开发或以评审和设计为主的工作。窗口内首次活跃仅用于提示新人线索。身份匹配覆盖看的是"名单里有多少人能在仓库历史中找到提交"；团队提交占比是团队提交数除以全仓提交数，本仓库以社区外部贡献为主，占比低是正常现象，不代表数据缺失。</p><p>评审数据缺失时显示 —，相应分项不贡献分值。搜索计数按 PR 创建时间限定，无法还原评审日期。仓库快照之后的活动需刷新本地仓库后重新采集。</p><p>此看板仅采集代码与评审行为。'+E(d.disclaimer)+'</p>');
}
function yaml(){
  const field=$('yaml');if(field)field.value=Object.entries(drafts).map(([login,list])=>'# '+login+'\naliases: '+JSON.stringify(list)).join('\n\n');
}
function render(){
  const [path]=location.hash.split('?');
  const [,view='overview',id='']=path.split('/');
  route=Object.hasOwn(views,view)||view==='member'?view:'overview';
  d=data;
  if(rangeFromHash())syncDates();
  computeSel();
  people=d.members.filter(m=>(!selectedGroup||groupIds(m).includes(selectedGroup))&&(!query||(m.name+' '+m.github).toLowerCase().includes(query)));
  tables={};
  document.querySelector('nav').innerHTML=Object.entries(views).map(([k,l])=>`<a class="${(route==='member'?'members':route)===k?'active':''}" href="#/${k}"><i>${icon[k]}</i>${l}</a>`).join('');
  const low=d.quality.identity_coverage<d.quality.threshold;
  const stale=(Date.now()-Date.parse(data.meta.generated_at))/3600000>data.meta.max_stale_hours;
  $('quality').innerHTML=`<div class="notice ${low||stale?'warning':''}">身份匹配覆盖 ${pct(d.quality.identity_coverage)}（${fmt(d.quality.members_with_commits)}/${fmt(data.members.length)} 人有活动）· 团队提交占全仓 ${pct(d.quality.team_commit_share)}。${low?'仍有成员未匹配到提交，人员对比前建议先核对身份别名。':''}${stale?'快照已超过刷新期限。':''}<a href="#/about">查看数据说明</a></div>`;
  $('main').innerHTML=({overview,members,groups,areas,delivery,about,member:()=>detail(id)})[route]();
  if(Charts.flush)Charts.flush();
  yaml();
}
function download(id){
  const {visible,sorted,val}=tables[id];
  const quote=v=>{
    let value=String(v??'—');
    if(typeof v==='string' && /^[=+@\-\t\r]/.test(value)) value="'"+value;
    return '"'+value.replaceAll('"','""')+'"';
  };
  const lines=[visible.map(c=>c[1]),...sorted.map(r=>visible.map(c=>val(r,c)))];
  const blob=new Blob(['\ufeff',lines.map(r=>r.map(quote).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'});
  const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='团队贡献-'+id+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function syncDates(){
  const [from,to]=rangeBounds();
  const custom=range.key==='custom';
  document.querySelectorAll('.range-date').forEach(el=>el.hidden=!custom);
  $('from').value=range.from||from;
  $('to').value=range.to||to;
  $('from').max=data.meta.head_date; $('to').max=data.meta.head_date;
}
function bind(){
  $('range').onchange=e=>{
    range.key=e.target.value;
    if(range.key==='custom'){const [f,t]=rangeBounds();range.from=range.from||f;range.to=range.to||t;}
    syncDates();render();
  };
  $('from').onchange=e=>{range.from=e.target.value;range.key='custom';$('range').value='custom';syncDates();render()};
  $('to').onchange=e=>{range.to=e.target.value;range.key='custom';$('range').value='custom';syncDates();render()};
  $('group').onchange=e=>{selectedGroup=e.target.value;if(route==='member')location.hash='/members';render()};
  $('query').oninput=e=>{query=e.target.value.trim().toLowerCase();if(query&&route!=='members')location.hash='/members';render()};
  $('main').onchange=e=>{
    const t=e.target,s=t.dataset;
    if(s.col){
      const hidden=settings[s.col].hidden;
      if(!t.checked && tables[s.col].visible.length===1){t.checked=true;return}
      t.checked?hidden.delete(t.value):hidden.add(t.value);
    }
    else if(s.pick){t.checked?selected.add(s.pick):selected.delete(s.pick)}
    else if(t.id==='metric')metric=t.value;
    else if(s.alias){drafts[s.alias]=t.value.split(/[,，、]/).map(x=>x.trim()).filter(Boolean);yaml();return}
    else if(s.merge&&t.value){const m=data.members.find(m=>m.github===t.value);drafts[t.value]=[...new Set([...(drafts[t.value]||m.identity.configured_aliases),s.merge])]}
    else return;
    render();
    if(s.col){const menu=document.querySelector('[data-col="'+s.col+'"]')?.closest('details');if(menu)menu.open=true}
  };
  $('main').onclick=e=>{
    const t=e.target,s=t.dataset;
    if(s.sort){const st=settings[s.sort];st.dir=st.key!==t.value?1:st.dir===1?-1:st.dir===-1?0:1;st.key=t.value;const opened=t.closest('details[open]');render();if(opened){const section=document.querySelector('[data-sort="'+s.sort+'"]')?.closest('details');if(section)section.open=true}}
    else if(s.csv)download(s.csv);
    else if(t.id==='mask'){mask=!mask;render()}
    else if(t.id==='copy'){const f=$('yaml');f.select();if(navigator.clipboard)navigator.clipboard.writeText(f.value).catch(()=>document.execCommand('copy'));else document.execCommand('copy')}
  };
  addEventListener('hashchange',render);
}
// 启动入口
(async()=>{
  try{
    const response=await fetch('./data/dataset.json');if(!response.ok)throw Error();
    data=await response.json();
    $('range').innerHTML=Object.entries(RANGES).map(([k,l])=>option(k,l,range.key)).join('');
    syncDates();
    $('group').innerHTML=option('','全部中心组','')+data.groups.map(g=>option(g.id,g.label,'')).join('');
    $('repository').textContent=data.meta.repo.replace('/', ' / ');
    $('stamp').textContent='更新于 '+data.meta.generated_at.slice(0,19).replace('T',' ');
    bind();render();
  }catch(error){$('main').innerHTML='<h1>本地数据尚未就绪</h1><p>请先运行 <code>python3 pipeline/run_all.py</code>，随后刷新本页。</p>';console.error(error)}
})();

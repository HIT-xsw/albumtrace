"""Single-file offline report. All untrusted strings remain text nodes."""

import base64
import csv
import hashlib
import json


STATUS = {
    "matched": "内容匹配", "missing": "缺少副本", "transcode_review": "转码待查",
    "extra": "目标独有", "duplicate_extra": "多余重复", "issue": "扫描或清单异常",
}
DATE = {
    "na": "未配对", "equal": "时刻一致", "unknown": "日期待核",
    "suspected_swap": "疑似串用", "mismatch": "日期不符",
}
COLUMNS = {
    "status": "核对结果", "date_status": "日期结果", "batch": "原件批次或异常位置",
    "source_path": "原件相对路径或异常路径", "target_path": "目标相对路径",
    "source_metadata": "原件日期来源", "source_date": "原件时间原值",
    "source_utc": "原件时间 UTC", "target_metadata": "目标日期来源",
    "target_date": "目标时间原值", "target_utc": "目标时间 UTC",
    "candidate": "待核线索", "reason": "说明", "renamed": "已改名",
    "name_collision": "同名异物", "size": "字节", "sha256": "SHA-256",
    "source_copies": "原件份数", "target_copies": "目标份数",
}


def _safe_cell(value):
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, str):
        start = value.lstrip().lstrip("\ufeff").lstrip()
        if value.startswith(("\t", "\n", "\r")) or start.startswith(tuple("=+-@＝＋－＠")):
            return "'" + value
    return value


def _write_csv(file, report):
    writer = csv.writer(file, quoting=csv.QUOTE_ALL)
    writer.writerow(COLUMNS.values())
    for item in report["rows"]:
        row = dict(item, status=STATUS[item["status"]], date_status=DATE[item["date_status"]])
        writer.writerow([_safe_cell(row[field]) for field in COLUMNS])
    for event in report["issues"]:
        row = dict(status=STATUS["issue"], batch=event["batch"], source_path=event["path"],
                   reason=event["detail"])
        writer.writerow([_safe_cell(row.get(field, "")) for field in COLUMNS])


_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-__HASH__'; base-uri 'none'; form-action 'none'">
<title>AlbumTrace · 相册迁移核对单</title>
<style>
:root{--ink:#132e33;--muted:#526968;--rule:#d7e0df;--teal:#006557;--paper:#fbfcf8;--rust:#973714}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);
font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif}main{max-width:1250px;margin:auto;padding:24px 4% 56px}
header{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--rule);padding-bottom:13px}
.brand{font-weight:750;font-size:18px;letter-spacing:.4px}.mark{display:inline-block;background:var(--teal);
border:2px solid white;outline:1px solid var(--teal);width:19px;height:15px;box-shadow:-4px 4px 0 #e6b96a;margin:0 12px 0 4px}
h1{font-size:clamp(26px,3vw,36px);letter-spacing:.02em;margin:24px 0 0}p{margin:4px 0 10px}
small,.muted,summary{color:var(--muted);font-size:13px}summary{cursor:pointer}details{margin:10px 0;overflow-wrap:anywhere}
.cards{display:grid;grid-template-columns:repeat(5,1fr);gap:10px;margin:20px 0 12px}
.cards button{text-align:left;padding:14px;background:#fff;height:100%;border:1px solid var(--rule)}
.cards button:first-child{background:var(--teal);color:white}.cards button:first-child small{color:#ddf2ef}
.cards button:hover,.cards button.active{outline:2px solid var(--teal)}.cards small{display:block}
strong{display:block;font-size:30px;line-height:1.3;font-weight:650;letter-spacing:-1px;margin:5px 0}
input,select,button{font:inherit;color:inherit;background:white;border:1px solid #b4c4c3;padding:8px 12px;border-radius:8px}
button,select{cursor:pointer}button:hover{background:#e8f4ee}button:disabled{opacity:.5;cursor:default}
:focus-visible{outline:3px solid #2e948d;outline-offset:2px}.tool{display:flex;gap:10px;flex-wrap:wrap;margin:20px 0 12px}
input{flex:1;min-width:190px}#issues{color:var(--rust);background:#fff2e8;border-color:#e6c3a7}
nav{display:flex;align-items:center;gap:8px;margin:12px 0}nav span{margin-right:auto}nav button{font-size:13px;padding:5px 10px}
article{border-top:1px solid var(--rule);padding:16px 2px;overflow-wrap:anywhere}
article:last-child{border-bottom:1px solid var(--rule)}.cols{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin:9px 0}
.tag{display:inline-block;margin-right:6px;padding:2px 8px;border-radius:5px;color:var(--teal);background:#ddf2e9;font-size:13px}
.warn{color:var(--rust);background:#ffebd9}.neutral{color:#496059;background:#edf0ee}
b,code{display:block;white-space:pre-wrap}code{font:13px/1.7 ui-monospace,monospace}
article details{font-size:13px}article p{margin-bottom:0}.foot{margin-top:22px}
@media(max-width:760px){.cards{grid-template-columns:repeat(2,1fr)}.cards button:first-child{grid-column:1/-1}
.cards button{padding:10px}.cols{grid-template-columns:1fr;gap:7px}input{flex-basis:100%}select{min-width:0;flex:1}main{padding-top:15px}}
</style></head>
<body><main>
<header><div class="brand"><i class="mark"></i>AlbumTrace</div><small>离线核对单 · 只读</small></header>
<h1>相册迁移核对</h1>
<p id="intro"></p>
<details><summary>查看批次、目标目录与核对规则</summary><div id="origins"></div>
<p>每份原件只配对一个等字节副本，按大小和 SHA-256 确认。改名可以匹配，内容改变后只提供线索。时间依据原件 JSON 与目标日期清单，统一换算到 UTC。疑似串用也可能来自人工改期。</p></details>
<div class="cards" id="cards"></div>
<p class="muted">仅统计成功读取的支持格式。跳过、读取失败、格式变化或转码均可能影响数量，清理原件前请另行复核。</p>
<div class="tool"><input id="query" type="search" aria-label="搜索" placeholder="搜索路径、批次、日期、指纹或原因">
<select id="kind" aria-label="按内容或日期筛选"></select><button id="reset">重置</button>
<button id="issues">异常</button></div>
<nav><span id="count" aria-live="polite"></span><button id="prev">上一页</button><button id="next">下一页</button></nav>
<section id="list"></section>
<p class="foot muted">报告包含本地路径和日期，请妥善保存。同目录提供 report.csv 与 report.json。</p>
<noscript>交互核对单需要 JavaScript。也可在同一目录打开 report.csv。</noscript>
</main><script type="application/json" id="data">__DATA__</script>
<script>__SCRIPT__</script></body></html>"""


_SCRIPT = """
"use strict";
const el = id => document.getElementById(id);
const {data:d, statuses, dates} = JSON.parse(el("data").textContent);
const s = d.summary;
const node = (parent,tag,text,css) => {
  const n=document.createElement(tag); if (text!==undefined) n.textContent=text;
  if(css) n.className=css; parent.append(n); return n;
};
el("intro").textContent="原件 "+s.source_files+" 份，目标 "+s.target_files+" 份。点击数字查看明细。";
for(const [key,path] of Object.entries({...d.sources,"目标":d.target,"日期清单":d.manifest||"未提供"}))
  node(el("origins"),"code",key+"  "+path);
const modes = {
 all:["全部记录",()=>true], attention:["需要复核",r=>r.status!=="matched"||r.date_status!=="equal"||r.name_collision],
 matched:["内容匹配",r=>r.status==="matched"], missing:["缺少副本（含转码）",r=>["missing","transcode_review"].includes(r.status)],
 extra:["多出副本（含重复）",r=>["extra","duplicate_extra"].includes(r.status)],
 duplicate:["多余重复",r=>r.status==="duplicate_extra"], transcode:["转码待查",r=>r.status==="transcode_review"],
 rename:["已改名",r=>r.renamed], collision:["同名异物",r=>r.name_collision],
 mismatch:["日期不符（含疑似串用）",r=>["mismatch","suspected_swap"].includes(r.date_status)],
 swap:["疑似串用",r=>r.date_status==="suspected_swap"], unknown:["日期待核",r=>r.date_status==="unknown"],
 equal:["时刻一致",r=>r.date_status==="equal"], issue:["扫描或清单异常",r=>r.status==="issue"]
};
const records = d.rows.concat(d.issues.map(i=>({status:"issue",batch:i.batch,source_path:i.path,reason:i.detail})));
const kind=el("kind"), query=el("query"), grid=el("list");
for(const [key,[label]] of Object.entries(modes)) node(kind,"option",label).value=key;
const cards=[
 ["matched","内容匹配",s.matched,"其中改名 "+s.renamed+" 份"],
 ["missing","缺少副本",s.missing,"含转码待查 "+s.transcode_review+" 份"],
 ["extra","多出副本",s.extra,"含多余重复 "+s.duplicate_extra+" 份"],
 ["mismatch","日期不符",s.date_mismatch,"含疑似串用 "+s.date_swap_suspected+" 份"],
 ["unknown","日期待核",s.date_unknown,"时区或证据不足"]
];
for(const [mode,title,count,hint] of cards){
 const btn=node(el("cards"),"button",title); btn.dataset.mode=mode;
 node(btn,"strong",count); node(btn,"small",hint);
 btn.onclick=()=>filter(mode);
}
function showItem(row){
 const a=node(grid,"article");
 const badge=(text,css)=>node(a,"span",text,"tag "+css);
 badge(statuses[row.status],row.status==="matched"?"":"warn");
 if(row.status==="issue"){
  node(a,"b",row.batch+" · "+row.source_path); node(a,"p",row.reason); return;
 }
 if(row.date_status!=="na") badge(dates[row.date_status],row.date_status==="equal"?"":"warn");
 if(row.renamed) badge("已改名","neutral");
 if(row.name_collision) badge("同名异物","neutral");
 const cols=node(a,"div",undefined,"cols");
 for(const side of ["source","target"]){
  const div=node(cols,"div");
  node(div,"small",side==="source"?"原件 "+row.batch:"目标");
  node(div,"b",row[side+"_path"]||"—");
  if(row[side+"_utc"]) node(div,"code",row[side+"_utc"]);
 }
 node(a,"p",row.reason);
 if(row.candidate) node(a,"p","待核线索 · "+row.candidate);
 const evidence=node(a,"details"); node(evidence,"summary","查看时间原值、来源和完整指纹");
 node(evidence,"code","原件 "+(row.source_date||"—")+"  "+row.source_metadata);
 node(evidence,"code","目标 "+(row.target_date||"—")+"  "+row.target_metadata);
 node(evidence,"code",row.size+" 字节 · SHA-256 "+row.sha256);
}
let matches=[], page=0;
const step=40;
function draw(){
 const total=Math.max(1,Math.ceil(matches.length/step));
 el("count").textContent=matches.length+" 条 · 第 "+(page+1)+" / "+total+" 页";
 el("prev").disabled=page===0; el("next").disabled=page+1>=total;
 grid.replaceChildren();
 if(!matches.length) node(grid,"p","没有符合当前条件的记录。","muted");
 matches.slice(page*step,(page+1)*step).forEach(showItem);
}
function filter(mode){
 if(mode) kind.value=mode;
 const key=query.value.trim().toLowerCase();
 const test=modes[kind.value][1];
 matches=records.filter(r=>test(r)&&(!key||Object.values(r).some(v=>String(v).toLowerCase().includes(key))));
 for(const btn of el("cards").children) btn.classList.toggle("active",btn.dataset.mode===kind.value);
 page=0; draw();
}
el("issues").textContent="异常 "+s.issues;
el("issues").onclick=()=>filter("issue"); el("prev").onclick=()=>{page--;draw()};
el("next").onclick=()=>{page++;draw()}; el("reset").onclick=()=>{query.value="";filter("all")};
kind.onchange=()=>filter(); query.oninput=()=>filter(); filter("all");
"""


def write_report(root, report):
    safe_data = json.dumps({"data": report, "statuses": STATUS, "dates": DATE},
                           ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    checksum = base64.b64encode(hashlib.sha256(_SCRIPT.encode()).digest()).decode()
    html = (_HTML.replace("__HASH__", checksum).replace("__SCRIPT__", _SCRIPT)
            .replace("__DATA__", safe_data))
    with (root / "report.csv").open("x", encoding="utf-8-sig",
                                    errors="backslashreplace", newline="") as file:
        _write_csv(file, report)
    with (root / "report.html").open("x", encoding="utf-8", newline="\n") as file:
        file.write(html)
    with (root / "report.json").open("x", encoding="utf-8",
                                     errors="backslashreplace", newline="\n") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")

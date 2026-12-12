# douyin_declare.py —— 抖音「自主声明」：点 radio 的 label 再点确定（2026-11-05 方法）
# 用法: python douyin_declare.py "内容由AI生成"   不带参数只打印当前状态
import sys, json, time, os
sys.path.insert(0, r"D:\嘎嘎大鱼\工具\界面反射")
from _cdp import CDP, pick_page
def log(m): print(m, flush=True)

STATE = r"""(() => { const b=document.body.innerText.replace(/\s+/g," "); const m=b.match(/自主声明[^ ]{0,20}/); return { hint: m?m[0]:null, hasDeclare: b.includes("自主声明") }; })()"""

p = pick_page(9222, "creator.douyin.com") or pick_page(9222)
c = CDP(p["webSocketDebuggerUrl"])
print("state:", json.dumps(c.eval(STATE), ensure_ascii=False))
want = sys.argv[1] if len(sys.argv) > 1 else None
if not want: c.close(); raise SystemExit(0)

openjs = "(()=>{const es=[...document.querySelectorAll('div,span')].filter(e=>(e.innerText||'').trim()==='自主声明');if(!es.length)return 'NO';es[es.length-1].click();return 'ok'})()"
log("打开声明面板: " + str(c.eval(openjs)))
time.sleep(2)

# 点 radio 的 label（点文字节点不生效），再点确定
pickjs = "(()=>{const want=%s;const radios=[...document.querySelectorAll('input[type=radio]')];for(const r of radios){const lb=r.closest('label')||(r.id?document.querySelector('label[for=\''+r.id+'\']'):null);const t=lb?(lb.innerText||'').trim():'';if(t.includes(want)){if(lb){lb.click()}else{r.click()}return 'clicked:'+t.slice(0,20)}}return 'NO_LABEL'})()" % json.dumps(want, ensure_ascii=False)
log("选声明: " + str(c.eval(pickjs)))
time.sleep(1.5)
okjs = "(()=>{const es=[...document.querySelectorAll('button,div,span')].filter(e=>(e.innerText||'').trim()==='确定'&&e.offsetParent!==null);if(!es.length)return 'NO_OK';es[es.length-1].click();return 'ok'})()"
log("点确定: " + str(c.eval(okjs)))
time.sleep(2)
print("after:", json.dumps(c.eval(STATE), ensure_ascii=False))
d = r"D:\嘎嘎大鱼\训练\ui-detect\shots\抖音"
q = os.path.join(d, time.strftime("%Y%m%d"), time.strftime("%H%M%S") + "-declare.png")
os.makedirs(os.path.dirname(q), exist_ok=True)
c.shot(q); log("shot " + q)
c.close()
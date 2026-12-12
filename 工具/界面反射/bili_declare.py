# bili_declare.py —— 勾「含AI生成内容」并回读（2026-11-18）
import sys, json, time, os
sys.path.insert(0, r"D:\嘎嘎大鱼\工具\界面反射")
from _cdp import CDP, pick_page
def log(m): print(m, flush=True)

VERIFY = r"""(() => {
  const b = document.body.innerText.replace(/\s+/g, " ");
  const grab = (re) => { const m = b.match(re); return m ? m[1] : null; };
  const t = document.querySelector("input[placeholder*=\"标题\"]");
  return { uploadDone: b.includes("上传完成"), title: t ? t.value : null,
           partition: grab(/\* 分区 ([^ *]{1,12})/), declaration: grab(/\* 创作声明 ([^ *]{1,24})/),
           needCover: b.includes("添加封面") };
})()"""

p = pick_page(9222, "member.bilibili.com") or pick_page(9222)
c = CDP(p["webSocketDebuggerUrl"])
print("before:", json.dumps(c.eval(VERIFY), ensure_ascii=False))

openjs = "(()=>{const es=[...document.querySelectorAll('div,span,label','button')];return 'x'})()"
# 打开声明面板
c.eval("(()=>{const es=[...document.querySelectorAll('div,span,label')].filter(e=>/^\*?\s*创作声明$/.test((e.innerText||'').trim()));if(!es.length)return 'NO';es[0].click();return 'ok'})()")
time.sleep(2)
pick = "(()=>{const es=[...document.querySelectorAll('div,span,label')].filter(e=>(e.innerText||'').trim()==='含AI生成内容' && e.offsetParent!==null);if(!es.length)return 'NO';es[es.length-1].click();return 'ok'})()"
log("勾含AI生成内容: " + str(c.eval(pick)))
time.sleep(2)
# 关面板（点空白），再回读
c.eval("document.body.click()")
time.sleep(1)
print("after:", json.dumps(c.eval(VERIFY), ensure_ascii=False))
d = r"D:\嘎嘎大鱼\训练\ui-detect\shots\B站"
q = os.path.join(d, time.strftime("%Y%m%d"), time.strftime("%H%M%S") + "-declare-done.png")
os.makedirs(os.path.dirname(q), exist_ok=True)
c.shot(q); log("shot " + q)
c.close()
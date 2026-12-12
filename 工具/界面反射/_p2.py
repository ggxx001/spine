p='能力表.py'
s=open(p,encoding='utf-8').read()
old='''        if list(r.get("receipt_keys") or []) != list(r.get("receipt_fields") or []):
            bad.append("%s 的 receipt_keys 与 receipt_fields 不一致" % v)'''
new='''        _top = [k for k in (r.get("receipt_fields") or [])
                if "." not in str(k) and "<" not in str(k)]
        if list(r.get("receipt_keys") or []) != _top:
            bad.append("%s 的 receipt_keys 与 receipt_fields 的顶层键不一致" % v)'''
assert old in s
s=s.replace(old,new,1)
open(p,'w',encoding='utf-8').write(s)
print('patched')

import re
p = "BepInEx/plugins/DarkElfCheats/DarkElfCheats.dll"
d = open(p,"rb").read()
print("size:", len(d))

# ASCII 串
asc = re.findall(rb"[\x20-\x7e]{4,}", d)
# UTF-16LE 串
u16 = re.findall(rb"(?:[\x20-\x7e]\x00){4,}", d)

def dec_u16(b): return b.decode("utf-16-le","ignore").strip()

A = [s.decode("ascii","ignore") for s in asc]
U = [dec_u16(s) for s in u16]

def show(title, items, kw=None):
    seen=[]
    for s in items:
        if s in seen: continue
        seen.append(s)
        if kw and not any(k.lower() in s.lower() for k in kw): continue
        print("   ", s[:110])

print("\n=== 可疑网络/文件相关 (ASCII) ===")
show("net", A, ["http","https","www","api","socket","webclient","download","upload","ftp","dns","ip","post","get_"])
print("\n=== .NET 命名空间/类型 (ASCII 长串) ===")
show("ns", [s for s in A if "." in s and len(s)>8 and " " not in s], None)
print("\n=== UTF-16 字符串 (前 80 条, 多为界面文本) ===")
shown=0
for s in U:
    if len(s.strip())<2: continue
    print("   ", s[:110]); shown+=1
    if shown>=80: break

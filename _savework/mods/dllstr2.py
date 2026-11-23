import re
p = "BepInEx/plugins/DarkElfCheats/DarkElfCheats.dll"
d = open(p,"rb").read()

def extract_u16(data):
    out=[]; i=0; cur=[]
    while i+1 < len(data):
        lo, hi = data[i], data[i+1]
        if hi==0 and 0x20<=lo<0x7f:
            cur.append(chr(lo)); i+=2
        elif 0x30<=hi<=0x9f:
            cp = lo | (hi<<8)
            if 0x4e00<=cp<=0x9fff or 0x3000<=cp<=0x30ff or 0xff00<=cp<=0xffef:
                cur.append(chr(cp)); i+=2
            else:
                if len(cur)>=2: out.append("".join(cur))
                cur=[]; i+=2
        else:
            if len(cur)>=2: out.append("".join(cur))
            cur=[]; i+=2
    if len(cur)>=2: out.append("".join(cur))
    return out

strs = extract_u16(d)
seen=[]
for s in strs:
    s=s.strip()
    if len(s)<2 or s in seen: continue
    seen.append(s)
print("UTF-16 字符串总数:", len(seen))
print("\n=== 全部 ===")
for s in seen:
    print("   ", s[:100])

import struct
for f in ("uia_helper.exe","uia_helper_new.exe"):
    try:
        b=open(f,"rb").read(0x400)
    except Exception as e:
        print(f,"读不到",e); continue
    off=struct.unpack_from("<I",b,0x3c)[0]
    machine=struct.unpack_from("<H",b,off+4)[0]
    magic=struct.unpack_from("<H",b,off+24)[0]
    m={0x14c:"x86(32位)",0x8664:"x64(64位)",0x1c4:"ARM"}.get(machine,hex(machine))
    print("%-18s machine=%s magic=%s(%s)" % (f,m,hex(magic),"PE32+" if magic==0x20b else "PE32"))

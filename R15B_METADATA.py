"""Recognize only inline immutable SPL metadata. Never fetch the URI."""
from R19_RESERVE_RPC import un58

def verify(raw,mint):
    def need(ok):
        if not ok:raise ValueError('Token-2022: niezatwierdzone rozszerzenia')
    need(mint is not None and 166<=len(raw)<=32768)
    key=un58(mint)
    fields={}
    offset=166
    while offset<len(raw) and any(raw[offset:]):
        need(offset+4<=len(raw))
        tag=int.from_bytes(raw[offset:offset+2],'little')
        length=int.from_bytes(raw[offset+2:offset+4],'little')
        offset+=4
        need(tag in (18,19) and tag not in fields and offset+length<=len(raw))
        fields[tag]=raw[offset:offset+length]
        offset+=length
    need(set(fields)=={18,19})
    ptr,meta=fields[18],fields[19]
    need(len(ptr)==64 and ptr[32:]==key and len(meta)>=80 and meta[32:64]==key)
    if any(ptr[:32]) or any(meta[:32]):raise ValueError('Token-2022 • zmienny wskaźnik lub edytowalne metadane')
    off=64
    def integer():
        nonlocal off
        need(off+4<=len(meta))
        n=int.from_bytes(meta[off:off+4],'little');off+=4
        return n
    def string():
        nonlocal off
        n=integer()
        need(off+n<=len(meta))
        meta[off:off+n].decode('utf8')
        off+=n
    for _ in range(3):string()
    n=integer();need(n<=64)
    for _ in range(2*n):string()
    need(off==len(meta))

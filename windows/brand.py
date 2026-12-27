"""Apply the client brand to a staged unsigned Electron distribution (Windows only)."""
import ctypes as c,struct,sys
from pathlib import Path
def embed_icon(executable,icon):
    dll=c.WinDLL('kernel32',use_last_error=True)
    handle=c.c_void_p
    u16=c.c_ushort
    def api(name,ret,*args):
        fn=getattr(dll,name)
        fn.restype=ret
        fn.argtypes=args
        return fn
    load=api('LoadLibraryExW',handle,c.c_wchar_p,handle,c.c_uint)
    free=api('FreeLibrary',c.c_int,handle)
    names=c.WINFUNCTYPE(c.c_int,handle,handle,handle,handle)
    languages=c.WINFUNCTYPE(c.c_int,handle,handle,handle,u16,handle)
    enum=api('EnumResourceNamesW',c.c_int,handle,handle,names,handle)
    langs=api('EnumResourceLanguagesW',c.c_int,handle,handle,handle,languages,handle)
    begin=api('BeginUpdateResourceW',handle,c.c_wchar_p,c.c_int)
    write=api('UpdateResourceW',c.c_int,handle,handle,handle,u16,handle,c.c_uint)
    end=api('EndUpdateResourceW',c.c_int,handle,c.c_int)
    def checked(val):
        if not val:raise c.WinError(c.get_last_error())
        return val
    path=str(Path(executable).resolve())
    lib=checked(load(path,None,2))
    groups=[]
    try:
        ids=[]
        checked(enum(lib,14,names(lambda h,t,n,p:ids.append(n) or 1),None))
        if len(ids)!=1 or ids[0]>=65536:raise ValueError('Expected single numeric Electron icon group')
        checked(langs(lib,14,ids[0],languages(lambda h,t,n,l,p:groups.append((n,l)) or 1),None))
    finally:free(lib)
    ico=Path(icon).read_bytes()
    reserved,kind,count=struct.unpack_from('<3H',ico)
    if (reserved,kind)!=(0,1) or not 0<count<=24:raise ValueError('Invalid ICO')
    edit=checked(begin(path,0))
    try:
        for name,lang in groups:
            group=ico[:6]
            for ix in range(count):
                start=6+16*ix
                size,offset=struct.unpack_from('<II',ico,start+8)
                image=ico[offset:offset+size]
                if len(image)!=size:raise ValueError('Truncated icon')
                checked(write(edit,3,ix+1,lang,image,size))
                group+=ico[start:start+12]+struct.pack('<H',ix+1)
            checked(write(edit,14,name,lang,group,len(group)))
    except BaseException:
        end(edit,1)
        raise
    checked(end(edit,0))
if __name__=='__main__':embed_icon(*sys.argv[1:])


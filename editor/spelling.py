"""Optional local dictionary check. Never sends subtitle text to a remote service."""
import ctypes as C
from ctypes.util import find_library
from pathlib import Path
import re


def unknown_words(text):
    prefix=Path('/usr/share/hunspell/en_US')
    name=find_library('hunspell-1.7')
    if not name or not all(prefix.with_suffix(ext).exists() for ext in ('.dic','.aff')):
        return None
    lib=C.CDLL(name)
    lib.Hunspell_create.argtypes=[C.c_char_p,C.c_char_p]
    lib.Hunspell_create.restype=C.c_void_p
    lib.Hunspell_destroy.argtypes=[C.c_void_p]
    lib.Hunspell_destroy.restype=None
    lib.Hunspell_spell.argtypes=[C.c_void_p,C.c_char_p]
    handle=lib.Hunspell_create(str(prefix.with_suffix('.aff')).encode(),str(prefix.with_suffix('.dic')).encode())
    if not handle:return None
    try:
        result=[]
        for word in dict.fromkeys(re.findall(r"[A-Za-z]{2,}(?:'[A-Za-z]+)?",text.replace('’',"'"))):
            if word.isupper() or len(word)>50:continue
            if not lib.Hunspell_spell(handle,word.encode()):result.append(word)
        return result
    finally:
        lib.Hunspell_destroy(handle)

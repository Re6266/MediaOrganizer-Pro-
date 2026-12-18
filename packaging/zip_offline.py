"""Create and check a ZIP64 release, with no application data or credentials."""
import argparse
import hashlib
from pathlib import Path
import re
import zipfile

p=argparse.ArgumentParser()
p.add_argument('folder', type=Path)
args=p.parse_args()
root=args.folder.resolve()
assert (root/'Start.cmd').is_file() and (root/'app/app.py').is_file()
assert not (root/'app/.env').exists()
assert not (root/'app/data').exists()
# Static link libraries are build-time files; DLLs provide the Windows runtime.
torch_lib=root/'redraw/runtime/Lib/site-packages/torch/lib'
for file in torch_lib.glob('*.lib'):
    assert file.resolve().parent == torch_lib.resolve()
    file.unlink()
for file in (root/'app').rglob('*'):
    if file.is_file() and file.suffix in ('.py','.toml','.html','.json'):
        assert not re.search(r'sk-[a-zA-Z0-9]{24,}',file.read_text(encoding='utf-8',errors='ignore')), f'Credential found: {file.name}'
archive=root.with_suffix('.zip')
with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as z:
    for file in root.rglob('*'):
        if file.is_file() and '__pycache__' not in file.parts and file.suffix != '.pyc' and file.name != '.env_ok':
            z.write(file,Path(root.name)/file.relative_to(root))
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
digest=hashlib.file_digest(archive.open('rb'),'sha256').hexdigest()
archive.with_suffix('.zip.sha256').write_text(digest+'  '+archive.name+'\n',encoding='ascii')
print(archive,archive.stat().st_size,digest,flush=True)

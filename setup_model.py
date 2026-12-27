from pathlib import Path
import hashlib
import httpx

ROOT = Path(__file__).resolve().parent / 'models'
REV = '1110a243fdf4706b3f48f1d95db1a4f5529b4d41'
BASE = 'https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/'+REV+'/'
FILES = {'onnx/model_quint8_avx2.onnx':'b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21',
         'tokenizer.json':'cb202bfe2e3c98645018a6d12f182a434c9d3e02'}

def verify(download=False):
    for key, expected in FILES.items():
        path = ROOT/Path(key).name
        if download and not path.exists():
            response = httpx.get(BASE+key,follow_redirects=True,timeout=90)
            if response.status_code!=200:
                raise RuntimeError((key,response.status_code))
            data = response.content
        else:
            data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest() if len(expected)==64 else hashlib.sha1(b'blob %d\0'%len(data)+data).hexdigest()
        if digest != expected:
            raise ValueError('Model file mismatch: '+key)
        if download:
            path.write_bytes(data)
            print(path.name,len(data),'verified')

if __name__=='__main__':
    ROOT.mkdir(exist_ok=True)
    verify(True)

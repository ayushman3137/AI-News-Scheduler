import re
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer
from setup_model import ROOT, verify

class Encoder:
    def __init__(self):
        verify()
        self.tokenizer = Tokenizer.from_file(str(ROOT/'tokenizer.json'))
        self.tokenizer.enable_padding()
        self.tokenizer.enable_truncation(max_length=128)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = ort.InferenceSession(str(ROOT/'model_quint8_avx2.onnx'), options,
                                           providers=['CPUExecutionProvider'])

    def __call__(self, texts):
        encoded = self.tokenizer.encode_batch(texts)
        inputs = {key:np.asarray([getattr(e,attr) for e in encoded],dtype=np.int64)
                  for key,attr in [('input_ids','ids'),('attention_mask','attention_mask'),('token_type_ids','type_ids')]}
        x = self.session.run(None,inputs)[0]
        mask = inputs['attention_mask'][...,None]
        v = (x*mask).sum(1)/mask.sum(1)
        return v/np.maximum(np.linalg.norm(v,axis=1,keepdims=True),1e-9)

TARGETS = [
    'Enterprise SaaS software product launch, pricing and subscription changes',
    'Software update releases new features for operating systems and developer tools',
    'Cloud service outage or software platform vulnerability exploited and patched',
    'Software startup funding acquisition or enterprise AI application release']
OFFTOPIC = ['Hardware reviews, laptop deals, shopping discounts and special offers',
            'Video game giveaway, celebrity entertainment and sports results',
            'Stock market price forecasts, trading tips and investment advice']
BLOCK = re.compile(r'\b(sponsored|advertorial|coupons?|giveaway|best deals|roundup|weekly digest|how to|opinion|tutorial|wallpapers?)\b',re.I)
SOFTWARE = re.compile(r'\b(software|saas|linux|windows|platform|apps?|cloud|api|copilot|github|database|cybersecurity|vulnerability|exploit|patch|browser|developer|salesforce|chatgpt|slack|android|ios|aws)\b',re.I)
IMPACT = re.compile(r'\b(released?|launch\w*|outage|breach|exploit\w*|security|acqui\w*|pricing|extensions?|interoperability|patch\w*|funding|update\w*)\b',re.I)

def rank(title, lead, vec, anchors, age):
    text = title+' '+lead
    pos = float(max(anchors[:len(TARGETS)]@vec))
    neg = float(max(anchors[len(TARGETS):]@vec))
    signal = bool(SOFTWARE.search(text))
    impact = bool(IMPACT.search(text))
    score = round(min(100,45*max(0,pos)+25*signal+15*impact+15*max(0,1-age/86400)))
    if BLOCK.search(title) or re.search(r'\bwallpapers?\b',lead,re.I) or neg>pos+.09 or not (signal or pos>.38):
        return score,'excluded'
    return score,'relevant' if score>=46 else 'review'

def summarize(title, sentences, embed):
    if not sentences:
        raise ValueError('insufficient article text')
    v = embed([title,*sentences])
    weights = .52*(v[1:]@v[0]) + .20*(v[1:]@v[1:].mean(0)) + .28/(1+np.arange(len(sentences)))
    chosen = int(weights.argmax())
    picks = [chosen]
    if re.search(r'exploit|breach|outage|vulnerability',title,re.I):
        for i,s in enumerate(sentences[:5]):
            if i!=chosen and re.search(r'\b(patched|restored|resolved|unaffected|did not impact)\b',s,re.I) and len(s)+len(sentences[chosen])<410:
                picks.append(i)
                break
    return ' '.join(sentences[i] for i in sorted(picks))

def duplicate(a,b,similarity):
    def versions(t):
        return set(re.findall(r'\b\d+(?:\.\d+)+\b',t))
    if versions(a) and versions(b) and versions(a)!=versions(b):
        return False
    for pattern in [r'pricing|price hike',r'restored|resolved|recovered',r'acqui\w*|merger',r'rollback|withdrawn']:
        if bool(re.search(pattern,a,re.I))!=bool(re.search(pattern,b,re.I)):
            return False
    def tokens(t):
        return set(re.findall(r'[a-z0-9]+',t.lower()))-set('the a in to for with and from of its new on is has'.split())
    x,y=tokens(a),tokens(b)
    shared=len(x&y)
    overlap=shared/max(1,min(len(x),len(y)))
    return (similarity>=.78 and shared>=2 and overlap>=.38) or (shared>=4 and overlap>=.78 and similarity>=.62)

"""Builds editforge/models/clip_labels.json: CLIP text embeddings for the scene kinds Automation looks for (run once)."""
import json, os, re, sys, numpy as np, onnxruntime as o
tok = json.load(open(os.environ.get("CLIP_DIR","clip")+"/tokenizer.json"))
vocab = tok["model"]["vocab"]; merges = tok["model"]["merges"]
merges = [tuple(m.split(" ")) if isinstance(m, str) else tuple(m) for m in merges]
rank = {m: i for i, m in enumerate(merges)}
bs = list(range(ord("!"), ord("~")+1)) + list(range(ord("¡"), ord("¬")+1)) + list(range(ord("®"), ord("ÿ")+1))
cs = bs[:]; n = 0
for b in range(256):
    if b not in bs: bs.append(b); cs.append(256+n); n += 1
b2u = dict(zip(bs, map(chr, cs)))
def bpe(word):
    w = tuple(word[:-1]) + (word[-1] + "</w>",)
    while len(w) > 1:
        pairs = [(rank.get((w[i], w[i+1]), 1e9), i) for i in range(len(w)-1)]
        r, i = min(pairs)
        if r >= 1e9: break
        a, b = w[i], w[i+1]; out = []; j = 0
        while j < len(w):
            if j < len(w)-1 and w[j] == a and w[j+1] == b: out.append(a+b); j += 2
            else: out.append(w[j]); j += 1
        w = tuple(out)
    return w
def encode(text):
    ids = [49406]
    for t in re.findall(r"'s|'t|'re|'ve|'m|'ll|'d|[a-z]+|[0-9]|[^\s a-z0-9]+", " ".join(text.lower().split())):
        ids += [vocab[p] for p in bpe("".join(b2u[c] for c in t.encode("utf-8")))]
    return ids + [49407]
assert encode("a photo of a cat") == [49406, 320, 1125, 539, 320, 2368, 49407], encode("a photo of a cat")
GROUPS = {
  "action": ["a fist fight", "a gunfight", "a person aiming a gun", "an explosion", "a car chase", "people running away", "a sword fight", "a car crash", "soldiers in battle", "a monster attacking", "a person falling"],
  "feeling": ["a person crying", "a person laughing", "a couple kissing", "an angry person shouting", "a terrified face", "a shocked face", "a person in pain"],
  "talk": ["two people talking", "a close-up of a face", "a group of people talking", "a person speaking"],
  "spectacle": ["a vast landscape", "a city skyline", "a spaceship", "a giant robot", "a huge creature", "a fire burning", "a storm", "glowing special effects"],
  "detail": ["a close-up of an object", "a close-up of hands", "a computer or a machine", "a building from outside", "a person walking alone", "a person sitting or lying down", "a vehicle", "an animal"],
  "empty": ["a black screen", "a plain grey screen", "an empty room with nobody in it", "an empty corridor", "an empty sky"],
  "text": ["end credits text on a black screen", "a film studio logo", "a title card with words"],
}
PROMPTS = ["a movie scene of {}", "a film still of {}", "a photo of {}"]
s = o.InferenceSession(os.environ.get("CLIP_DIR","clip")+"/text_model.onnx")
out = {"prompt": PROMPTS, "groups": {}, "labels": [], "embeds": []}
for g, labels in GROUPS.items():
    for l in labels:
        e = 0
        for pr in PROMPTS:                            # several ways of saying it, averaged (as CLIP's authors do)
            v = s.run(None, {"input_ids": np.array([encode(pr.format(l))], np.int64)})[0][0]
            e = e + v / np.linalg.norm(v)
        e = e / np.linalg.norm(e)
        out["labels"].append(l); out["groups"][l] = g; out["embeds"].append([round(float(v), 5) for v in e])
json.dump(out, open(sys.argv[1], "w"))
print(len(out["labels"]), "labels")

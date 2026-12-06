"""Treinador da Forja em CPU (roda no ambiente de treino próprio, com torch + transformers + peft).

Uso: python forja_train.py <job_dir>
Lê <job_dir>/train.jsonl, eval.jsonl e recipe.json; escreve uma linha JSON por evento em stdout
({"stage": ..., ...}) e os resultados em <job_dir>/out/. Etapas:
  eval_before → train (LoRA, SFT só nas respostas) → eval_after → merge → export (GGUF, se houver conversor).
A métrica é ROUGE-L F1 contra a resposta de referência do professor, sem depender de outro modelo.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path


def emit(stage: str, **data) -> None:
    print(json.dumps({"stage": stage, "t": round(time.time(), 2), **data}, ensure_ascii=False), flush=True)


def rouge_l(ref: str, hyp: str) -> float:
    a, b = ref.lower().split(), hyp.lower().split()
    if not a or not b:
        return 0.0
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b):
            cur.append(prev[j] + 1 if x == y else max(prev[j + 1], cur[j]))
        prev = cur
    lcs = prev[-1]
    if lcs == 0:
        return 0.0
    p, r = lcs / len(b), lcs / len(a)
    return 2 * p * r / (p + r)


def load(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def main(job: Path) -> int:
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    recipe = json.loads((job / "recipe.json").read_text())
    train, evals = load(job / "train.jsonl"), load(job / "eval.jsonl")
    out = job / "out"
    out.mkdir(exist_ok=True)
    torch.manual_seed(recipe.get("seed", 7))
    torch.set_num_threads(max(1, os.cpu_count() or 1))
    system = recipe.get("system", "")
    lora = recipe.get("lora", {})
    max_len = int(recipe.get("max_len", 512))

    emit("load", base=recipe["base"])
    tok = AutoTokenizer.from_pretrained(recipe["base_path"])
    model = AutoModelForCausalLM.from_pretrained(recipe["base_path"], torch_dtype=torch.float32)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    def prompt_ids(q: str) -> list[int]:
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": q}]
        kw = {"enable_thinking": False} if "qwen3" in recipe["base"].lower() else {}
        text = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False, **kw)
        return list(tok(text, add_special_tokens=False)["input_ids"])

    def generate(m, q: str) -> str:
        ids = torch.tensor([prompt_ids(q)])
        with torch.no_grad():
            g = m.generate(ids, max_new_tokens=int(recipe.get("eval_tokens", 96)), do_sample=False,
                           pad_token_id=tok.pad_token_id)
        return tok.decode(g[0, ids.shape[1]:], skip_special_tokens=True).strip()

    def evaluate(m, tag: str) -> dict:
        m.eval()
        rows = []
        for i, ex in enumerate(evals):
            hyp = generate(m, ex["prompt"])
            rows.append({"prompt": ex["prompt"], "reference": ex["response"], "output": hyp,
                         "rouge_l": round(rouge_l(ex["response"], hyp), 4)})
            emit(tag, i=i + 1, n=len(evals))
        score = round(sum(r["rouge_l"] for r in rows) / max(1, len(rows)), 4)
        (out / f"{tag}.json").write_text(json.dumps({"rouge_l": score, "rows": rows}, ensure_ascii=False, indent=1))
        emit(tag, done=True, rouge_l=score)
        return {"rouge_l": score}

    before = evaluate(model, "eval_before")

    # ---------------------------------------------------------------- LoRA (SFT só nas respostas)
    model = get_peft_model(model, LoraConfig(
        r=int(lora.get("r", 16)), lora_alpha=int(lora.get("alpha", 32)), lora_dropout=float(lora.get("dropout", 0.05)),
        target_modules=lora.get("targets", ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]),
        task_type="CAUSAL_LM"))
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    total = sum(p.numel() for p in model.parameters())
    emit("train", trainable=trainable, total=total)

    batches = []
    for ex in train:
        p = prompt_ids(ex["prompt"])
        a = list(tok(ex["response"] + (tok.eos_token or ""), add_special_tokens=False)["input_ids"])
        ids = (p + a)[:max_len]
        labels = ([-100] * len(p) + a)[:max_len]
        batches.append((torch.tensor([ids]), torch.tensor([labels])))
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=float(lora.get("lr", 2e-4)))
    epochs = int(lora.get("epochs", 2))
    steps, total_steps = 0, epochs * len(batches)
    model.train()
    for ep in range(epochs):
        order = torch.randperm(len(batches)).tolist()
        running = 0.0
        for k, i in enumerate(order):
            ids, labels = batches[i]
            loss = model(input_ids=ids, labels=labels).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            opt.zero_grad()
            steps += 1
            running += loss.item()
            if steps % max(1, total_steps // 40) == 0 or steps == total_steps:
                emit("train", step=steps, steps=total_steps, epoch=ep + 1, loss=round(running / (k + 1), 4))
    model.save_pretrained(out / "lora")

    after = evaluate(model, "eval_after")

    # ---------------------------------------------------------------- merge + export
    emit("merge")
    merged = model.merge_and_unload()
    merged.save_pretrained(out / "merged", safe_serialization=True)
    tok.save_pretrained(out / "merged")
    conv = recipe.get("convert")
    gguf = None
    if conv and Path(conv).exists():
        emit("export", format="gguf")
        dst = out / f"{recipe['name']}.gguf"
        r = subprocess.run([sys.executable, conv, str(out / "merged"), "--outfile", str(dst),
                            "--outtype", recipe.get("outtype", "q8_0")], capture_output=True, text=True)
        if r.returncode == 0 and dst.exists():
            gguf = str(dst)
        else:
            emit("export", error=(r.stderr or r.stdout)[-400:])
    emit("done", before=before, after=after, gguf=gguf)
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))

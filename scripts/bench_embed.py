# -*- coding: utf-8 -*-
"""BGE-M3 CPU 编码基准测试（调试用）：验证线程数与耗时。"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
os.environ.setdefault("OMP_NUM_THREADS", "8")

import torch  # noqa: E402

print("torch threads before:", torch.get_num_threads())
torch.set_num_threads(int(os.environ["OMP_NUM_THREADS"]))
print("torch threads after:", torch.get_num_threads())

t0 = time.time()
from FlagEmbedding import BGEM3FlagModel
model = BGEM3FlagModel("BAAI/bge-m3", use_fp16=False)
print(f"model load: {time.time()-t0:.0f}s")

text = "中芯国际2025年一季度毛利率为22.5%，环比下降0.1个百分点；产能利用率89.6%，环比提升4.1个百分点。" * 8
texts = [text] * 16   # 模拟一个 batch 16 条 ~550 字的块

for threads in (1, 8):
    torch.set_num_threads(threads)
    t0 = time.time()
    out = model.encode(texts, batch_size=16, max_length=512,
                       return_dense=True, return_sparse=False, return_colbert_vecs=False)
    dt = time.time() - t0
    print(f"threads={threads}: 16 texts in {dt:.1f}s -> {dt/16:.2f}s/text, dim={out['dense_vecs'].shape}")

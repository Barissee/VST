"""Das Sprachmodell von Chatterbox (T3) in MLX statt PyTorch: gleiche Gewichte, gleiche
Rechnung, aber mit Apples eigener Technik und halber Genauigkeit deutlich schneller."""
import mlx.core as mx
import numpy as np
import torch
from chatterbox.models.t3.inference.alignment_stream_analyzer import LLAMA_ALIGNED_HEADS

SPY = {layer: (n, head) for n, (layer, head) in enumerate(LLAMA_ALIGNED_HEADS)}


def _mx(t, dtype):
    return mx.array(t.detach().to("cpu", torch.float32).numpy()).astype(dtype)


class T3Mlx:
    def __init__(self, t3, dtype=mx.float16):
        c = t3.cfg
        self.dtype, self.eps = dtype, c.rms_norm_eps
        self.heads, self.kv = c.num_attention_heads, c.num_key_value_heads
        self.hd = getattr(c, "head_dim", None) or c.hidden_size // c.num_attention_heads
        self.freqs = 1.0 / _mx(t3.tfmr.rotary_emb.inv_freq, mx.float32)
        w = lambda m: _mx(m.weight, dtype)
        self.layers = [dict(q=w(l.self_attn.q_proj), k=w(l.self_attn.k_proj), v=w(l.self_attn.v_proj),
                            o=w(l.self_attn.o_proj), g=w(l.mlp.gate_proj), u=w(l.mlp.up_proj),
                            d=w(l.mlp.down_proj), n1=w(l.input_layernorm),
                            n2=w(l.post_attention_layernorm)) for l in t3.tfmr.layers]
        self.norm, self.head = w(t3.tfmr.norm), w(t3.speech_head)
        self.emb, self.pos = w(t3.speech_emb), w(t3.speech_pos_emb.emb)
        mx.eval(self.layers, self.norm, self.head, self.emb, self.pos)

    def start(self, room):
        self.n, self.room = 0, room
        shape = (1, self.kv, room, self.hd)
        self.K = [mx.zeros(shape, self.dtype) for _ in self.layers]
        self.V = [mx.zeros(shape, self.dtype) for _ in self.layers]

    def step(self, x):
        """x: (1, T, dim). Gibt (logits des letzten Platzes, Aufmerksamkeit je Kontrollkopf)."""
        T, a, b = x.shape[1], self.n, self.n + x.shape[1]
        spy = [None] * len(SPY)
        rope = lambda t: mx.fast.rope(t, self.hd, traditional=False, base=None, scale=1.0,
                                      offset=a, freqs=self.freqs)
        split = lambda t, h: t.reshape(1, T, h, self.hd).transpose(0, 2, 1, 3)
        for i, l in enumerate(self.layers):
            y = mx.fast.rms_norm(x, l["n1"], self.eps)
            q = rope(split(y @ l["q"].T, self.heads))
            self.K[i][:, :, a:b] = rope(split(y @ l["k"].T, self.kv))
            self.V[i][:, :, a:b] = split(y @ l["v"].T, self.kv)
            k, v = self.K[i][:, :, :b], self.V[i][:, :, :b]
            mask = "causal" if T > 1 else None
            y = mx.fast.scaled_dot_product_attention(q, k, v, scale=self.hd ** -0.5, mask=mask)
            if i in SPY:
                n, h = SPY[i]
                s = (q[0, h].astype(mx.float32) @ k[0, h].astype(mx.float32).T) * self.hd ** -0.5
                if T > 1:
                    s = s + mx.triu(mx.full((T, b), -mx.inf), k=a + 1)
                spy[n] = mx.softmax(s, axis=-1)
            x = x + y.transpose(0, 2, 1, 3).reshape(1, T, -1) @ l["o"].T
            y = mx.fast.rms_norm(x, l["n2"], self.eps)
            x = x + (mx.sigmoid(z := y @ l["g"].T) * z * (y @ l["u"].T)) @ l["d"].T
        self.n = b
        out = (mx.fast.rms_norm(x[:, -1], self.norm, self.eps) @ self.head.T).astype(mx.float32)
        mx.eval(out, spy, self.K, self.V)
        return (torch.from_numpy(np.array(out)), [torch.from_numpy(np.array(s)) for s in spy])

    def embed(self, token, place):
        return (self.emb[token] + self.pos[place])[None, None]

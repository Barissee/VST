"""Schnellere Erzeugung fuer Chatterbox, gleiche Rechnung wie im Original.

1. Das Original haengt je Satz drei Hooks ans Modell und entfernt sie nie. Jeder
   kopiert bei jedem Schritt Daten auf den Prozessor, es wird also immer langsamer.
2. Bei cfg_weight 0 rechnet das Original alles doppelt und wirft die Haelfte weg.
3. Die Kontrolldaten bleiben auf der Karte und werden je Schritt nur einmal geholt.
"""
import sys

import torch
from chatterbox.models.t3.inference import alignment_stream_analyzer as asa
from chatterbox.models.t3.t3 import T3
from transformers.generation.logits_process import (MinPLogitsWarper,
                                                    RepetitionPenaltyLogitsProcessor)

_original = T3.inference


def _spy(self, tfmr, buffer_idx, layer_idx, head_idx):
    def hook(_module, _input, output):
        if isinstance(output, tuple) and len(output) > 1 and output[1] is not None:
            self.last_aligned_attns[buffer_idx] = output[1][0, head_idx]

    self.handles = getattr(self, "handles", [])
    self.handles.append(tfmr.layers[layer_idx].self_attn.register_forward_hook(hook))
    if getattr(tfmr.config, "_attn_implementation", None) == "sdpa":
        tfmr.config._attn_implementation = "eager"      # nur so gibt es Kontrolldaten
    tfmr.config.output_attentions = True


KURZ = 5            # so viele Textzeichen (mit den unsichtbaren) schafft die Kontrolle nicht
KURZ_DAUER = 75     # hoechstens 3 Sekunden Ton


class _OhneKontrolle:
    """Fuer winzige Texte wie "X.": Die Kontrolle im Original laesst die letzten 5 Zeichen
    weg, dann ist nichts mehr uebrig und sie stuerzt ab. Hier begrenzt nur die Dauer."""
    handles = ()
    last_aligned_attns = None

    def step(self, logits, next_token=None):
        return logits


MPS_GRENZE = 4 * 2**30       # gebraucht werden etwa 3,5 GB


def _aufraeumen():
    """Metal behaelt bei jedem Schritt alte Speicherstuecke. Ohne Aufraeumen waechst ein
    langer Satz auf ueber 16 GB, der Mac lagert dann aus und wird langsam."""
    if torch.mps.driver_allocated_memory() > MPS_GRENZE:
        torch.mps.empty_cache()


@torch.inference_mode()
def _inference(self, *, t3_cond, text_tokens, max_new_tokens=None, temperature=0.8, top_p=1.0,
               min_p=0.05, repetition_penalty=1.2, cfg_weight=0.5, **kw):
    if cfg_weight != 0 or top_p < 1 or kw:
        raise ValueError("tts_schnell unterstuetzt nur cfg_weight=0 und top_p=1")
    text = torch.atleast_2d(text_tokens)[:1].to(dtype=torch.long, device=self.device)
    start = self.hp.start_speech_token
    embeds, len_cond = self.prepare_input_embeds(
        t3_cond=t3_cond, text_tokens=text,
        speech_tokens=torch.full_like(text[:, :1], start), cfg_weight=0.0)
    short = text.size(-1) <= KURZ
    if short:
        max_new_tokens = min(max_new_tokens, KURZ_DAUER)
    check = _OhneKontrolle() if short else asa.AlignmentStreamAnalyzer(
        self.tfmr, None, text_tokens_slice=(len_cond, len_cond + text.size(-1)),
        alignment_layer_idx=9, eos_idx=self.hp.stop_speech_token)
    try:
        ids = torch.tensor([[start]], dtype=torch.long, device=embeds.device)
        x = torch.cat([embeds, self.speech_emb(ids) + self.speech_pos_emb.get_fixed_embedding(0)],
                      dim=1)
        penalty = RepetitionPenaltyLogitsProcessor(penalty=float(repetition_penalty))
        warp = MinPLogitsWarper(min_p=min_p)
        past, last = None, start
        for i in range(max_new_tokens):
            out = self.tfmr(inputs_embeds=x, past_key_values=past, use_cache=True,
                            output_attentions=True, return_dict=True)
            past = out.past_key_values
            logits = self.speech_head(out.last_hidden_state[:, -1:, :])[:, -1, :]
            logits = check.step(logits, next_token=last)
            logits = warp(ids, penalty(ids, logits) / temperature)
            token = torch.multinomial(torch.softmax(logits, dim=-1), num_samples=1)
            ids = torch.cat([ids, token], dim=1)
            last = int(token)
            if last == self.hp.stop_speech_token:
                break
            x = self.speech_emb(token) + self.speech_pos_emb.get_fixed_embedding(i + 1)
            if i % 10 == 9 and embeds.device.type == "mps":
                _aufraeumen()
        return ids[:, 1:]
    finally:
        for h in check.handles:
            h.remove()


@torch.inference_mode()
def _inference_mlx(self, *, t3_cond, text_tokens, max_new_tokens=None, temperature=0.8, top_p=1.0,
                   min_p=0.05, repetition_penalty=1.2, cfg_weight=0.5, **kw):
    """Wie _inference, nur rechnet das Sprachmodell in MLX und die Auswahl im Prozessor."""
    if cfg_weight != 0 or top_p < 1 or kw:
        raise ValueError("tts_schnell unterstuetzt nur cfg_weight=0 und top_p=1")
    import mlx.core as mx
    net = self.mlx_netz
    text = torch.atleast_2d(text_tokens)[:1].to(dtype=torch.long, device=self.device)
    start, stop = self.hp.start_speech_token, self.hp.stop_speech_token
    embeds, len_cond = self.prepare_input_embeds(
        t3_cond=t3_cond, text_tokens=text,
        speech_tokens=torch.full_like(text[:, :1], start), cfg_weight=0.0)
    short = text.size(-1) <= KURZ
    if short:
        max_new_tokens = min(max_new_tokens, KURZ_DAUER)
    check = _OhneKontrolle() if short else asa.AlignmentStreamAnalyzer(
        None, None, text_tokens_slice=(len_cond, len_cond + text.size(-1)),
        alignment_layer_idx=9, eos_idx=stop)
    ids = torch.tensor([[start]], dtype=torch.long)
    penalty = RepetitionPenaltyLogitsProcessor(penalty=float(repetition_penalty))
    warp = MinPLogitsWarper(min_p=min_p)
    x = mx.concatenate([mx.array(embeds.float().cpu().numpy()).astype(net.dtype),
                        net.embed(start, 0)], axis=1)
    net.start(x.shape[1] + max_new_tokens)
    last = start
    for i in range(max_new_tokens):
        logits, check.last_aligned_attns = net.step(x)
        logits = check.step(logits, next_token=last)
        logits = warp(ids, penalty(ids, logits) / temperature)
        token = torch.multinomial(torch.softmax(logits, dim=-1), num_samples=1)
        ids = torch.cat([ids, token], dim=1)
        last = int(token)
        if last == stop:
            break
        x = net.embed(last, i + 1)
    return ids[:, 1:].to(self.device)


def beschleunigen(model):
    """Sprachmodell nach MLX umziehen. Geht das nicht, bleibt alles wie bisher."""
    try:
        import mlx.core as mx
        from t3_mlx import T3Mlx
        mx.set_cache_limit(2**29)
        model.t3.mlx_netz = T3Mlx(model.t3)
    except Exception as e:  # noqa: BLE001
        print(f"MLX geht nicht, PyTorch wird benutzt: {e!r}", file=sys.stderr, flush=True)
        return False
    netz = model.s3gen.flow.decoder.estimator       # halbe Genauigkeit, Ton bleibt gleich
    voll = netz.forward

    def halb(*a, **k):
        with torch.autocast("mps", dtype=torch.float16):
            return voll(*a, **k).float()

    netz.forward = halb
    model.t3.tfmr = None            # die PyTorch-Gewichte werden nicht mehr gebraucht
    torch.mps.empty_cache()
    T3.inference = _inference_mlx
    asa.AlignmentStreamAnalyzer._add_attention_spy = lambda *a: None
    return True


def install():
    asa.AlignmentStreamAnalyzer._add_attention_spy = _spy
    T3.inference = _inference

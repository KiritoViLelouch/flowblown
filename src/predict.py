#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
On-demand prompt prediction — an opt-in companion to the prompt optimizer.

Design constraints (from the brief):
  - NOT always on. Prediction only runs while a session is explicitly open.
  - Reads conversation context only when a prediction is requested, never in the background.
  - Costs are bounded: context is trimmed to the last N turns and a hard character cap.

Why it is off by default: measured cost. A prediction with 40k characters of context
bills ~5000 prompt tokens per request. At one request per turn that adds up fast, so the
session model here is "open a window, ask for predictions, close it".

Usage:
    from predict import Predictor
    p = Predictor(config)
    p.open_session()                     # start charging context reads
    print(p.predict())                   # one prediction
    p.close_session()                    # stop; no further reads or requests
"""
import json
import os
import time
from datetime import datetime

# ---------------- context sources ----------------

def _iter_codex_sessions():
    """Newest-first Codex rollout files."""
    root = os.path.expanduser(os.environ.get("CODEX_SESSIONS", "~/.codex/sessions"))
    if not os.path.isdir(root):
        return []
    out = []
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            if fn.endswith(".jsonl"):
                fp = os.path.join(dirpath, fn)
                try:
                    out.append((os.path.getmtime(fp), fp))
                except OSError:
                    pass
    out.sort(reverse=True)
    return [fp for _t, fp in out]


def _read_codex_turns(path, limit=20):
    """Extract (role, text) pairs from a Codex rollout file."""
    turns = []
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if '"response_item"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("type") != "response_item":
                    continue
                pl = d.get("payload") or {}
                if pl.get("type") != "message":
                    continue
                role = pl.get("role")
                if role not in ("user", "assistant"):
                    continue
                content = pl.get("content")
                text = ""
                if isinstance(content, list):
                    text = " ".join(
                        x.get("text", "") for x in content
                        if isinstance(x, dict) and x.get("type") in ("input_text", "output_text", "text")
                    )
                elif isinstance(content, str):
                    text = content
                text = text.strip()
                # skip scaffolding the harness injects, not real conversation
                if not text or text.startswith("# AGENTS.md") or text.startswith("<environment_context>"):
                    continue
                turns.append((role, text))
    except Exception:
        pass
    return turns[-limit:]


def latest_codex_context(max_turns=8, max_chars=6000):
    """Last few turns of the most recent Codex session, as plain text."""
    for fp in _iter_codex_sessions()[:3]:
        turns = _read_codex_turns(fp, limit=max_turns)
        if len(turns) >= 2:
            return _format_turns(turns, max_chars)
    return ""


# ---------------- dsh live session ----------------
# dsh keeps the live conversation in ~/.dsh/sessions/<project>/<session>/session.v4.jsonl.zstd.
# That file is written continuously, so it is the freshest source available — measured
# 0 minutes old versus 705 minutes for the newest Codex rollout. Reading it is what makes
# prediction relevant instead of stale.
_DSH_NOISE = (
    "Time sampled while preparing",
    "<environment_context>",
    "# AGENTS.md",
    "Images from tool result",
)


def _iter_dsh_sessions():
    """Newest-first dsh session files."""
    root = os.path.expanduser(os.environ.get("DSH_SESSIONS", "~/.dsh/sessions"))
    if not os.path.isdir(root):
        return []
    out = []
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            if fn.endswith(".jsonl.zstd") or fn.endswith(".jsonl"):
                fp = os.path.join(dirpath, fn)
                try:
                    out.append((os.path.getmtime(fp), fp))
                except OSError:
                    pass
    out.sort(reverse=True)
    return [fp for _t, fp in out]


def _blocks_text(blocks):
    """Pull text blocks out of a dsh content array."""
    parts = []
    for b in blocks or []:
        if isinstance(b, str):
            parts.append(b)
        elif isinstance(b, dict) and b.get("type") == "text":
            t = b.get("text") or ""
            if t.strip():
                parts.append(t)
    return "\n".join(parts).strip()


def _read_dsh_turns(path, limit=20):
    """Extract (role, text) pairs from a dsh session file."""
    import json as _json
    data = None
    try:
        if path.endswith(".zstd"):
            import zstandard as _zstd
            with open(path, "rb") as fh:
                data = _zstd.ZstdDecompressor().stream_reader(fh).read()
        else:
            with open(path, "rb") as fh:
                data = fh.read()
    except ImportError:
        return []          # zstandard not installed; caller falls back to Codex
    except Exception:
        return []

    turns = []
    for line in data.decode("utf-8", "ignore").splitlines():
        try:
            d = _json.loads(line)
        except Exception:
            continue
        kind = d.get("type")
        payload = d.get("data") or {}
        if kind == "user/message":
            # source.kind == "user" filters out harness-injected notices
            if (payload.get("source") or {}).get("kind") not in (None, "user"):
                continue
            txt = _blocks_text(payload.get("content"))
        elif kind == "assistant/message":
            txt = _blocks_text((payload.get("message") or {}).get("content"))
        else:
            continue
        txt = (txt or "").strip()
        if not txt or len(txt) < 2:
            continue
        if any(txt.startswith(n) or n in txt[:60] for n in _DSH_NOISE):
            continue
        turns.append(("user" if kind == "user/message" else "assistant", txt))
    return turns[-limit:]


def latest_dsh_context(max_turns=8, max_chars=6000):
    """Last few turns of the live dsh session, as plain text."""
    for fp in _iter_dsh_sessions()[:3]:
        turns = _read_dsh_turns(fp, limit=max_turns)
        if len(turns) >= 2:
            return _format_turns(turns, max_chars)
    return ""


def freshest_context(max_turns=8, max_chars=6000):
    """Pick whichever source is newer: the live dsh session or a Codex rollout."""
    import json as _json
    best = (0.0, "")
    for fn in (latest_dsh_context, latest_codex_context):
        try:
            ctx = fn(max_turns, max_chars)
        except Exception:
            continue
        if not ctx:
            continue
        # crude freshness probe: which source produced this text
        src_is_dsh = fn is latest_dsh_context
        files = _iter_dsh_sessions() if src_is_dsh else _iter_codex_sessions()
        age = (time.time() - os.path.getmtime(files[0])) if files else 1e9
        if best[1] == "" or age < best[0]:
            best = (age, ctx, "dsh" if src_is_dsh else "codex")
    if best[1]:
        return best[1], best[2]
    return "", "none"


def _format_turns(turns, max_chars):
    """Render turns newest-last, trimming from the front until it fits."""
    lines = []
    for role, text in turns:
        label = "User" if role == "user" else "Assistant"
        lines.append(f"{label}: {text}")
    blob = "\n\n".join(lines)
    if len(blob) > max_chars:
        # keep the tail: the most recent exchange matters most
        blob = "…" + blob[-max_chars:]
    return blob


# ---------------- predictor ----------------

PREDICT_SYSTEM = """You predict the user's next message in an ongoing conversation with an AI agent.

Output ONLY that message, written in the user's own voice and language (Chinese stays
Chinese). No preamble, no quotes, no explanation, no alternatives.

Rules:
- Write what the USER would say next, never what the assistant would do next. If your
  draft reads like an assistant's plan or a summary, you have the wrong perspective —
  rewrite it as the user speaking.
- Base it on the assistant's last message and what the user would naturally want next:
  push back, ask for a specific change, approve, or redirect.
- Match the user's phrasing habits and level of directness.
- Keep it short — one sentence, the way people actually type.
- If nothing sensible can be predicted, output exactly: (no prediction)"""


class Predictor:
    """On-demand prompt prediction. Nothing runs until open_session() is called."""

    def __init__(self, config=None, call_model=None, log=None):
        self.config = config or {}
        self._call_model = call_model
        self._log = log or (lambda m: None)
        self.active = False
        self.opened_at = None
        self.requests = 0
        self.chars_read = 0

        # bounds
        self.max_turns = int(self.config.get("predict_max_turns", 8))
        self.max_chars = int(self.config.get("predict_max_chars", 6000))
        self.min_interval = float(self.config.get("predict_min_interval", 2.0))
        self._last_call = 0.0

    # ---- session control ----
    def open_session(self):
        """Start accepting predictions. Context is read lazily, per request."""
        self.active = True
        self.opened_at = time.time()
        self.requests = 0
        self.chars_read = 0
        self._log("predict: session opened")

    def close_session(self):
        """Stop. No further context reads or model calls happen after this."""
        self.active = False
        self._log(f"predict: session closed (requests={self.requests}, chars_read={self.chars_read})")

    def stats(self):
        return {
            "active": self.active,
            "requests": self.requests,
            "chars_read": self.chars_read,
            "elapsed_sec": round(time.time() - self.opened_at, 1) if self.opened_at else 0,
        }

    # ---- prediction ----
    def predict(self, context=None):
        """One prediction. Returns the predicted prompt, or '' when unavailable."""
        if not self.active:
            self._log("predict: ignored, session not open")
            return ""

        # throttle: protect against a UI firing on every keystroke
        now = time.time()
        if now - self._last_call < self.min_interval:
            return ""
        self._last_call = now

        ctx = context if context is not None else None
        if ctx is None:
            ctx, src = freshest_context(self.max_turns, self.max_chars)
            self.last_source = src
        if not ctx:
            self._log("predict: no context available")
            return ""
        # The cap applies to every path, including explicitly supplied context: a caller
        # passing a whole file by mistake should not silently bill thousands of tokens.
        if len(ctx) > self.max_chars:
            ctx = "…" + ctx[-(self.max_chars - 1):]
            self._log(f"predict: context trimmed to {self.max_chars} chars")
        self.chars_read += len(ctx)

        user_msg = f"Conversation so far:\n\n{ctx}\n\nWhat is the user's most likely next prompt?"
        try:
            # Reasoning models spend tokens thinking before emitting text; a small budget
            # yields an empty message. 600 is the measured floor for a one-sentence answer.
            out = self._call_model(PREDICT_SYSTEM, user_msg, max_tokens=600, temperature=0.4)
        except AttributeError:
            # The shared client raises when the model returns an empty message
            # (short max_tokens with a reasoning model). Treat it as "no prediction".
            self._log("predict: empty response from model")
            return ""
        except Exception as e:
            self._log(f"predict: call failed {type(e).__name__}: {e}")
            return ""
        self.requests += 1

        out = (out or "").strip().strip('"').strip()
        if not out or out.lower().startswith("(no prediction"):
            return ""
        # a prediction longer than a couple of sentences is not a prompt, it is an essay
        if len(out) > 300:
            out = out[:300].rsplit(" ", 1)[0]
        self._log(f"predict: {len(ctx)} chars -> {len(out)} chars")
        return out

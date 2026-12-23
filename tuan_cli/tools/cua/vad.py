# -*- coding: utf-8 -*-
"""语音活动检测与端点判定：把「话没说完就动手」做成可测的工程件。

对齐 Opensky 口径：本地短路约 266ms 里含 260ms 刻意等待语句结束的静音窗口。
本模块提供能量 VAD + 可插后端（WAV / numpy 帧流 / 外部 ASR），
输出 partial（未完成意图）与 final 两种事件。
"""
from __future__ import annotations

import wave
from dataclasses import dataclass
from typing import Callable, Optional

@dataclass
class VadEvent:
    kind: str          # speech_start | partial | final | silence
    t: float
    text: str = ""
    energy: float = 0.0

class EnergyVAD:
    def __init__(self,
                 sample_rate: int = 16000,
                 frame_ms: float = 20.0,
                 speech_threshold: float = 0.012,
                 silence_ms: float = 260.0,
                 max_utterance_ms: float = 8000.0,
                 transcriber: Optional[Callable[[bytes], str]] = None) -> None:
        self.sample_rate = sample_rate
        self.frame_samples = int(sample_rate * frame_ms / 1000)
        self.speech_threshold = speech_threshold
        self.silence_ms = silence_ms
        self.max_utterance_ms = max_utterance_ms
        self.transcriber = transcriber
        self._buf = bytearray()
        self._in_speech = False
        self._silence_frames = 0
        self._speech_frames = 0
        self._t = 0.0
        self.events: list[VadEvent] = []

    @staticmethod
    def energy(pcm: bytes) -> float:
        import array
        a = array.array("h"); a.frombytes(pcm[:len(pcm)//2*2])
        if not a:
            return 0.0
        return float((sum(x*x for x in a) / len(a)) ** 0.5 / 32768.0)

    def feed(self, pcm: bytes) -> list[VadEvent]:
        out: list[VadEvent] = []
        step = self.frame_samples * 2
        for i in range(0, len(pcm) - step + 1, step):
            frame = pcm[i:i+step]
            self._t += self.frame_samples / self.sample_rate
            e = self.energy(frame)
            speech = e >= self.speech_threshold
            if speech:
                self._buf.extend(frame)
                self._speech_frames += 1
                self._silence_frames = 0
                if not self._in_speech:
                    self._in_speech = True
                    ev = VadEvent("speech_start", self._t, energy=e)
                    out.append(ev); self.events.append(ev)
            elif self._in_speech:
                self._silence_frames += 1
                silence = self._silence_frames * self.frame_samples / self.sample_rate * 1000
                if silence >= self.silence_ms:
                    ev = VadEvent("final", self._t, text=self._transcribe(), energy=e)
                    out.append(ev); self.events.append(ev)
                    self._reset()
                elif self._speech_frames * self.frame_samples / self.sample_rate * 1000 >= self.max_utterance_ms:
                    ev = VadEvent("final", self._t, text=self._transcribe(), energy=e)
                    out.append(ev); self.events.append(ev)
                    self._reset()
        return out

    def partial(self, text: str = "") -> VadEvent:
        """流式 ASR 的增量意图：可在 final 之前就触发短路命令。"""
        ev = VadEvent("partial", self._t, text=text)
        self.events.append(ev)
        return ev

    def _transcribe(self) -> str:
        if self.transcriber:
            try:
                return self.transcriber(bytes(self._buf))
            except Exception:
                return ""
        return ""

    def _reset(self) -> None:
        self._buf.clear(); self._in_speech = False
        self._silence_frames = 0; self._speech_frames = 0

    @classmethod
    def from_wav(cls, path: str, **kw) -> tuple["EnergyVAD", list[VadEvent]]:
        with wave.open(path, "rb") as w:
            pcm = w.readframes(w.getnframes())
            v = cls(sample_rate=w.getframerate(), **kw)
            return v, v.feed(pcm)

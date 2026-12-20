/**
 * Full-duplex Web Audio pipeline (24 kHz mono PCM16) for L.U.N.A.
 * Uses inline Blob URL AudioWorklet so it works identically under dev and file:// builds.
 */

const CAPTURE_WORKLET_CODE = `
class LunaPcmCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 24000;
    this.acc = 0;
    this.buf = new Int16Array(1200); // 50 ms at 24 kHz
    this.pos = 0;
  }
  process(inputs) {
    const input = inputs[0]?.[0];
    if (!input) return true;
    let sumSq = 0;
    for (let i = 0; i < input.length; i++) sumSq += input[i] * input[i];
    const rms = Math.sqrt(sumSq / input.length);
    for (let i = 0; i < input.length; i++) {
      this.acc += 1;
      if (this.acc >= this.ratio) {
        this.acc -= this.ratio;
        const s = Math.max(-1, Math.min(1, input[i]));
        this.buf[this.pos++] = s < 0 ? s * 0x8000 : s * 0x7fff;
        if (this.pos >= this.buf.length) {
          const out = this.buf.slice(0, this.pos);
          this.port.postMessage({ pcm: out.buffer, rms }, [out.buffer]);
          this.pos = 0;
        }
      }
    }
    return true;
  }
}
registerProcessor("luna-pcm-capture", LunaPcmCapture);
`;

export class LunaMicStreamer {
  private ctx: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private node: AudioWorkletNode | null = null;
  private sink: GainNode | null = null;
  private active = false;
  private heardSpeech = false;
  private lastSpeechAt = 0;
  private ended = false;

  async start(
    onPcmChunk: (chunk: ArrayBuffer) => void,
    onLevel: (rms: number) => void,
    onUtteranceEnd?: () => void
  ): Promise<void> {
    if (this.active) return;
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
    });
    const ctx = new AudioContext();
    if (ctx.state === "suspended") {
      await ctx.resume().catch(() => {});
    }
    const blob = new Blob([CAPTURE_WORKLET_CODE], { type: "application/javascript" });
    const url = URL.createObjectURL(blob);
    await ctx.audioWorklet.addModule(url);
    URL.revokeObjectURL(url);

    const src = ctx.createMediaStreamSource(stream);
    const node = new AudioWorkletNode(ctx, "luna-pcm-capture");
    const sink = ctx.createGain();
    sink.gain.value = 0; // silent sink keeps the worklet ticking without echo

    this.heardSpeech = false;
    this.lastSpeechAt = performance.now();
    this.ended = false;

    node.port.onmessage = (ev) => {
      if (!this.active) return;
      const { pcm, rms } = ev.data as { pcm: ArrayBuffer; rms: number };
      onPcmChunk(pcm);
      onLevel(Math.min(1, rms * 6));

      if (onUtteranceEnd && !this.ended) {
        const now = performance.now();
        if (rms > 0.02) {
          this.heardSpeech = true;
          this.lastSpeechAt = now;
        } else if (this.heardSpeech && now - this.lastSpeechAt > 1100) {
          this.ended = true;
          onUtteranceEnd();
        }
      }
    };
    src.connect(node);
    node.connect(sink);
    sink.connect(ctx.destination);
    this.ctx = ctx;
    this.stream = stream;
    this.node = node;
    this.sink = sink;
    this.active = true;
  }

  stop(): void {
    this.active = false;
    this.ended = true;
    if (this.node) {
      this.node.disconnect();
      this.node = null;
    }
    if (this.sink) {
      this.sink.disconnect();
      this.sink = null;
    }
    if (this.stream) {
      this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
    }
    if (this.ctx) {
      this.ctx.close().catch(() => {});
      this.ctx = null;
    }
  }
}

export class LunaVoicePlayer {
  private ctx: AudioContext | null = null;
  private nextTime = 0;
  private sources: Set<AudioBufferSourceNode> = new Set();

  private ensureCtx(): AudioContext {
    if (!this.ctx) {
      this.ctx = new AudioContext({ sampleRate: 24000 });
    }
    return this.ctx;
  }

  unlock(): void {
    const ctx = this.ensureCtx();
    if (ctx.state === "suspended") {
      ctx.resume().catch(() => {});
    }
    this.nextTime = Math.max(this.nextTime, ctx.currentTime);
  }

  async playPcm16(buffer: ArrayBuffer): Promise<void> {
    const ctx = this.ensureCtx();
    if (ctx.state === "suspended") {
      await ctx.resume().catch(() => {});
    }
    const view = new Int16Array(buffer);
    if (view.length === 0) return;
    const audioBuf = ctx.createBuffer(1, view.length, 24000);
    const ch = audioBuf.getChannelData(0);
    for (let i = 0; i < view.length; i++) {
      ch[i] = view[i] / 0x8000;
    }
    const src = ctx.createBufferSource();
    src.buffer = audioBuf;
    src.connect(ctx.destination);
    const now = ctx.currentTime;
    if (this.nextTime < now || this.nextTime - now > 10) {
      this.nextTime = now + 0.02;
    }
    src.start(this.nextTime);
    this.nextTime += audioBuf.duration;
    this.sources.add(src);
    src.onended = () => this.sources.delete(src);
  }

  flush(): void {
    for (const s of this.sources) {
      try {
        s.stop();
      } catch {
        // ignore
      }
    }
    this.sources.clear();
    if (this.ctx) {
      this.nextTime = this.ctx.currentTime;
    }
  }
}

export class LunaSpeechSynth {
  speak(text: string): void {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
    const clean = text.trim();
    if (!clean) return;
    try {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(clean);
      const voices = window.speechSynthesis.getVoices();
      const preferred =
        voices.find((v) => /natural|aria|jenny|zira|samantha/i.test(v.name) && v.lang.startsWith("en")) ||
        voices.find((v) => v.lang.startsWith("en"));
      if (preferred) u.voice = preferred;
      u.rate = 1.05;
      u.pitch = 1.02;
      window.speechSynthesis.speak(u);
    } catch {
      // ignore synthesis errors
    }
  }

  stop(): void {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
    try {
      window.speechSynthesis.cancel();
    } catch {
      // ignore
    }
  }
}

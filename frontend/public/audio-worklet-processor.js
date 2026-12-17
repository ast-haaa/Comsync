class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.targetSampleRate = 16000;
    this.chunkSize = 800; // 50ms at 16kHz
    this.buffer = new Float32Array(this.chunkSize);
    this.bufferIndex = 0;
    this.phase = 0;
    this.muted = false;
    this.lastInputSample = 0;

    this.port.onmessage = (event) => {
      if (event.data && event.data.type === "mute") {
        this.muted = Boolean(event.data.muted);
        if (this.muted) {
          this.bufferIndex = 0;
        }
      }
    };
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || input.length === 0) {
      return true;
    }

    const channel = input[0];
    if (!channel || channel.length === 0) {
      return true;
    }

    if (this.muted) {
      return true;
    }

    const ratio = sampleRate / this.targetSampleRate;

    if (ratio <= 1.001 && ratio >= 0.999) {
      for (let i = 0; i < channel.length; i += 1) {
        this.pushSample(channel[i]);
      }
    } else {
      let pos = this.phase;
      while (pos < channel.length) {
        const idx = Math.floor(pos);
        const frac = pos - idx;
        const s0 = idx === 0 ? this.lastInputSample : channel[idx - 1];
        const s1 = channel[idx];
        const interpolated = s0 + (s1 - s0) * frac;
        this.pushSample(interpolated);
        pos += ratio;
      }
      this.phase = pos - channel.length;
      this.lastInputSample = channel[channel.length - 1];
    }

    return true;
  }

  pushSample(sample) {
    this.buffer[this.bufferIndex] = sample;
    this.bufferIndex += 1;

    if (this.bufferIndex >= this.chunkSize) {
      const pcm = new Int16Array(this.chunkSize);
      let sumSquares = 0;

      for (let i = 0; i < this.chunkSize; i += 1) {
        const clamped = Math.max(-1, Math.min(1, this.buffer[i]));
        sumSquares += clamped * clamped;
        pcm[i] = clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff);
      }

      const rms = Math.sqrt(sumSquares / this.chunkSize);
      this.port.postMessage(
        { type: "audio", pcmBuffer: pcm.buffer, level: rms },
        [pcm.buffer]
      );
      this.bufferIndex = 0;
    }
  }
}

registerProcessor("pcm-capture-processor", PcmCaptureProcessor);

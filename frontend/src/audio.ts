/** Small synthesized sound effects (no audio files). Sounds follow server events only. */
export class Sfx {
  private ctx?: AudioContext;
  private motor?: { osc: OscillatorNode; gain: GainNode };
  enabled = true;

  /** Browsers only allow audio after a user gesture. */
  unlock(): void {
    if (!this.ctx) this.ctx = new AudioContext();
    if (this.ctx.state === "suspended") void this.ctx.resume();
  }

  private tone(freq: number, start: number, dur: number, type: OscillatorType = "square", vol = 0.08): void {
    if (!this.enabled || !this.ctx) return;
    const t0 = this.ctx.currentTime + start;
    const osc = this.ctx.createOscillator();
    const gain = this.ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, t0);
    gain.gain.setValueAtTime(vol, t0);
    gain.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    osc.connect(gain).connect(this.ctx.destination);
    osc.start(t0);
    osc.stop(t0 + dur + 0.02);
  }

  coin(): void {
    this.tone(988, 0, 0.08);
    this.tone(1319, 0.08, 0.25);
  }

  click(): void {
    this.tone(440, 0, 0.04, "triangle", 0.05);
  }

  /** Countdown tick in the last seconds of AIM. */
  tick(): void {
    this.tone(1760, 0, 0.05, "square", 0.04);
  }

  reject(): void {
    this.tone(180, 0, 0.15, "sawtooth", 0.05);
  }

  win(): void {
    [523, 659, 784, 1047, 1319].forEach((f, i) => this.tone(f, i * 0.09, 0.22, "square", 0.07));
  }

  setMotor(on: boolean): void {
    if (!this.ctx) return;
    if (on && this.enabled && !this.motor) {
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();
      osc.type = "sawtooth";
      osc.frequency.value = 70;
      gain.gain.value = 0.015;
      osc.connect(gain).connect(this.ctx.destination);
      osc.start();
      this.motor = { osc, gain };
    } else if ((!on || !this.enabled) && this.motor) {
      this.motor.osc.stop();
      this.motor = undefined;
    }
  }
}

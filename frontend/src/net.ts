/** WebSocket connection with automatic reconnect to the same session. */
export type Message = Record<string, unknown> & { type: string };

export interface ConnectionHandlers {
  onMessage(msg: Message): void;
  onStatus(status: "connecting" | "open" | "closed"): void;
}

export class Connection {
  private ws?: WebSocket;
  private retry = 0;
  private closedByUser = false;
  sessionId: string | null;
  /** coin requests not yet answered; resent with the same id after a reconnect */
  private pendingCoins = new Map<string, Message>();

  constructor(public stage: string, private readonly handlers: ConnectionHandlers, sessionId: string | null) {
    this.sessionId = sessionId;
  }

  connect(): void {
    this.handlers.onStatus("connecting");
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const params = new URLSearchParams({ stage: this.stage });
    if (this.sessionId) params.set("session", this.sessionId);
    const ws = new WebSocket(`${proto}://${location.host}/ws?${params}`);
    this.ws = ws;
    ws.onopen = () => {
      this.retry = 0;
      this.handlers.onStatus("open");
      for (const msg of this.pendingCoins.values()) ws.send(JSON.stringify(msg));
    };
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data as string) as Message;
      if (msg.type === "hello") this.sessionId = msg.session_id as string;
      if (msg.type === "event" && typeof msg.request_id === "string") this.pendingCoins.delete(msg.request_id);
      if (msg.type === "error" && msg.reason === "unknown_stage") this.sessionId = null;
      this.handlers.onMessage(msg);
    };
    ws.onclose = () => {
      this.handlers.onStatus("closed");
      if (this.closedByUser) return;
      const delay = Math.min(5000, 300 * 2 ** this.retry++);
      setTimeout(() => this.connect(), delay);
    };
  }

  send(msg: Message): boolean {
    if (msg.type === "coin_insert") this.pendingCoins.set(msg.request_id as string, msg);
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(msg));
      return true;
    }
    return false;
  }

  close(): void {
    this.closedByUser = true;
    this.ws?.close();
  }
}

import type {
  AppearanceConfig,
  AudioLevelsPayload,
  BridgeResult,
  LanguageChoice,
  MonitoringMode,
  ShriQtBridge,
  StudioSnapshot,
} from "./contracts";

declare global {
  interface Window {
    qt?: {
      webChannelTransport?: unknown;
    };
    QWebChannel?: new (
      transport: unknown,
      callback: (channel: { objects: { shriBridge?: ShriQtBridge } }) => void
    ) => void;
  }
}

export const SYNTHETIC_DEFAULT_SNAPSHOT: StudioSnapshot = {
  version: 1,
  revision: 1,
  owner: "Nithish",
  assistant: "Shri",
  language: "Tanglish",
  timezone: "Asia/Kolkata",
  connection: "ready",
  provider: "local_commands",
  providerLabel: "Local mode",
  providers: [
    {
      id: "local_commands",
      offline: true,
      billingType: "free_local",
      text: true,
      vision: false,
      tools: true,
      models: [],
      selectedModel: "",
    },
    {
      id: "ollama",
      offline: true,
      billingType: "free_local",
      text: true,
      vision: false,
      tools: true,
      models: ["qwen2.5:7b"],
      selectedModel: "qwen2.5:7b",
    },
  ],
  assistantState: "IDLE",
  permissions: {
    microphoneMuted: true,
    monitoringMode: "off",
    cloudEnabled: false,
    paidApiEnabled: false,
  },
  oauthStatus: "Not connected",
  usage: {
    totalEstimatedUsd: 0,
    limitUsd: 5.0,
    ratio: 0,
    warningReached: false,
    blocked: false,
    displayTotal: "$0.0000",
    hasUnknown: false,
  },
  memories: [],
  reminders: [],
  conversation: [],
  appearance: {
    theme: "digital-soul",
    quality: "auto",
    motion_speed: 1.0,
    reduced_motion: false,
    accent_override: null,
    floating_widget: false,
  },
  pendingApproval: null,
  activeTask: null,
  lastError: null,
};

function parseBridgeResponse<T>(raw: string): BridgeResult<T> {
  try {
    return JSON.parse(raw) as BridgeResult<T>;
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : "Invalid bridge JSON" };
  }
}

export class StudioTransport {
  private bridge: ShriQtBridge | null = null;
  private isQtConnected = false;

  async connect(
    onSnapshot: (snap: StudioSnapshot) => void,
    onAudio: (levels: AudioLevelsPayload) => void
  ): Promise<boolean> {
    for(let i=0;i<40 && !(window.qt?.webChannelTransport && window.QWebChannel);i++){
      await new Promise(resolve=>window.setTimeout(resolve,100));
    }
    if (window.qt?.webChannelTransport && window.QWebChannel) {
      return new Promise<boolean>((resolve) => {
        new window.QWebChannel!(
          window.qt!.webChannelTransport,
          (channel: { objects: { shriBridge?: ShriQtBridge } }) => {
          const b = channel.objects.shriBridge;
          if (!b) {
            resolve(false);
            return;
          }
          this.bridge = b;
          this.isQtConnected = true;
          b.snapshotChanged?.connect((jsonStr: string) => {
            try {
              onSnapshot(JSON.parse(jsonStr) as StudioSnapshot);
            } catch {
              // Ignore malformed signal payload
            }
          });
          b.audioLevels?.connect((jsonStr: string) => {
            try {
              onAudio(JSON.parse(jsonStr) as AudioLevelsPayload);
            } catch {
              // Ignore malformed audio payload
            }
          });
          resolve(true);
        });
      });
    }
    return false;
  }

  get connectedToQt(): boolean {
    return this.isQtConnected;
  }

  async getSnapshot(): Promise<BridgeResult<StudioSnapshot>> {
    if (!this.bridge) {
      return { ok:false,error:"Bridge not connected" };
    }
    const raw = await Promise.resolve(this.bridge.getSnapshot());
    return parseBridgeResponse<StudioSnapshot>(raw);
  }

  async sendText(text: string): Promise<BridgeResult> {
    if (!this.bridge) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.sendText(text)));
  }

  async toggleMic(muted?: boolean): Promise<BridgeResult<{ microphoneMuted: boolean }>> {
    if (!this.bridge) {
      return { ok: false, error: "Bridge not connected" };
    }
    const arg = muted === undefined ? "toggle" : JSON.stringify(muted);
    return parseBridgeResponse(await Promise.resolve(this.bridge.toggleMic(arg)));
  }

  async setMonitoringMode(mode: MonitoringMode): Promise<BridgeResult<{ monitoringMode: MonitoringMode }>> {
    if (!this.bridge) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.setMonitoringMode(mode)));
  }

  async stopAll(): Promise<BridgeResult<{ invalidated: number }>> {
    if (!this.bridge) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.stopAll()));
  }

  async selectProvider(providerId: string, modelId = ""): Promise<BridgeResult> {
    if (!this.bridge) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.selectProvider(providerId, modelId)));
  }

  async togglePaidApi(enabled: boolean): Promise<BridgeResult> {
    if (!this.bridge) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.togglePaidApi(enabled)));
  }

  async saveApiKey(secretName: string, value: string): Promise<BridgeResult<{ message: string }>> {
    if (!this.bridge) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.saveApiKey(secretName, value)));
  }

  async chatgptSignin(): Promise<BridgeResult<{ status: string }>> {
    if (!this.bridge) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.chatgptSignin()));
  }

  async chatgptDisconnect(): Promise<BridgeResult<{ status: string }>> {
    if (!this.bridge) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.chatgptDisconnect()));
  }

  async createMemory(title: string, body: string): Promise<BridgeResult> {
    if (!this.bridge) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.createMemory(title, body)));
  }

  async deleteMemory(noteId: string): Promise<BridgeResult> {
    if (!this.bridge) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.deleteMemory(noteId)));
  }

  async clearConversation(): Promise<BridgeResult> {
    if (!this.bridge) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.clearConversation()));
  }

  async updateAppearance(payload: Partial<AppearanceConfig>): Promise<BridgeResult<{ appearance: AppearanceConfig }>> {
    if (!this.bridge) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.updateAppearance(JSON.stringify(payload))));
  }

  async updateGeneralSettings(payload: { owner?: string; language?: LanguageChoice }): Promise<BridgeResult> {
    if (!this.bridge) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.updateGeneralSettings(JSON.stringify(payload))));
  }

  async manageApps(): Promise<BridgeResult> {
    if (!this.bridge?.manageApps) {
      return { ok: false, error: "Open SHRI on Windows to manage installed applications." };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.manageApps()));
  }
  async manageAccess(): Promise<BridgeResult> {
    if (!this.bridge?.manageAccess) {
      return { ok: false, error: "Open SHRI on Windows to manage installed applications." };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.manageAccess()));
  }

  async updateVoiceSettings(payload: Record<string, unknown>): Promise<BridgeResult> {
    if (!this.bridge?.updateVoiceSettings) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.updateVoiceSettings(JSON.stringify(payload))));
  }

  async testMicrophone(): Promise<BridgeResult<Record<string, unknown>>> {
    if (!this.bridge?.testMicrophone) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.testMicrophone()));
  }

  async testSpeaker(): Promise<BridgeResult<Record<string, unknown>>> {
    if (!this.bridge?.testSpeaker) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.testSpeaker()));
  }

  async revokePermission(toolId: string, scopeKey: string): Promise<BridgeResult> {
    if (!this.bridge?.revokePermission) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.revokePermission(toolId, scopeKey)));
  }

  async revokeAllPermissions(): Promise<BridgeResult> {
    if (!this.bridge?.revokeAllPermissions) {
      return { ok: false, error: "Bridge not connected" };
    }
    return parseBridgeResponse(await Promise.resolve(this.bridge.revokeAllPermissions()));
  }

  windowAction(action: "minimize" | "maximize" | "close" | "drag"): void {
    this.bridge?.windowAction(action);
  }
}

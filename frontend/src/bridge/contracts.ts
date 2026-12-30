export type ThemeId = "digital-soul" | "neural-orb" | "living-universe";
export type QualityLevel = "auto" | "low" | "medium" | "high";
export type MonitoringMode = "off" | "basic" | "smart" | "intelligent";
export type LanguageChoice = "Tanglish" | "Tamil" | "English";

export type AssistantStateName =
  | "STARTING"
  | "IDLE"
  | "LISTENING"
  | "PROCESSING"
  | "SPEAKING"
  | "WAITING_APPROVAL"
  | "EXECUTING"
  | "OFFLINE"
  | "ERROR";

export type DrawerTab = "home" | "chat" | "memory" | "privacy" | "settings" | "usage";

export interface ProviderInfo {
  id: string;
  offline: boolean;
  billingType: string;
  text: boolean;
  vision: boolean;
  tools: boolean;
  models: string[];
  selectedModel: string;
}

export interface PermissionsSnapshot {
  microphoneMuted: boolean;
  monitoringMode: MonitoringMode;
  cloudEnabled: boolean;
  paidApiEnabled: boolean;
}

export interface UsageSnapshot {
  totalEstimatedUsd: number;
  limitUsd: number;
  ratio: number;
  warningReached: boolean;
  blocked: boolean;
  displayTotal: string;
  hasUnknown: boolean;
}

export interface MemoryItem {
  id: string;
  title: string;
  body: string;
  createdAt: string;
}

export interface ReminderItem {
  id: string;
  message: string;
  dueUtc: string;
  status: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  providerId: string;
  timestamp: string;
  status: "sent" | "streaming" | "final" | "error";
}

export interface AppearanceConfig {
  theme: ThemeId;
  quality: QualityLevel;
  motion_speed: number;
  reduced_motion: boolean;
  accent_override: string | null;
  floating_widget: boolean;
}

export interface PendingApproval {
  ticketId: string;
  toolId: string;
  previewText: string;
  source: string;
  target: string;
}

export interface StudioSnapshot {
  version: number;
  revision: number;
  owner: string;
  assistant: string;
  language: LanguageChoice;
  timezone: string;
  connection: "ready" | "offline";
  provider: string;
  providerLabel: string;
  providers: ProviderInfo[];
  assistantState: AssistantStateName;
  permissions: PermissionsSnapshot;
  oauthStatus: string;
  usage: UsageSnapshot;
  memories: MemoryItem[];
  reminders: ReminderItem[];
  conversation: ChatMessage[];
  appearance: AppearanceConfig;
  pendingApproval: PendingApproval | null;
  activeTask: string | null;
  lastError: string | null;
}

export interface AudioLevelsPayload {
  inputLevel: number;
  outputLevel: number;
  isApproximate: boolean;
}

export interface BridgeResult<T = Record<string, unknown>> {
  ok: boolean;
  data?: T;
  error?: string;
}

export interface ShriQtBridge {
  getSnapshot(): Promise<string> | string;
  sendText(text: string): Promise<string> | string;
  toggleMic(mutedJson: string): Promise<string> | string;
  setMonitoringMode(mode: string): Promise<string> | string;
  stopAll(): Promise<string> | string;
  selectProvider(providerId: string, modelId: string): Promise<string> | string;
  togglePaidApi(enabled: boolean): Promise<string> | string;
  saveApiKey(secretName: string, value: string): Promise<string> | string;
  chatgptSignin(): Promise<string> | string;
  chatgptDisconnect(): Promise<string> | string;
  createMemory(title: string, body: string): Promise<string> | string;
  deleteMemory(noteId: string): Promise<string> | string;
  clearConversation(): Promise<string> | string;
  updateAppearance(payloadJson: string): Promise<string> | string;
  updateGeneralSettings(payloadJson: string): Promise<string> | string;
  windowAction(action: "minimize" | "maximize" | "close" | "drag"): void;
  openExternalUrl(url: string): Promise<boolean> | boolean;
  snapshotChanged?: { connect(cb: (json: string) => void): void; disconnect?(cb: (json: string) => void): void };
  audioLevels?: { connect(cb: (json: string) => void): void; disconnect?(cb: (json: string) => void): void };
}

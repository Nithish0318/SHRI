import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type {
  AppearanceConfig,
  AudioLevelsPayload,
  DrawerTab,
  LanguageChoice,
  MonitoringMode,
  StudioSnapshot,
  ThemeId,
} from "../bridge/contracts";
import { SYNTHETIC_DEFAULT_SNAPSHOT, StudioTransport } from "../bridge/transport";

interface StudioContextValue {
  snapshot: StudioSnapshot;
  activeTab: DrawerTab;
  setActiveTab: (tab: DrawerTab) => void;
  draft: string;
  setDraft: (val: string) => void;
  audioLevels: AudioLevelsPayload;
  previewTheme: ThemeId | null;
  setPreviewTheme: (theme: ThemeId | null) => void;
  activeTheme: ThemeId;
  isThemeFading: boolean;
  isFirstLaunch: boolean;
  systemReducedMotion: boolean;
  effectiveReducedMotion: boolean;
  statusBanner: string | null;
  clearStatusBanner: () => void;
  sendText: (text: string) => Promise<boolean>;
  toggleMic: (muted?: boolean) => Promise<void>;
  setMonitoringMode: (mode: MonitoringMode) => Promise<void>;
  stopAll: () => Promise<void>;
  selectProvider: (providerId: string, modelId?: string) => Promise<void>;
  togglePaidApi: (enabled: boolean) => Promise<void>;
  saveApiKey: (secretName: string, value: string) => Promise<string>;
  chatgptSignin: () => Promise<string>;
  chatgptDisconnect: () => Promise<string>;
  createMemory: (title: string, body: string) => Promise<void>;
  deleteMemory: (noteId: string) => Promise<void>;
  clearConversation: () => Promise<void>;
  updateAppearance: (patch: Partial<AppearanceConfig>) => Promise<void>;
  updateGeneralSettings: (patch: {
    owner?: string;
    language?: LanguageChoice;
    customModelUrl?: string;
    customModelName?: string;
  }) => Promise<void>;
  manageApps: () => Promise<void>;
  manageAccess: () => Promise<void>;
  updateVoiceSettings: (patch: Record<string, unknown>) => Promise<void>;
  testMicrophone: () => Promise<Record<string, unknown>>;
  testSpeaker: () => Promise<Record<string, unknown>>;
  revokePermission: (toolId: string, scopeKey: string) => Promise<void>;
  revokeAllPermissions: () => Promise<void>;
  windowAction: (action: "minimize" | "maximize" | "close" | "drag") => void;
}

const StudioContext = createContext<StudioContextValue | null>(null);

const FIRST_LAUNCH_STORAGE_KEY = "shri_studio_launched_before";

export const StudioProvider: React.FC<{
  children: React.ReactNode;
  initialSnapshot?: StudioSnapshot;
  transportOverride?: StudioTransport;
}> = ({ children, initialSnapshot, transportOverride }) => {
  const preview = ["localhost","127.0.0.1"].includes(location.hostname)
    && location.protocol === "http:" && new URLSearchParams(location.search).get("preview") === "1";
  const [phase,setPhase]=useState(initialSnapshot || preview ? "ready" : "connecting");
  const transportRef = useRef<StudioTransport>(transportOverride ?? new StudioTransport());
  const [snapshot, setSnapshot] = useState<StudioSnapshot>(
    initialSnapshot ?? SYNTHETIC_DEFAULT_SNAPSHOT
  );
  const [activeTab, setActiveTab] = useState<DrawerTab>("home");
  const [draft, setDraft] = useState<string>("");
  const [audioLevels, setAudioLevels] = useState<AudioLevelsPayload>({
    inputLevel: 0,
    outputLevel: 0,
    isApproximate: true,
  });
  const [previewTheme, setPreviewThemeState] = useState<ThemeId | null>(null);
  const [isThemeFading, setIsThemeFading] = useState(false);
  const [statusBanner, setStatusBanner] = useState<string | null>(null);

  const [isFirstLaunch] = useState<boolean>(() => {
    try {
      const seen = localStorage.getItem(FIRST_LAUNCH_STORAGE_KEY);
      if (!seen) {
        localStorage.setItem(FIRST_LAUNCH_STORAGE_KEY, "1");
        return true;
      }
      return false;
    } catch {
      return false;
    }
  });

  const [systemReducedMotion, setSystemReducedMotion] = useState<boolean>(() => {
    if (typeof window === "undefined" || !window.matchMedia) return false;
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  });

  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const listener = (ev: MediaQueryListEvent) => setSystemReducedMotion(ev.matches);
    mq.addEventListener("change", listener);
    return () => mq.removeEventListener("change", listener);
  }, []);

  const applySnapshot = useCallback((next: StudioSnapshot) => {
    setSnapshot((prev) => {
      if (next.revision < prev.revision && next.version === prev.version) {
        return prev;
      }
      return next;
    });
  }, []);

  useEffect(() => {
    if (initialSnapshot || preview) return;
    let mounted = true;
    const transport = transportRef.current;

    const timer = window.setTimeout(() => {
      void transport.connect(
      (nextSnap) => {
        if (mounted) applySnapshot(nextSnap);
      },
      (levels) => {
        if (mounted) setAudioLevels(levels);
      }
    ).then(async connected => {
      if (!connected) throw new Error("Unavailable");
      const res = await transport.getSnapshot();
      if (!res.ok || !res.data) throw new Error("No snapshot");
      if (mounted) { setSnapshot(res.data); setPhase("ready"); }
    }).catch(()=>{if(mounted) setPhase("failed");});
    },0);
    const timeout=window.setTimeout(()=>{if(mounted) setPhase(p=>p==="connecting"?"failed":p);},8000);
    return () => {
      mounted = false;
      window.clearTimeout(timer);
      window.clearTimeout(timeout);
    };
  }, [applySnapshot, initialSnapshot,preview]);

  const activeTheme: ThemeId = previewTheme ?? snapshot.appearance.theme ?? "digital-soul";
  const effectiveReducedMotion = Boolean(snapshot.appearance.reduced_motion || systemReducedMotion);

  const setPreviewTheme = useCallback(
    (nextTheme: ThemeId | null) => {
      if (nextTheme === previewTheme) return;
      if (!effectiveReducedMotion) {
        setIsThemeFading(true);
        window.setTimeout(() => {
          setPreviewThemeState(nextTheme);
          window.setTimeout(() => setIsThemeFading(false), 90);
        }, 140);
      } else {
        setPreviewThemeState(nextTheme);
      }
    },
    [effectiveReducedMotion, previewTheme]
  );

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", activeTheme);
    const override = snapshot.appearance.accent_override;
    if (override) {
      document.documentElement.style.setProperty("--accent-primary", override);
    } else {
      document.documentElement.style.removeProperty("--accent-primary");
    }
  }, [activeTheme, snapshot.appearance.accent_override]);

  const sendText = useCallback(async (text: string): Promise<boolean> => {
    const clean = text.trim();
    if (!clean) return false;
    if (!transportRef.current.connectedToQt) {
      // Synthetic local echo when running outside Qt host
      const now = new Date().toISOString();
      setSnapshot((prev) => ({
        ...prev,
        revision: prev.revision + 1,
        conversation: [
          ...prev.conversation,
          { id: `u-${Date.now()}`, role: "user", text: clean, providerId: prev.provider, timestamp: now, status: "sent" },
          { id: `a-${Date.now()}`, role: "assistant", text: `Preview mode: "${clean}"`, providerId: prev.provider, timestamp: now, status: "final" },
        ],
      }));
      return true;
    }
    const res = await transportRef.current.sendText(clean);
    if (!res.ok) {
      setStatusBanner(res.error ?? "Failed to send message");
      return false;
    }
    return true;
  }, []);

  const toggleMic = useCallback(async (muted?: boolean) => {
    if (!transportRef.current.connectedToQt) {
      setSnapshot((prev) => {
        const nextMuted = muted === undefined ? !prev.permissions.microphoneMuted : muted;
        return {
          ...prev,
          revision: prev.revision + 1,
          assistantState: nextMuted ? "IDLE" : "LISTENING",
          permissions: { ...prev.permissions, microphoneMuted: nextMuted },
        };
      });
      return;
    }
    const res = await transportRef.current.toggleMic(muted);
    if (!res.ok) setStatusBanner(res.error ?? "Failed to toggle microphone");
  }, []);

  const setMonitoringMode = useCallback(async (mode: MonitoringMode) => {
    if (!transportRef.current.connectedToQt) {
      setSnapshot((prev) => ({
        ...prev,
        revision: prev.revision + 1,
        permissions: { ...prev.permissions, monitoringMode: mode },
      }));
      return;
    }
    const res = await transportRef.current.setMonitoringMode(mode);
    if (!res.ok) setStatusBanner(res.error ?? "Failed to update screen monitoring");
  }, []);

  const stopAll = useCallback(async () => {
    if (!transportRef.current.connectedToQt) {
      setSnapshot((prev) => ({
        ...prev,
        revision: prev.revision + 1,
        assistantState: "IDLE",
        activeTask: null,
        pendingApproval: null,
        permissions: { ...prev.permissions, microphoneMuted: true, monitoringMode: "off", cloudEnabled: false },
      }));
      return;
    }
    const res = await transportRef.current.stopAll();
    if (!res.ok) setStatusBanner(res.error ?? "Stop all failed");
  }, []);

  const selectProvider = useCallback(async (providerId: string, modelId?: string) => {
    if (!transportRef.current.connectedToQt) {
      setSnapshot((prev) => ({ ...prev, revision: prev.revision + 1, provider: providerId, providerLabel: providerId }));
      return;
    }
    const res = await transportRef.current.selectProvider(providerId, modelId ?? "");
    if (!res.ok) setStatusBanner(res.error ?? "Could not switch provider");
  }, []);

  const togglePaidApi = useCallback(async (enabled: boolean) => {
    const res = await transportRef.current.togglePaidApi(enabled);
    if (!res.ok) setStatusBanner(res.error ?? "Could not toggle paid API");
  }, []);

  const saveApiKey = useCallback(async (secretName: string, value: string): Promise<string> => {
    const res = await transportRef.current.saveApiKey(secretName, value);
    if (!res.ok) return res.error ?? "Failed to save key";
    return res.data?.message ?? "Saved";
  }, []);

  const chatgptSignin = useCallback(async (): Promise<string> => {
    const res = await transportRef.current.chatgptSignin();
    return res.ok ? (res.data?.status ?? "Signed in") : (res.error ?? "Sign-in failed");
  }, []);

  const chatgptDisconnect = useCallback(async (): Promise<string> => {
    const res = await transportRef.current.chatgptDisconnect();
    return res.ok ? (res.data?.status ?? "Disconnected") : (res.error ?? "Disconnect failed");
  }, []);

  const createMemory = useCallback(async (title: string, body: string) => {
    const res = await transportRef.current.createMemory(title, body);
    if (!res.ok) setStatusBanner(res.error ?? "Could not save memory");
  }, []);

  const deleteMemory = useCallback(async (noteId: string) => {
    const res = await transportRef.current.deleteMemory(noteId);
    if (!res.ok) setStatusBanner(res.error ?? "Could not delete memory");
  }, []);

  const clearConversation = useCallback(async () => {
    if (!transportRef.current.connectedToQt) {
      setSnapshot((prev) => ({ ...prev, revision: prev.revision + 1, conversation: [] }));
      return;
    }
    await transportRef.current.clearConversation();
  }, []);

  const updateAppearance = useCallback(
    async (patch: Partial<AppearanceConfig>) => {
      if (patch.theme && patch.theme !== activeTheme && !effectiveReducedMotion) {
        setIsThemeFading(true);
        window.setTimeout(() => setIsThemeFading(false), 220);
      }
      setPreviewThemeState(null);
      if (!transportRef.current.connectedToQt) {
        setSnapshot((prev) => ({
          ...prev,
          revision: prev.revision + 1,
          appearance: { ...prev.appearance, ...patch },
        }));
        return;
      }
      const res = await transportRef.current.updateAppearance(patch);
      if (!res.ok) setStatusBanner(res.error ?? "Could not save appearance");
    },
    [activeTheme, effectiveReducedMotion]
  );

  const updateGeneralSettings = useCallback(
    async (patch: { owner?: string; language?: LanguageChoice }) => {
      if (!transportRef.current.connectedToQt) {
        setSnapshot((prev) => ({ ...prev, revision: prev.revision + 1, ...patch }));
        return;
      }
      const res = await transportRef.current.updateGeneralSettings(patch);
      if (!res.ok) setStatusBanner(res.error ?? "Could not update settings");
    },
    []
  );

  const manageApps = useCallback(async () => {
    const result = await transportRef.current.manageApps();
    if (!result.ok) setStatusBanner(result.error ?? "Application Manager unavailable");
  }, []);
  const manageAccess = useCallback(async () => {
    const result = await transportRef.current.manageAccess();
    if (!result.ok) setStatusBanner(result.error ?? "Access and models unavailable");
  }, []);

  const updateVoiceSettings = useCallback(async (patch: Record<string, unknown>) => {
    if (!transportRef.current.connectedToQt) {
      setSnapshot((prev) => ({
        ...prev,
        revision: prev.revision + 1,
        voice: prev.voice ? { ...prev.voice, ...patch } : undefined,
      }));
      return;
    }
    const res = await transportRef.current.updateVoiceSettings(patch);
    if (!res.ok) setStatusBanner(res.error ?? "Could not update voice settings");
  }, []);

  const testMicrophone = useCallback(async (): Promise<Record<string, unknown>> => {
    if (!transportRef.current.connectedToQt) {
      return { ok: false, error: "Desktop bridge required for live mic test." };
    }
    const res = await transportRef.current.testMicrophone();
    return res.ok && res.data ? res.data : { ok: false, error: res.error ?? "Mic test failed" };
  }, []);

  const testSpeaker = useCallback(async (): Promise<Record<string, unknown>> => {
    if (!transportRef.current.connectedToQt) {
      return { ok: false, error: "Desktop bridge required for live speaker test." };
    }
    const res = await transportRef.current.testSpeaker();
    return res.ok && res.data ? res.data : { ok: false, error: res.error ?? "Speaker test failed" };
  }, []);

  const revokePermission = useCallback(async (toolId: string, scopeKey: string) => {
    if (!transportRef.current.connectedToQt) return;
    await transportRef.current.revokePermission(toolId, scopeKey);
    const snapRes = await transportRef.current.getSnapshot();
    if (snapRes.ok && snapRes.data) {
      applySnapshot(snapRes.data);
    }
  }, [applySnapshot]);

  const revokeAllPermissions = useCallback(async () => {
    if (!transportRef.current.connectedToQt) return;
    await transportRef.current.revokeAllPermissions();
    const snapRes = await transportRef.current.getSnapshot();
    if (snapRes.ok && snapRes.data) {
      applySnapshot(snapRes.data);
    }
  }, [applySnapshot]);

  const windowAction = useCallback((action: "minimize" | "maximize" | "close" | "drag") => {
    transportRef.current.windowAction(action);
  }, []);

  const value = useMemo<StudioContextValue>(
    () => ({
      snapshot,
      activeTab,
      setActiveTab,
      draft,
      setDraft,
      audioLevels,
      previewTheme,
      setPreviewTheme,
      activeTheme,
      isThemeFading,
      isFirstLaunch,
      systemReducedMotion,
      effectiveReducedMotion,
      statusBanner,
      clearStatusBanner: () => setStatusBanner(null),
      sendText,
      toggleMic,
      setMonitoringMode,
      stopAll,
      selectProvider,
      togglePaidApi,
      saveApiKey,
      chatgptSignin,
      chatgptDisconnect,
      createMemory,
      deleteMemory,
      clearConversation,
      updateAppearance,
      updateGeneralSettings,
      manageApps,
      manageAccess,
      updateVoiceSettings,
      testMicrophone,
      testSpeaker,
      revokePermission,
      revokeAllPermissions,
      windowAction,
    }),
    [
      activeTab,
      activeTheme,
      audioLevels,
      chatgptDisconnect,
      chatgptSignin,
      clearConversation,
      createMemory,
      deleteMemory,
      draft,
      effectiveReducedMotion,
      isFirstLaunch,
      isThemeFading,
      previewTheme,
      saveApiKey,
      selectProvider,
      sendText,
      setMonitoringMode,
      setPreviewTheme,
      snapshot,
      statusBanner,
      stopAll,
      systemReducedMotion,
      testMicrophone,
      testSpeaker,
      revokePermission,
      revokeAllPermissions,
      toggleMic,
      togglePaidApi,
      updateAppearance,
      updateGeneralSettings,
      manageApps,
      manageAccess,
      updateVoiceSettings,
      windowAction,
    ]
  );

  if (phase !== "ready") return <main role="alert" style={{padding:32,color:"white",background:"#141221"}}>
    {phase==="connecting"?"Connecting to SHRI…":"Desktop connection failed. Actions are disabled."}
    {phase==="failed" && <button onClick={()=>location.reload()}>Reconnect</button>}
  </main>;
  return <StudioContext.Provider value={value}>{children}</StudioContext.Provider>;
};

export function useStudio(): StudioContextValue {
  const ctx = useContext(StudioContext);
  if (!ctx) throw new Error("useStudio must be used inside StudioProvider");
  return ctx;
}

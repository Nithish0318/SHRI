import React, { useEffect, useState } from "react";
import type {
  AppearanceConfig,
  LanguageChoice,
  QualityLevel,
  ThemeId,
} from "../bridge/contracts";
import { useStudio } from "../state/useStudioStore";

interface ThemeTileMeta {
  id: ThemeId;
  label: string;
  subtitle: string;
  bg: string;
  accentA: string;
  accentB: string;
}

const THEME_TILES: ThemeTileMeta[] = [
  {
    id: "digital-soul",
    label: "Digital Soul",
    subtitle: "Plum · Lavender & Rose particles",
    bg: "radial-gradient(circle at 50% 35%, #3a1954 0%, #08040c 78%)",
    accentA: "#B88CFF",
    accentB: "#F39CD8",
  },
  {
    id: "neural-orb",
    label: "Neural Orb",
    subtitle: "Obsidian · Cyan & Violet sphere",
    bg: "radial-gradient(circle at 50% 35%, #0b2d47 0%, #030508 78%)",
    accentA: "#22E7FF",
    accentB: "#8854FF",
  },
  {
    id: "living-universe",
    label: "Living Universe",
    subtitle: "Deep Teal · Emerald & Amber",
    bg: "linear-gradient(180deg, #072229 0%, #041014 60%, #5b3818 100%)",
    accentA: "#48F3C1",
    accentB: "#F5A623",
  },
];

export const SettingsPanel: React.FC = () => {
  const {
    snapshot,
    selectProvider,
    saveApiKey,
    updateAppearance,
    updateGeneralSettings,
    manageApps,
    updateVoiceSettings,
    testMicrophone,
    testSpeaker,
    setPreviewTheme,
    setActiveTab,
  } = useStudio();

  const [owner, setOwner] = useState(snapshot.owner);
  const [language, setLanguage] = useState<LanguageChoice>(snapshot.language);
  const [draftApp, setDraftApp] = useState<AppearanceConfig>(snapshot.appearance);
  const [customUrl, setCustomUrl] = useState(snapshot.customModel?.url ?? "");
  const [customModel, setCustomModel] = useState(snapshot.customModel?.modelName ?? "");
  const [customKey, setCustomKey] = useState("");
  const [customStatus, setCustomStatus] = useState("");
  const [savedFeedback, setSavedFeedback] = useState("");
  const [audioTestStatus, setAudioTestStatus] = useState("");

  useEffect(() => {
    setOwner(snapshot.owner);
    setLanguage(snapshot.language);
    setDraftApp(snapshot.appearance);
    setCustomUrl(snapshot.customModel?.url ?? "");
    setCustomModel(snapshot.customModel?.modelName ?? "");
  }, [snapshot.owner, snapshot.language, snapshot.appearance, snapshot.customModel]);

  useEffect(() => {
    return () => {
      setPreviewTheme(null);
    };
  }, [setPreviewTheme]);

  const currentProviderObj = snapshot.providers.find((p) => p.id === snapshot.provider);

  const handleApplyAppearance = async () => {
    await updateAppearance(draftApp);
    setSavedFeedback("Appearance saved.");
    window.setTimeout(() => setSavedFeedback(""), 2000);
  };

  const handleCancelAppearance = () => {
    setDraftApp(snapshot.appearance);
    setPreviewTheme(null);
    setSavedFeedback("Restored previous appearance.");
    window.setTimeout(() => setSavedFeedback(""), 2000);
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* Provider & Model */}
      <section style={cardStyle}>
        <h3 style={sectionTitle}>Intelligence Provider</h3>
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <select
            aria-label="Select intelligence provider"
            value={snapshot.provider}
            onChange={(e) => void selectProvider(e.target.value)}
            style={selectStyle}
          >
            {snapshot.providers.map((p) => {
              const disabled =
                (p.id === "gemini" || p.id === "openai") && !snapshot.permissions.paidApiEnabled;
              return (
                <option key={p.id} value={p.id} disabled={disabled}>
                  {p.id} ({p.offline ? "offline" : "cloud"})
                  {disabled ? " — enable Paid APIs first" : ""}
                </option>
              );
            })}
          </select>

          {currentProviderObj && currentProviderObj.models.length > 0 && (
            <select
              aria-label="Select provider model"
              value={currentProviderObj.selectedModel || currentProviderObj.models[0]}
              onChange={(e) => void selectProvider(snapshot.provider, e.target.value)}
              style={selectStyle}
            >
              {currentProviderObj.models.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          )}

          {snapshot.provider === "custom" && (
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                gap: 6,
                marginTop: 6,
                padding: 10,
                borderRadius: 10,
                background: "rgba(255,255,255,0.03)",
                border: "1px solid var(--border-subtle)",
              }}
            >
              <div style={{ fontSize: 12, fontWeight: 600, color: "var(--text-primary)" }}>
                Set up your own model (OpenAI-compatible)
              </div>
              <input
                type="url"
                value={customUrl}
                onChange={(e) => setCustomUrl(e.target.value)}
                placeholder="Endpoint URL (e.g. https://api.groq.com/openai/v1 or http://localhost:1234/v1)"
                aria-label="Custom Model Endpoint URL"
                style={inputStyle}
              />
              <input
                type="text"
                value={customModel}
                onChange={(e) => setCustomModel(e.target.value)}
                placeholder="Model name (e.g. llama-3.3-70b-versatile)"
                aria-label="Custom Model Name"
                style={inputStyle}
              />
              <input
                type="password"
                value={customKey}
                onChange={(e) => setCustomKey(e.target.value)}
                placeholder="API Key (optional for localhost)"
                aria-label="Custom Model API Key"
                style={inputStyle}
              />
              <button
                type="button"
                onClick={async () => {
                  try {
                    await updateGeneralSettings({
                      customModelUrl: customUrl.trim(),
                      customModelName: customModel.trim(),
                    });
                    if (customKey.trim()) {
                      await saveApiKey("custom_api_key", customKey.trim());
                      setCustomKey("");
                    }
                    setCustomStatus("Custom model configuration saved.");
                  } catch (err) {
                    setCustomStatus(err instanceof Error ? err.message : "Failed to save custom model.");
                  }
                }}
                style={neutralBtn}
              >
                Save Custom Model
              </button>
              {customStatus && (
                <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>{customStatus}</div>
              )}
            </div>
          )}
        </div>
      </section>

      {/* General */}
      <section style={cardStyle}>
        <h3 style={sectionTitle}>Profile &amp; Language</h3>
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <input
            type="text"
            value={owner}
            onChange={(e) => setOwner(e.target.value)}
            placeholder="Your name (greeting)"
            aria-label="Your name"
            style={inputStyle}
          />
          <select
            aria-label="Language preference"
            value={language}
            onChange={(e) => setLanguage(e.target.value as LanguageChoice)}
            style={selectStyle}
          >
            <option value="Tanglish">Tanglish</option>
            <option value="Tamil">Tamil (தமிழ்)</option>
            <option value="English">English</option>
          </select>
          <button
            type="button"
            onClick={() => void updateGeneralSettings({ owner: owner.trim() || "Nithish", language })}
            style={neutralBtn}
          >
            Save Profile
          </button>
        </div>
      </section>

      {/* Appearance */}
      <section style={cardStyle}>
        <h3 style={sectionTitle}>Appearance</h3>
        <div style={{ display: "grid", gridTemplateColumns: "1fr", gap: 8 }}>
          {THEME_TILES.map((tile) => {
            const selected = draftApp.theme === tile.id;
            return (
              <button
                key={tile.id}
                type="button"
                onClick={() => {
                  setDraftApp((prev) => ({ ...prev, theme: tile.id }));
                  setPreviewTheme(tile.id);
                }}
                aria-pressed={selected}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 12,
                  padding: 10,
                  borderRadius: 12,
                  background: selected ? "rgba(255,255,255,0.09)" : "rgba(255,255,255,0.03)",
                  border: selected
                    ? `1.5px solid ${tile.accentA}`
                    : "1px solid var(--border-subtle)",
                  color: "var(--text-primary)",
                  textAlign: "left",
                  cursor: "pointer",
                }}
              >
                <div
                  aria-hidden="true"
                  style={{
                    width: 48,
                    height: 34,
                    borderRadius: 8,
                    background: tile.bg,
                    border: `1px solid ${tile.accentA}`,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    flexShrink: 0,
                  }}
                >
                  <span
                    style={{
                      width: 14,
                      height: 14,
                      borderRadius: "50%",
                      background: `linear-gradient(135deg, ${tile.accentA}, ${tile.accentB})`,
                    }}
                  />
                </div>
                <div>
                  <div style={{ fontSize: 13, fontWeight: 600 }}>{tile.label}</div>
                  <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>{tile.subtitle}</div>
                </div>
              </button>
            );
          })}
        </div>

        <div style={{ marginTop: 12, display: "flex", flexDirection: "column", gap: 10 }}>
          <label style={labelCol}>
            <span>Graphics Quality</span>
            <select
              value={draftApp.quality}
              onChange={(e) =>
                setDraftApp((prev) => ({ ...prev, quality: e.target.value as QualityLevel }))
              }
              style={selectStyle}
            >
              <option value="auto">Auto (Integrated GPU friendly)</option>
              <option value="low">Low (30 FPS, 1k particles)</option>
              <option value="medium">Medium (45 FPS, 5k particles)</option>
              <option value="high">High (60 FPS, 15k particles)</option>
            </select>
          </label>

          <label style={labelCol}>
            <span>Motion Speed ({draftApp.motion_speed.toFixed(1)}x)</span>
            <input
              type="range"
              min={0.5}
              max={2.0}
              step={0.1}
              value={draftApp.motion_speed}
              onChange={(e) =>
                setDraftApp((prev) => ({ ...prev, motion_speed: parseFloat(e.target.value) }))
              }
            />
          </label>

          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
            <input
              type="checkbox"
              checked={draftApp.reduced_motion}
              onChange={(e) =>
                setDraftApp((prev) => ({ ...prev, reduced_motion: e.target.checked }))
              }
            />
            <span>Reduced Motion (Static artwork)</span>
          </label>

          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
            <input
              type="checkbox"
              checked={draftApp.floating_widget}
              onChange={(e) =>
                setDraftApp((prev) => ({ ...prev, floating_widget: e.target.checked }))
              }
            />
            <span>Show Floating Mini-Control</span>
          </label>

          <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
            <span>Accent Override:</span>
            <input
              type="color"
              aria-label="Accent color override"
              value={draftApp.accent_override ?? "#B88CFF"}
              onChange={(e) =>
                setDraftApp((prev) => ({ ...prev, accent_override: e.target.value }))
              }
            />
            <button
              type="button"
              onClick={() => setDraftApp((prev) => ({ ...prev, accent_override: null }))}
              style={neutralBtn}
            >
              Reset Default
            </button>
          </div>

          <div style={{ display: "flex", gap: 8, marginTop: 4 }}>
            <button type="button" onClick={() => void handleApplyAppearance()} style={accentBtn}>
              Apply
            </button>
            <button type="button" onClick={handleCancelAppearance} style={neutralBtn}>
              Cancel
            </button>
          </div>
          {savedFeedback && (
            <div style={{ fontSize: 12, color: "var(--status-ok)" }}>{savedFeedback}</div>
          )}
        </div>
      </section>

      <section style={cardStyle}>
        <h3 style={sectionTitle}>Application Manager</h3>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
          <span style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
            Search installed apps, refresh the index, and manage custom apps, folders and voice aliases.
          </span>
          <button type="button" style={{ ...neutralBtn, whiteSpace: "nowrap" }} onClick={() => void manageApps()}>
            Manage apps
          </button>
        </div>
      </section>

      {/* Privacy > Permissions shortcut */}
      <section style={cardStyle}>
        <h3 style={sectionTitle}>Privacy &amp; Permissions</h3>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
          <span style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
            Review tool risk levels and revoke stored scope approvals.
          </span>
          <button
            type="button"
            onClick={() => setActiveTab("privacy")}
            style={neutralBtn}
          >
            Open Permissions
          </button>
        </div>
      </section>

      {/* Voice & Speech */}
      {snapshot.voice && (
        <section style={cardStyle}>
          <h3 style={sectionTitle}>Voice &amp; Speech</h3>
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div style={{ fontSize: 12, color: snapshot.voice.tinyasrReady ? "var(--status-ok)" : "var(--status-warn)" }}>
              TinyASR: {snapshot.voice.tinyasrReady ? "Ready (local)" : snapshot.voice.tinyasrStatus}
            </div>
            <div style={{ fontSize: 12, color: snapshot.voice.wakeReady ? "var(--status-ok)" : "var(--status-warn)" }}>
              Wake Word: {snapshot.voice.wakeReady ? "Ready (local)" : snapshot.voice.wakeStatus}
            </div>
            {snapshot.voice.ttsSetupMessage && (
              <div
                role="alert"
                style={{
                  fontSize: 12,
                  padding: "8px 10px",
                  borderRadius: 8,
                  background: "rgba(248,113,113,0.14)",
                  border: "1px solid rgba(248,113,113,0.4)",
                  color: "#fca5a5",
                }}
              >
                {snapshot.voice.ttsSetupMessage}
              </div>
            )}

            <label style={labelCol}>
              <span>Speech Language Preference (Tamil / English / Tanglish)</span>
              <select
                aria-label="Speech language preference"
                value={snapshot.language}
                onChange={(e) => {
                  const nextLang = e.target.value as LanguageChoice;
                  setLanguage(nextLang);
                  void updateVoiceSettings({ language: nextLang });
                }}
                style={selectStyle}
              >
                <option value="Tanglish">Tanglish (English + Tamil)</option>
                <option value="Tamil">Tamil (தமிழ்)</option>
                <option value="English">English</option>
              </select>
            </label>

            <label style={labelCol}>
              <span>TTS Engine</span>
              <select
                aria-label="TTS Engine"
                value={snapshot.voice.ttsEngine ?? "win32_sapi"}
                onChange={(e) => void updateVoiceSettings({ ttsEngine: e.target.value })}
                style={selectStyle}
              >
                {(snapshot.voice.ttsEngines && snapshot.voice.ttsEngines.length > 0
                  ? snapshot.voice.ttsEngines
                  : [{ id: "win32_sapi", displayName: "Windows SAPI (Local)", available: true }]
                ).map((eng) => (
                  <option key={eng.id} value={eng.id} disabled={!eng.available}>
                    {eng.displayName}{!eng.available ? " (Coming soon)" : ""}
                  </option>
                ))}
              </select>
            </label>

            <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
              <input
                type="checkbox"
                checked={snapshot.voice.ttsFemaleOnly ?? true}
                onChange={(e) => void updateVoiceSettings({ ttsFemaleOnly: e.target.checked })}
              />
              <span>Enforce female voice selection (recommended)</span>
            </label>

            <label style={labelCol}>
              <span>Microphone Device</span>
              <select
                aria-label="Microphone device"
                value={snapshot.voice.audioInputDevice ?? ""}
                onChange={(e) => void updateVoiceSettings({ audioInputDevice: e.target.value || null })}
                style={selectStyle}
              >
                <option value="">System Default</option>
                {snapshot.voice.inputDevices.map((dev) => (
                  <option key={dev} value={dev}>
                    {dev}
                  </option>
                ))}
              </select>
            </label>

            <label style={labelCol}>
              <span>Input Sensitivity ({snapshot.voice.inputSensitivity.toFixed(2)})</span>
              <input
                type="range"
                min={0.05}
                max={1.0}
                step={0.05}
                value={snapshot.voice.inputSensitivity}
                onChange={(e) => void updateVoiceSettings({ inputSensitivity: Number(e.target.value) })}
              />
            </label>

            <label style={labelCol}>
              <span>Speaker Output Device</span>
              <select
                aria-label="Speaker device"
                value={snapshot.voice.audioOutputDevice ?? ""}
                onChange={(e) => void updateVoiceSettings({ audioOutputDevice: e.target.value || null })}
                style={selectStyle}
              >
                <option value="">System Default</option>
                {snapshot.voice.outputDevices.map((dev) => (
                  <option key={dev} value={dev}>
                    {dev}
                  </option>
                ))}
              </select>
            </label>

            <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
              <input
                type="checkbox"
                checked={snapshot.voice.ttsEnabled}
                onChange={(e) => void updateVoiceSettings({ ttsEnabled: e.target.checked })}
              />
              <span>Speak replies via local Windows TTS</span>
            </label>

            <label style={labelCol}>
              <span>TTS Voice</span>
              <select
                aria-label="TTS voice"
                value={snapshot.voice.ttsVoice ?? ""}
                onChange={(e) => void updateVoiceSettings({ ttsVoice: e.target.value || null })}
                style={selectStyle}
              >
                <option value="">
                  Auto Female ({snapshot.voice.ttsSelectedVoice ?? "Metadata-selected"})
                </option>
                {(snapshot.voice.ttsVoices && snapshot.voice.ttsVoices.length > 0
                  ? snapshot.voice.ttsVoices
                      .filter((v) => !(snapshot.voice?.ttsFemaleOnly ?? true) || v.isFemale)
                      .map((v) => (
                        <option key={v.id} value={v.description}>
                          {v.name} — {v.gender} ({v.languageCode})
                        </option>
                      ))
                  : snapshot.voice.voices.map((v) => (
                      <option key={v} value={v}>
                        {v}
                      </option>
                    )))}
              </select>
            </label>

            <label style={labelCol}>
              <span>Speaking Rate ({snapshot.voice.ttsSpeed.toFixed(2)}×)</span>
              <input
                type="range"
                min={0.5}
                max={2.0}
                step={0.1}
                value={snapshot.voice.ttsSpeed}
                onChange={(e) => void updateVoiceSettings({ ttsSpeed: Number(e.target.value) })}
              />
            </label>

            <label style={labelCol}>
              <span>Voice Pitch ({(snapshot.voice.ttsPitch ?? 0) >= 0 ? `+${snapshot.voice.ttsPitch ?? 0}` : snapshot.voice.ttsPitch})</span>
              <input
                type="range"
                min={-10}
                max={10}
                step={1}
                value={snapshot.voice.ttsPitch ?? 0}
                onChange={(e) => void updateVoiceSettings({ ttsPitch: Number(e.target.value) })}
              />
            </label>

            <label style={labelCol}>
              <span>Voice Volume ({Math.round(snapshot.voice.ttsVolume * 100)}%)</span>
              <input
                type="range"
                min={0.0}
                max={1.0}
                step={0.05}
                value={snapshot.voice.ttsVolume}
                onChange={(e) => void updateVoiceSettings({ ttsVolume: Number(e.target.value) })}
              />
            </label>

            <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
              <input
                type="checkbox"
                checked={snapshot.voice.wakeWordEnabled}
                onChange={(e) => void updateVoiceSettings({ wakeWordEnabled: e.target.checked })}
              />
              <span>Hands-free local wake word (openWakeWord)</span>
            </label>

            <label style={labelCol}>
              <span>Wake Word Model</span>
              <select
                aria-label="Wake word model"
                value={snapshot.voice.wakeWordModel}
                onChange={(e) => void updateVoiceSettings({ wakeWordModel: e.target.value })}
                style={selectStyle}
              >
                <option value="hey_jarvis">Hey Jarvis (built-in local)</option>
                <option value="hey_shri">Hey Shri (custom model check)</option>
              </select>
            </label>

            <label style={labelCol}>
              <span>Wake Sensitivity ({snapshot.voice.wakeWordSensitivity.toFixed(2)})</span>
              <input
                type="range"
                min={0.05}
                max={0.95}
                step={0.05}
                value={snapshot.voice.wakeWordSensitivity}
                onChange={(e) => void updateVoiceSettings({ wakeWordSensitivity: Number(e.target.value) })}
              />
            </label>

            <label style={labelCol}>
              <span>Voice Idle Timeout ({snapshot.voice.idleTimeoutSeconds ? snapshot.voice.idleTimeoutSeconds + 's' : 'Off'})</span>
              <input
                type="range"
                min={0}
                max={600}
                step={15}
                value={snapshot.voice.idleTimeoutSeconds}
                onChange={(e) => void updateVoiceSettings({ idleTimeoutSeconds: Number(e.target.value) })}
              />
            </label>

            <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
              <input
                type="checkbox"
                checked={snapshot.voice.geminiLiveEnabled}
                onChange={(e) => void updateVoiceSettings({ geminiLiveEnabled: e.target.checked })}
              />
              <span>Enable Gemini Live native audio (streams audio to Google when Gemini is active)</span>
            </label>

            {snapshot.voice.geminiLiveEnabled && (
              <label style={labelCol}>
                <span>Gemini Live Feminine Voice</span>
                <select
                  aria-label="Gemini Live voice"
                  value={snapshot.voice.geminiLiveVoice ?? "Aoede"}
                  onChange={(e) => void updateVoiceSettings({ geminiLiveVoice: e.target.value })}
                  style={selectStyle}
                >
                  {(snapshot.voice.geminiLiveVoices ?? ["Aoede", "Kore", "Leda", "Zephyr"]).map((gv) => (
                    <option key={gv} value={gv}>
                      {gv} (Feminine)
                    </option>
                  ))}
                </select>
              </label>
            )}

            <div style={{ display: "flex", gap: 8, marginTop: 4 }}>
              <button
                type="button"
                onClick={async () => {
                  setAudioTestStatus("Recording 1.5s mic sample...");
                  const res = await testMicrophone();
                  setAudioTestStatus(
                    res.ok
                      ? `Mic OK (${String(res.device)}): RMS=${String(res.rms)}, Peak=${String(res.peak)}`
                      : `Mic test failed: ${String(res.error ?? "unknown")}`
                  );
                }}
                style={neutralBtn}
              >
                Test Mic
              </button>
              <button
                type="button"
                onClick={async () => {
                  setAudioTestStatus("Playing female voice preview...");
                  const res = await testSpeaker();
                  setAudioTestStatus(
                    res.ok
                      ? `Preview OK (${String(res.voice)} on ${String(res.device)})`
                      : `Preview failed: ${String(res.error ?? "unknown")}`
                  );
                }}
                style={neutralBtn}
              >
                Preview Voice
              </button>
            </div>
            {audioTestStatus && (
              <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>{audioTestStatus}</div>
            )}
          </div>
        </section>
      )}
    </div>
  );
};

const cardStyle: React.CSSProperties = {
  padding: 13,
  borderRadius: 14,
  background: "rgba(255,255,255,0.04)",
  border: "1px solid var(--border-subtle)",
};

const sectionTitle: React.CSSProperties = {
  margin: "0 0 10px",
  fontSize: 12,
  textTransform: "uppercase",
  letterSpacing: "0.08em",
  color: "var(--text-muted)",
};

const labelCol: React.CSSProperties = {
  display: "flex",
  flexDirection: "column",
  gap: 5,
  fontSize: 12.5,
  color: "var(--text-secondary)",
};

const inputStyle: React.CSSProperties = {
  width: "100%",
  padding: "8px 10px",
  borderRadius: 8,
  background: "rgba(255,255,255,0.06)",
  border: "1px solid var(--border-subtle)",
  color: "var(--text-primary)",
  fontSize: 13,
};

const selectStyle: React.CSSProperties = {
  width: "100%",
  padding: "8px 10px",
  borderRadius: 8,
  background: "#13131d",
  border: "1px solid var(--border-subtle)",
  color: "var(--text-primary)",
  fontSize: 13,
};

const neutralBtn: React.CSSProperties = {
  padding: "7px 12px",
  borderRadius: 8,
  background: "rgba(255,255,255,0.08)",
  border: "1px solid var(--border-subtle)",
  color: "var(--text-primary)",
  fontSize: 12.5,
  cursor: "pointer",
};

const accentBtn: React.CSSProperties = {
  flex: 1,
  padding: "8px 12px",
  borderRadius: 8,
  background: "var(--accent-primary)",
  border: "none",
  color: "#08040C",
  fontWeight: 600,
  fontSize: 12.5,
  cursor: "pointer",
};
